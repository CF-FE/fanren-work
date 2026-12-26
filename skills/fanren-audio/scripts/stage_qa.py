"""Stage only a disabled release. Never initialize or replace an operation journal."""
import hashlib
import json
from pathlib import Path
import sys

FILES = ("audio.py", "qa_client.py")


def inventory(root):
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in FILES}


def stage(target, pins):
    root = Path(__file__).resolve().parent
    if inventory(root) != pins or b"\nRELEASE = None\n" not in (root/FILES[1]).read_bytes():
        raise ValueError("wrong or enabled source")
    target.mkdir(mode=0o700)
    for name in FILES:
        with (target/name).open("xb") as f:
            f.write((root/name).read_bytes())
    if inventory(target) != pins:
        raise ValueError("quarantine incomplete stage")
    return pins


if __name__ == "__main__":
    _, target, skill, client = sys.argv
    print(json.dumps(stage(Path(target), dict(zip(FILES, (skill, client))))))
