"""Project a Dot candidate to the local seven-column TSV without issuing a freeze."""
import argparse
import csv
from pathlib import Path
import sys

from episode_script import (digest, dump, filehash, get_meta, must, obj, read_turns,
                            role_ids, verify_candidate, write_new)


def project(args):
    data = verify_candidate(args.candidate)
    sources = args.candidate / "source-manifest.json"
    must(data["input_sha256"] == dict(turns_tsv=filehash(args.turns), roles=filehash(args.roles),
                                      metadata=filehash(args.meta), source_manifest=filehash(sources)),
         "original inputs differ from candidate")
    meta = get_meta(args.meta)
    must(all(data[k] == v for k, v in meta.items()), "episode metadata differs")
    source_ids = {e["id"] for e in obj(sources)["entries"] if e["region"] == "body"}
    rows = read_turns(args.turns, role_ids(args.roles), source_ids)
    must(rows == data["turns"] and len(rows) <= 100, "TSV projection needs at most 100 matching rows")
    raw = (args.candidate / "spoken.txt").read_bytes()
    tsv = ["turn\trole\tdirection\tsource\ttext\tsha256\tvoice_contract"]
    records = []
    pos = 0
    for line, row in enumerate(rows, 1):
        key, role, text = row["id"], row["character_id"], row["text"]
        direction = "，".join(row[k] for k in ("emotion", "instruction") if row.get(k))
        origin = ",".join(row.get("source_refs", []))
        must(key == f"P{line:03}" and direction.strip() and origin,
             f"{key}: require sequential P001… IDs, direction and body reference")
        must(not any(ch in text + direction for ch in "\r\n\t"), f"{key}: multiline or tab not supported")
        encoded = text.encode()
        end = pos + len(encoded)
        must(raw[pos:end+1] == encoded + b"\n", f"{key}: unexpected spoken bytes")
        h = digest(encoded)
        tsv.append("\t".join((key, role, direction, origin, text, h, "UNVERIFIED")))
        records.append(dict(id=key, role=role, source=origin, line=line,
                            start_byte=pos, end_exclusive=end, sha256=h))
        pos = end + 1
    must(pos == len(raw), "unmapped speech")
    mapping = dict(encoding="UTF-8 LF", source_sha256=filehash(args.turns), spoken_sha256=digest(raw),
                   turns=records, grant=None, attachment=None)
    return {"turns.tsv": ("\n".join(tsv) + "\n").encode(), "mapping.json": dump(mapping)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["export", "verify"])
    parser.add_argument("candidate", type=Path)
    for key in ("meta", "roles", "turns", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    try:
        files = project(args)
        if args.mode == "export":
            args.out.mkdir()
            for name, content in files.items():
                write_new(args.out / name, content)
        for name, content in files.items():
            p = args.out / name
            must(not p.is_symlink() and p.is_file() and p.read_bytes() == content,
                 f"projection differs: {name}")
        print(dump(dict(status="candidate_not_frozen", production_authorized=False,
                        sha256={k: digest(v) for k, v in files.items()})).decode(), end="")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error) as exc:
        sys.exit(f"ERROR: {exc}")


if __name__ == "__main__":
    main()
