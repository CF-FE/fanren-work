"""Visual Run client and immutable, independently reproducible request format."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import socket
import sys
from uuid import UUID, uuid5, NAMESPACE_URL

from PIL import Image
from image_transport import SETTINGS

REGISTRY = Path("/Library/Application Support/FanrenVisual/cards.json")


def validate_registry(data):
    if (set(data) != {"schema", "workspace", "project", "agent", "cards"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or not data["cards"] or not isinstance(data["cards"], dict)):
        raise ValueError("unsupported visual registration")
    ids = [data[k] for k in ("workspace", "project", "agent")]
    for card, pair in data["cards"].items():
        if (not re.fullmatch(r"[1-9][0-9]{0,8}", card) or not isinstance(pair, list)
                or len(pair) != 2 or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", pair[1])):
            raise ValueError("invalid card or resource")
        ids.append(pair[0])
    if len(set(ids)) != len(ids) or any(str(UUID(i)) != i or not UUID(i).int for i in ids):
        raise ValueError("ambiguous identity")
    return data


def registry():
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate field")
        return dict(pairs)
    if REGISTRY.resolve(strict=True) != REGISTRY or not REGISTRY.is_file():
        raise PermissionError("missing trusted registry")
    for p in (REGISTRY.parent, REGISTRY):
        stat = p.stat()
        if stat.st_uid != 0 or stat.st_mode & 0o022:
            raise PermissionError("untrusted registration")
    return validate_registry(json.loads(REGISTRY.read_bytes(), object_pairs_hook=unique))


ACTION = "cover.produce"
SOCKET = "/Library/Application Support/FanrenVisual/run/writer.sock"
LIMIT = 32 * 1024 * 1024


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def png(data, mask=False):
    if len(data) >= (4 if mask else 16) * 1024**2:
        raise ValueError("oversize PNG")
    im = Image.open(io.BytesIO(data), formats=["PNG"])
    if im.size != (1280, 1280) or im.n_frames != 1 or im.mode not in ("RGB", "RGBA"):
        raise ValueError("single 1280 square RGB(A) required")
    im.load()
    if mask:
        if im.mode != "RGBA" or [i for i,n in enumerate(im.getchannel("A").histogram()) if n] != [0, 255]:
            raise ValueError("mask needs both transparent and opaque pixels, no partial alpha")
    elif im.mode == "RGBA" and im.getchannel("A").getextrema() != (255, 255):
        raise ValueError("opaque artwork required")
    return im


def freeze(job, site=None):
    site = registry() if site is None else site
    issue, resource = site["cards"][job["card"]]
    revision = job["revision"]
    if not re.fullmatch(r"r[1-9][0-9]{0,3}", revision):
        raise ValueError("invalid revision")
    prompt = job["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("invalid prompt")
    edit = job["mode"] == "edit"
    if job["mode"] not in ("generate", "edit") or set(job) != (
            {"card", "revision", "mode", "prompt"} | ({"base", "mask"} if edit else set())):
        raise ValueError("invalid image inputs")
    inputs = {}
    args = []
    if edit:
        for key in ("base", "mask"):
            raw = base64.b64decode(job[key], validate=True)
            png(raw, key == "mask")
            inputs[key] = digest(raw)
            args.append(raw)
    frozen = dict(settings=SETTINGS, mode=job["mode"], prompt_sha256=digest(prompt.encode()),
                  inputs=inputs, format="fanren-visual/1")
    subject = dict(workspace_id=site["workspace"], project_id=site["project"], issue_id=issue, resource=resource,
                   operation_id="/".join([resource, job["mode"], revision]), version=digest(canonical(frozen)))
    execution = str(uuid5(NAMESPACE_URL, "guard.operation/v1/" + digest(canonical([site["project"], ACTION, subject]))))
    return subject, execution, frozen, (prompt, *args)


def exchange(data):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(420)
        sock.connect(SOCKET)
        sock.sendall(canonical(data) + b"\n")
        with sock.makefile("rb") as f:
            return json.loads(f.readline(LIMIT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "submit", "recover", "usage"])
    parser.add_argument("--card", required=True, choices=registry()["cards"])
    parser.add_argument("--revision")
    parser.add_argument("--prompt", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--mask", type=Path)
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    job = dict(card=a.card)
    if a.command != "usage":
        if not (a.prompt and a.revision and a.out) or bool(a.base) != bool(a.mask):
            parser.error("need --prompt --revision --out, and both --base and --mask for edits")
        job.update(revision=a.revision, prompt=a.prompt.read_text(encoding="utf8"),
                   mode="edit" if a.base else "generate")
        if a.base:
            for key in ("base", "mask"):
                job[key] = base64.b64encode(getattr(a, key).read_bytes()).decode()
        subject, execution, frozen, _ = freeze(job)
        a.out.mkdir(mode=0o700)
        (a.out / "subjects.json").write_bytes(canonical([subject]))
        (a.out / "plan.json").write_bytes(canonical(dict(execution=execution, **frozen)))
        print(execution, flush=True)
        if a.command == "plan":
            return
    sys.path.insert(0, str(Path.home() / ".config/authorization-guard"))
    import guard_writer
    task, token = guard_writer.native_identity()
    result = exchange(dict(command=a.command, task=task, token=token, job=job))
    if "error" in result:
        raise SystemExit(result["error"])
    if a.command == "usage":
        print(json.dumps(result))
        return
    receipt = result["receipt"]
    if receipt["execution"] != execution:
        raise ValueError("unexpected receipt")
    (a.out / "receipt.json").write_bytes(canonical(receipt))
    print(json.dumps(receipt))
    if "image" not in result:
        raise SystemExit("no confirmed image - reconcile original execution")
    raw = base64.b64decode(result["image"], validate=True)
    if digest(raw) != receipt["sha256"]:
        raise ValueError("invalid image receipt")
    (a.out / "original.png").write_bytes(raw)
    im = png(raw)
    im.resize((1254, 1254), Image.Resampling.LANCZOS).save(a.out / "art.png")
    im.resize((320, 320), Image.Resampling.LANCZOS).save(a.out / "preview.png")


if __name__ == "__main__":
    main()
