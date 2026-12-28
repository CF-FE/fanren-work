"""Offline disabled staging from independently pinned artifacts. No host or state."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

BASE = Path(__file__).resolve().parent
GUARD_REPOSITORY = BASE.parents[2] / "workflow-by-multica"
GUARD_REVISION = "79609ad176fb8d94e57d13cb67355fcafedf75a5"


def guard_bytes(name):
    # Keep 416's audited client stable even when a newer visual client is checked out.
    return subprocess.check_output(["git", "-C", str(GUARD_REPOSITORY), "cat-file", "blob",
                                    GUARD_REVISION + ":authorization/" + name])


PINS = {
    "managed_voice.py":"72f317d22f37115c3098614b98433bb69ade3db3015b4edf4cd3dd9e1039f83f",
    "guard_writer.py":"5481113ae6f343baacbb023659a91c2644d3ee43485bb3cf0b8fa24e10d23b02",
    "job_observer.py":"159133dd4b09a6abb0560dc05711ca7d19ea9489518ae7091fe6b5386b2462d0",
    "qa_contract.py":"75afc74bf8b038c2c226a68a402879b33bebef493360c6df5fdd551e5bb3a236",
}


def stage(target, client, bridge_pin):
    paths = {"managed_voice.py":BASE/"managed_voice.py",
             "job_observer.py":BASE/"supervisor/job_observer.py",
             "qa416.py":BASE/"qa416.py", "qa_contract.py":client}
    pins = dict(PINS, **{"qa416.py":bridge_pin})
    data = {"guard_writer.py": guard_bytes("guard_writer.py")}
    if sha256(data["guard_writer.py"]).hexdigest() != pins["guard_writer.py"]:
        raise ValueError("guard_writer.py")
    for name, path in paths.items():
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("redirected input")
        data[name] = path.read_bytes()
        if sha256(data[name]).hexdigest() != pins[name]:
            raise ValueError(name)
    if b"\nRELEASE = None " not in data["qa416.py"] or target.absolute() != target.resolve():
        raise ValueError("disabled stage only")
    target.mkdir(mode=0o700)
    for name, raw in data.items():
        with (target/name).open("xb") as f:
            f.write(raw)
    actual = {p.name:sha256(p.read_bytes()).hexdigest() for p in target.iterdir()}
    if actual != pins:
        raise ValueError("quarantine stage")
    return actual


if __name__ == "__main__":
    _, root, client, expected = sys.argv
    print(json.dumps(stage(Path(root), Path(client), expected), sort_keys=True))
