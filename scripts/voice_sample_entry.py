"""Check one new role against an archive snapshot. No writes or authorization."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


def check(index, item, source):
    if index.get("schema_version") != 1 or not isinstance(index.get("samples"), list):
        raise ValueError("unrecognized voice sample index")
    for key in ("role_id", "role_name", "sample_id", "path", "adoption_ref", "source_ref",
                "permission_ref", "adoption_scope", "sha256"):
        if not isinstance(item.get(key), str) or not item[key].strip():
            raise ValueError("missing " + key)
    role = item["role_id"]
    if (not re.fullmatch(r"C[0-9]+", role)
            or not re.fullmatch(r"assets/voice-samples/" + role + r"/[A-Za-z0-9_-]+[.](wav|mp3)", item["path"])
            or item.get("production_authorized_by_archive") is not False):
        raise ValueError("not a new role archive entry")
    if source.is_symlink() or not source.is_file() or source.suffix.lower() != Path(item["path"]).suffix:
        raise ValueError("expected original file")
    raw = source.read_bytes()
    if not raw or len(raw) != item.get("bytes") or sha256(raw).hexdigest() != item["sha256"]:
        raise ValueError("original differs from adoption evidence")
    reuse = False
    for old in index["samples"]:
        if old == item:
            reuse = True
        elif any(old[k] == item[k] for k in ("role_id", "role_name", "sample_id", "path", "sha256")):
            raise ValueError("possible identity or version conflict; reconcile before adding")
    return "reuse" if reuse else "new_candidate"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("index", "entry", "original"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        print(check(json.loads(args.index.read_bytes()), json.loads(args.entry.read_bytes()), args.original))
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.error(str(exc))
