"""Export maintenance evidence from a checked-out release without changing the Run reader."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


READER = "deployment/dsh-ops/fanren_skill_read.py"


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), *args],
                                   timeout=30)


def export(root, binding):
    root = root.resolve(strict=True)
    binding = binding.resolve(strict=True)
    if binding.is_relative_to(root):
        raise ValueError("use the external platform binding")
    policy = json.loads(binding.read_bytes())
    revision = policy["revision"]
    if (policy["version"] != "project-packages/1" or policy["reader"]["path"] != READER
            or not re.fullmatch("[0-9a-f]{40}", revision)
            or git(root, "rev-parse", "--verify", "HEAD").decode().strip() != revision
            or git(root, "remote", "get-url", "origin").decode().strip() != policy["repository"]
            or Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root):
        raise ValueError("unexpected release checkout")
    names = policy["packages"]
    if not names or any(not re.fullmatch("fanren-[a-z0-9-]+", name) for name in names):
        raise ValueError("invalid release package")
    paths = [READER, *("skills/" + name for name in names)]
    if git(root, "ls-files", "--others", "--exclude-standard", "--", *paths):
        raise ValueError("untracked package entry")
    entries = git(root, "ls-tree", "-rz", revision, "--", *paths)
    with TemporaryDirectory() as tmp:
        snapshot = Path(tmp).resolve()
        for entry in filter(None, entries.split(b"\0")):
            meta, name = entry.decode().split("\t", 1)
            mode, kind, oid = meta.split()
            if (mode not in ("100644", "100755") or kind != "blob"
                    or "\\" in name or ":" in name or any(p in ("", ".", "..") for p in name.split("/"))):
                raise ValueError("redirected or special entry")
            current = root / name
            data = git(root, "cat-file", "blob", oid)
            if (current.resolve(strict=True) != current or not current.is_file()
                    or current.read_bytes() != data):
                raise ValueError(f"checkout differs from release: {name}")
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
        reader = snapshot / READER
        if sha256(reader.read_bytes()).hexdigest() != policy["reader"]["sha256"]:
            raise ValueError("unapproved release reader")
        # Use the bound reader's own checks and projection on exact Git bytes.
        return subprocess.check_output([sys.executable, "-IBS", str(reader), "--release-evidence",
                                        "--revision", revision], cwd=snapshot, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--binding", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    try:
        sys.stdout.buffer.write(export(args.root, args.binding))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
