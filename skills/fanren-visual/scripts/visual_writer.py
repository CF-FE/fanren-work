"""Single-process isolated Mac writer. Never launch under the role's account."""
import base64
import json
import os
from pathlib import Path
import re
import socketserver
import sys
from uuid import UUID

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guard_writer as guard
import image_transport
from visual_ai import ACTION, LIMIT, SOCKET, registry, canonical, digest, freeze, png

HOME = Path("/Library/Application Support/FanrenVisual")
STATE = HOME / "receipts"
ADMIN_UID = 0


def identity(task, token, card, site):
    if str(UUID(task)) != task or not re.fullmatch(r"mat_[0-9a-f]{40}", token):
        raise PermissionError("missing native identity")
    result = guard.request(token, dict(mode="resolve", task=task, action=ACTION))
    actor = result["actor"]
    expected = dict(task=task, workspace=site["workspace"], project=site["project"],
                    agent=site["agent"], issue=site["cards"][card][0])
    if (result["path"] != "enforced" or result["minimum"] < 2 or result["action"] != ACTION
            or any(actor[k] != v for k, v in expected.items())):
        raise PermissionError("wrong scope")
    return actor, token, result["bindings"]


def check_owner(record, site, card):
    subject = record["subject"]
    owner = record.get("agent")
    if owner is None:
        # Pre-registry receipts have no agent. Never infer that field from the new caller.
        legacy = HOME / "legacy-owner"
        if legacy.is_symlink() or legacy.stat().st_uid != 0 or legacy.stat().st_mode & 0o022:
            raise PermissionError("legacy owner unverified")
        owner = legacy.read_text().strip()
    if (owner != site["agent"] or subject["project_id"] != site["project"]
            or subject["workspace_id"] != site["workspace"]
            or [subject["issue_id"], subject["resource"]] != site["cards"][card]):
        raise PermissionError("receipt belongs to another registration")


def usage(card, site):
    totals = dict(input_tokens=0, output_tokens=0, total_tokens=0)
    unknown, records = [], []
    for folder in sorted((STATE / card).glob("*")):
        file = folder / "receipt.json"
        receipt = json.loads(file.read_bytes())
        check_owner(receipt, site, card)
        counts = receipt.get("usage")
        records.append(dict(execution=folder.name, usage=counts))
        if counts is None:
            unknown.append(folder.name)
        else:
            for key in totals:
                totals[key] += counts[key]
    return dict(known=totals, unknown=unknown, records=records)


def dispatch(command, task, token, job):
    card = job["card"]
    site = registry()
    context = identity(task, token, card, site)
    if command == "usage":
        return usage(card, site)
    subject, execution, frozen, args = freeze(job, site)
    if execution != guard.operation(ACTION, subject, site["project"]):
        raise PermissionError("execution mismatch")
    folder = STATE / card / execution
    receipt = folder / "receipt.json"
    image = folder / "original.png"
    if command == "submit":
        if folder.exists():
            raise FileExistsError("recover by execution only")
        # No default grants. Root enables a single card after its stop is lifted.
        def enabled():
            flag = HOME / "enabled"
            if (registry() != site or flag.is_symlink() or not flag.is_file()
                    or flag.stat().st_uid != ADMIN_UID or flag.stat().st_mode & 0o022 or flag.read_text().strip() != card):
                raise PermissionError("stopped")
        enabled()
        keypath = HOME / "openai.key"
        if keypath.is_symlink() or keypath.stat().st_mode & 0o377:
            raise PermissionError("unprotected credential")
        key = keypath.read_text().strip()
        if not re.fullmatch(r"sk-[A-Za-z0-9_.-]{20,600}", key):
            raise PermissionError("missing credential")

        def effect(actual, approval, review):
            if actual != execution:
                raise PermissionError("execution drift")
            folder.mkdir(parents=True, exist_ok=False, mode=0o700)
            record = dict(execution=execution, agent=site["agent"], subject=subject, frozen=frozen, task=task,
                          approval=approval, review=review, usage=None, status="unknown")
            def save():
                tmp = folder / "receipt.tmp"
                tmp.write_bytes(canonical(record))
                tmp.replace(receipt)
            save()
            enabled()
            raw, request_id, counts = image_transport.submit(key, execution, *args)
            record.update(request_id=request_id, usage=counts, status="returned")
            save()
            png(raw)
            image.write_bytes(raw)
            record.update(status="saved", sha256=digest(raw))
            save()

        guard.run_attested(ACTION, subject, effect, context=context)
    elif command != "recover":
        raise ValueError("unknown command")
    record = json.loads(receipt.read_bytes())
    check_owner(record, site, card)
    if record["subject"] != subject or record["execution"] != execution:
        raise ValueError("receipt mismatch")
    result = dict(receipt=record)
    if record["status"] == "saved":
        raw = image.read_bytes()
        if digest(raw) != record["sha256"]:
            raise ValueError("image mismatch")
        result["image"] = base64.b64encode(raw).decode()
    return result


class Handler(socketserver.StreamRequestHandler):
    timeout = 30

    def handle(self):
        try:
            result = dispatch(**json.loads(self.rfile.readline(LIMIT)))
        except Exception as exc:
            # Never echo raw provider messages, tokens, prompts or user fields.
            result = {"error": type(exc).__name__ + ": stopped or unknown, reconcile by execution"}
        self.wfile.write(canonical(result) + b"\n")


if __name__ == "__main__":
    import pwd
    if os.getuid() != pwd.getpwnam("_fanrenvisual").pw_uid:
        raise SystemExit("dedicated service account required")
    os.umask(0o077)
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        os.chmod(SOCKET, 0o660)
        server.serve_forever()
