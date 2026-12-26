#!/usr/bin/env python3
"""Local candidate preparation; no model calls, writes to production, or freezing."""
import argparse
import csv
import hashlib
import json
import math
import re
import sys
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlsplit
from pathlib import Path

SCHEMA = "fanren-episode-script-candidate/v1"
FIELDS = {"id", "character_id", "text", "kind", "dialogue_turn_id", "emotion", "instruction", "source_refs"}
REQUIRED = {"id", "character_id", "text", "kind"}
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
PUNCT_END = re.compile(r"[。！？!?；;]")
TAG = re.compile(r"【[^】\n]*(?:／|/)(?:开始|结束)】")
HEX = re.compile(r"^[0-9a-f]{64}$")

class Invalid(ValueError):
    pass

def must(ok, msg):
    if not ok:
        raise Invalid(msg)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def filehash(path):
    with open(path, "rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def obj(path):
    def pairs(items):
        result = {}
        for k, v in items:
            must(k not in result, f"duplicate JSON key: {k}")
            result[k] = v
        return result
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=pairs)

def dump(o):
    return (json.dumps(o, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")

def write_new(path, data):
    path = Path(path)
    with path.open("xb") as f:
        f.write(data)

def ident(x, label):
    must(isinstance(x, str) and ID.fullmatch(x), f"{label}: stable nonblank ASCII ID required")
    return x

def nonblank(x, label):
    must(isinstance(x, str) and x.strip(), f"{label}: nonblank string required")
    return x

def source_manifest(spec, root):
    """Check local files against registered byte digests; do not assert source truth."""
    spec = obj(spec)
    must(isinstance(spec, dict), "source spec must be an object")
    nonblank(spec.get("edition"), "edition")
    nonblank(spec.get("source_ref"), "source_ref")
    entries = spec.get("entries")
    must(isinstance(entries, list) and entries, "entries must be a nonempty list")
    result, seen, body = [], set(), 0
    root = Path(root).resolve(strict=True)
    order = {"before": 0, "body": 1, "after": 2}
    last_phase = 0
    for row in entries:
        must(isinstance(row, dict), "entry must be an object")
        key = ident(row.get("id"), "source entry id")
        must(key not in seen, f"duplicate source id {key}")
        seen.add(key)
        region = row.get("region")
        must(region in order and order[region] >= last_phase, f"{key}: before/body/after order")
        last_phase = order[region]
        body += region == "body"
        nonblank(row.get("start"), f"{key} start")
        nonblank(row.get("end"), f"{key} end")
        rel = Path(nonblank(row.get("path"), f"{key} path"))
        must(not rel.is_absolute() and ".." not in rel.parts, f"{key}: use relative source path")
        p = (root / rel).resolve(strict=True)
        must(p.is_relative_to(root) and p.is_file(), f"{key}: path outside source root or not file")
        sha = filehash(p)
        expected = row.get("expected_sha256")
        if expected is not None:
            must(isinstance(expected, str) and HEX.fullmatch(expected), f"{key}: invalid expected SHA-256")
            must(sha == expected, f"{key}: SHA-256 mismatch")
        result.append({"id": key, "region": region, "path": rel.as_posix(),
            "start": row["start"], "end": row["end"], "bytes": p.stat().st_size,
            "sha256": sha, "expected_sha256": expected,
            "expected_hash_match": "verified" if expected else "not_provided"})
    must(body, "at least one body entry is required")
    return {"schema": "fanren-source-manifest/v1", "edition": spec["edition"],
            "source_ref": spec["source_ref"], "entries": result,
            "boundary_anchors": {region: any(e["region"] == region for e in result)
                                 for region in ("before", "after")},
            "semantic_continuity": "unreviewed", "scope_permission": "not_verified",
            "source_identity": "hash_matches_only_where_expected_values_supplied"}

def epub_index(path):
    """Read the EPUB container and spine, report ordering and paragraph locators."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        must(len(names)==len(set(names)), "duplicate ZIP entry names")
        def read(name):
            must(name in names and not name.endswith("/"), f"missing EPUB member: {name}")
            info=z.getinfo(name)
            must(info.file_size <= 64*1024*1024, f"member too large for this XML index: {name}")
            raw=z.read(info)
            must(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(),
                 f"DTD/entity XML not supported by this index: {name}")
            return raw, ET.fromstring(raw)
        def localname(e): return e.tag.rsplit("}",1)[-1] if isinstance(e.tag,str) else ""
        _, container=read("META-INF/container.xml")
        roots=[e.get("full-path") for e in container.iter() if localname(e)=="rootfile"]
        must(len(roots)==1 and roots[0], "single OPF root required; multiple rendition files need explicit choice")
        opfpath=roots[0]
        _, opf=read(opfpath)
        manifest={}
        for e in opf.iter():
            if localname(e)=="item":
                itemid=e.get("id"); href=e.get("href")
                must(itemid and href and itemid not in manifest,"invalid/duplicate manifest item")
                manifest[itemid]=(href,e.get("media-type"))
        spine=next((e for e in opf.iter() if localname(e)=="spine"),None)
        must(spine is not None,"EPUB spine missing")
        entries=[]
        for i, e in enumerate((e for e in spine if localname(e)=="itemref"),1):
            item=e.get("idref")
            must(item in manifest,f"spine entry {i}: invalid idref")
            href,mt=manifest[item]
            url=urlsplit(href)
            must(not url.scheme and not url.netloc and not url.query and not url.fragment,
                 f"spine entry {i}: nonlocal href unsupported")
            member=posixpath.normpath(posixpath.join(posixpath.dirname(opfpath),unquote(url.path)))
            must(not member.startswith(("../","/")),f"spine entry {i}: unsafe path")
            data={"spine_index":i,"idref":item,"path":member,"media_type":mt,"linear":e.get("linear","yes")}
            if mt in ("application/xhtml+xml","text/html"):
                raw, tree=read(member)
                paragraphs=["".join(node.itertext()) for node in tree.iter() if localname(node)=="p"]
                headings=["".join(node.itertext()).strip() for node in tree.iter() if localname(node) in ("h1","h2","h3")]
                data.update({"sha256":digest(raw),"bytes":len(raw),"headings":headings[:8],
                             "paragraph_count":len(paragraphs),"paragraphs":[
                                 {"index_1based":j,"sha256":digest(t.encode("utf-8")),"codepoints":len(t)}
                                 for j,t in enumerate(paragraphs,1)],
                             "status":"xml_indexed"})
            else:
                data.update({"status":"unsupported_media_type","paragraph_count":None})
            entries.append(data)
        must(entries,"empty spine")
        return {"schema":"fanren-epub-spine-index/v1","epub_sha256":filehash(path),"opf":opfpath,
                "items":entries, "chapter_mapping":"not_inferred", "source_scope_permission":"not_verified",
                "note":"P elements include blanks; use actual XHTML location to map original chapter/section. Index never proves text continuity or authorization."}


def role_ids(path):
    data = obj(path)
    # Role file is a projection of the current authority, not a competing role registry.
    must(isinstance(data, dict) and isinstance(data.get("character_ids"), list),
         "roles must contain character_ids array")
    ids = [ident(x, "character_id") for x in data["character_ids"]]
    must(len(ids) == len(set(ids)), "duplicate character id")
    must("NARRATOR" in ids, "NARRATOR must be declared explicitly")
    return set(ids)

def get_meta(path):
    m = obj(path)
    must(isinstance(m, dict), "metadata must be object")
    ident(m.get("episode_id"), "episode_id")
    nonblank(m.get("script_version"), "script_version")
    for k in ("title", "roadmap_ref", "source_ref", "primary_question", "endpoint", "scene_brief"):
        if k in m:
            nonblank(m[k], k)
    if "couplet" in m:
        c = m["couplet"]
        must(isinstance(c, list) and len(c) == 2 and
             all(isinstance(x, str) and len(x) == 7 and all(HAN.fullmatch(ch) for ch in x) for x in c),
             "couplet: exactly 2 lines of 7 Han characters, without punctuation")
    return {k: m[k] for k in ("episode_id", "script_version", "title", "couplet", "roadmap_ref",
                               "source_ref", "primary_question", "endpoint", "scene_brief") if k in m}

def read_turns(tsv, ids, source_ids=None):
    result = []
    with open(tsv, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f, delimiter="\t", strict=True)
        cols = r.fieldnames or []
        must(len(cols) == len(set(cols)) and REQUIRED <= set(cols) <= FIELDS,
             f"TSV needs {sorted(REQUIRED)}; optional fields {sorted(FIELDS-REQUIRED)}")
        for i, row in enumerate(r, 2):
            must(None not in row and all(v is not None for v in row.values()),
                 f"TSV line {i}: wrong number of columns")
            turn = ident(row["id"], f"line {i} id")
            cid = ident(row["character_id"], f"{turn} character_id")
            must(cid in ids, f"{turn}: unknown character_id {cid}")
            text = nonblank(row["text"], f"{turn} text")
            must(not TAG.search(text), f"{turn}: presentation-only speaker tag in spoken text")
            kind = row["kind"]
            must(kind in {"narration", "dialogue", "narrator_aside"}, f"{turn}: invalid kind")
            must((kind != "dialogue") == (cid == "NARRATOR"),
                 f"{turn}: narration/aside must be NARRATOR; dialogue must be a character")
            group = row.get("dialogue_turn_id", "")
            if kind == "narration":
                must(not group, f"{turn}: narration ends dialogue; no dialogue_turn_id")
            else:
                ident(group, f"{turn} dialogue_turn_id")
            sources = [s.strip() for s in row.get("source_refs", "").split(",") if s.strip()]
            must(len(sources) == len(set(sources)), f"{turn}: duplicate source_ref")
            if source_ids is not None:
                for s in sources:
                    must(s in source_ids, f"{turn}: unknown or non-body source_ref {s}")
            d = {"id": turn, "character_id": cid, "text": text, "kind": kind}
            if group: d["dialogue_turn_id"] = group
            if sources: d["source_refs"] = sources
            for field in ("emotion", "instruction"):
                if row.get(field): d[field] = row[field]
            result.append(d)
    validate_turns(result)
    return result

def validate_turns(turns):
    must(isinstance(turns, list) and turns, "turns must be nonempty list")
    seen, closed, group, role, aside = set(), set(), None, None, False
    for t in turns:
        must(isinstance(t, dict), "turn must be object")
        key = ident(t.get("id"), "turn id")
        must(key not in seen, f"duplicate turn/span id {key}")
        seen.add(key)
        cid = ident(t.get("character_id"), f"{key} character_id")
        nonblank(t.get("text"), f"{key} text")
        must(not TAG.search(t["text"]), f"{key}: speaker label in text")
        kind = t.get("kind")
        g = t.get("dialogue_turn_id")
        must(kind in {"narration","dialogue","narrator_aside"} and
             ((kind != "dialogue") == (cid == "NARRATOR")), f"{key}: inconsistent speaker kind")
        if kind == "narration":
            must(not g and not aside, f"{key}: unclosed aside or invalid narration group")
            if group: closed.add(group)
            group, role = None, None
        elif kind == "narrator_aside":
            must(g and g == group and role and not aside, f"{key}: orphan/consecutive aside")
            aside = True
        else:
            ident(g, f"{key} dialogue_turn_id")
            if aside:
                must(g == group and cid == role, f"{key}: aside must return to same character and group")
                aside = False
            if g != group:
                if group: closed.add(group)
                must(g not in closed, f"{key}: closed dialogue {g} revived")
                group, role = g, cid
            must(role == cid, f"{key}: one dialogue group has conflicting speakers")
    must(not aside, "tail narrator_aside has no resumed dialogue")

def spoken(turns):
    # Exactly the row texts, newline delimiter only; offsets include text, not delimiter.
    parts, offsets, pos = [], [], 0
    for t in turns:
        start = pos
        value = t["text"]
        parts.append(value)
        pos += len(value)
        offsets.append({"id": t["id"], "start": start, "end": pos,
                        "character_id": t["character_id"], "kind": t["kind"]})
        pos += 1
    return "".join(x + "\n" for x in parts), offsets

def estimate(turns, cpm, pause):
    must(math.isfinite(cpm) and cpm > 0, "chars-per-minute must be finite >0")
    must(math.isfinite(pause) and pause >= 0, "pause must be finite >=0")
    # Conservative explicit rough rate: count Han plus other letter/digit codepoints.
    visible = sum(1 for t in turns for ch in t["text"] if ch.isalnum() or HAN.fullmatch(ch))
    stops = sum(len(PUNCT_END.findall(t["text"])) for t in turns)
    seconds = visible * 60 / cpm + stops * pause
    return {"estimated_seconds": round(seconds, 2), "counted_codepoints": visible,
            "sentence_punctuation_count": stops, "assumed_chars_per_minute": cpm,
            "assumed_sentence_pause_seconds": pause, "actual_audio_seconds": None,
            "over_1200_estimate": seconds > 1200, "duration_compliance": "unknown_until_final_audio"}

def preview(turns):
    return "\n\n".join(f'【{t["character_id"]}／{t["kind"]}／{t["id"]}】\n{t["text"]}' for t in turns)


def check_revision(previous, current):
    """Check the selected predecessor without changing historical candidates."""
    old = verify_candidate(previous)
    must(old["episode_id"] == current["episode_id"], "previous candidate belongs to another episode")
    match = re.fullmatch(r"(?:candidate-)?v([1-9][0-9]*)", old["script_version"])
    must(match, "unrecognized previous script_version; confirm the project baseline")
    expected = f"v{int(match[1]) + 1}"
    must(current["script_version"] == expected, f"expected script_version {expected}")

    def content(data):
        # Version changes metadata bytes even when the script is identical.
        fields = {k: v for k, v in data.items() if k not in {"script_version", "input_sha256", "estimate"}}
        inputs = data["input_sha256"]
        return fields, inputs["roles"], inputs.get("source_manifest")

    must(content(old) != content(current), "unchanged script; reuse the previous candidate")


def compile_candidate(args):
    meta = get_meta(args.meta)
    roles = role_ids(args.roles)
    manifest = obj(args.sources) if args.sources else None
    source_ids = None
    if manifest is not None:
        must(isinstance(manifest, dict) and manifest.get("schema") == "fanren-source-manifest/v1",
             "sources must be a source-manifest/v1 generated by sources")
        source_ids = {e["id"] for e in manifest["entries"] if e["region"] == "body"}
    turns = read_turns(args.turns, roles, source_ids)
    plain, offsets = spoken(turns)
    plain_bytes = plain.encode("utf-8")
    est = estimate(turns, args.cpm, args.pause)
    result = {**meta, "schema": SCHEMA, "status": "candidate_not_frozen",
              "production_authorized": False, "semantic_review": "not_performed",
              "turns": turns, "spoken_sha256": digest(plain_bytes),
              "input_sha256": {"turns_tsv": filehash(args.turns), "roles": filehash(args.roles),
                               "metadata": filehash(args.meta),
                               "source_manifest": filehash(args.sources) if args.sources else None},
              "estimate": est}
    if args.previous:
        check_revision(args.previous, result)
    else:
        must(meta["script_version"] == "v1", "first script_version must be v1; use --previous for revisions")
    out = Path(args.out)
    # New directory only. A failed partial creation remains evidence, never overwritten.
    out.mkdir(parents=True, exist_ok=False)
    turns_bytes = dump(result)
    annotated = preview(turns)
    review = {"episode_id": meta["episode_id"], "script_version": meta["script_version"],
              "status": "candidate_for_independent_review", "production_authorized": False,
              "candidate_sha256": digest(turns_bytes), "spoken_sha256": digest(plain_bytes),
              "turn_count": len(turns), "speakers": sorted({t["character_id"] for t in turns}),
              "source_manifest_attached": manifest is not None,
              "warnings": ([] if manifest else ["no source manifest; source identity/boundaries unverified"]) +
                  (["source references absent in some rows; check provenance"] if any(not t.get("source_refs") for t in turns) else []) +
                  (["estimated >1200 seconds; shorten/redivide before production"] if est["over_1200_estimate"] else []) +
                  (["missing at least one boundary anchor; inspect episode scope"] if manifest and not all(manifest["boundary_anchors"].values()) else []),
              "checks_to_be_completed_by_reviewer": [
                "source_scope_and_continuity", "causality_and_payoff", "character_knowledge_and_resources",
                "original_adaptation_and_no_spoiler", "identity_terms_and_action_ownership",
                "full_spoken_text_and_complete_speaker_attribution", "oral_performance_and_pacing",
                "independent_review_with_same_version_binding", "owner_freeze_and_production_gate_separate"],
              "review_checks_status": "unreviewed", "estimated_duration": est}
    artifacts = {"turns.json": turns_bytes, "spoken.txt": plain_bytes,
                 "annotated-preview.txt": (annotated+"\n").encode("utf-8"),
                 "offsets.json": dump({"unit":"Unicode codepoint", "interval":"[start,end)",
                                       "separator":"LF between/after rows; excluded from row ranges",
                                       "spoken_sha256":digest(plain_bytes),"ranges":offsets}),
                 "review.json": dump(review)}
    if manifest is not None: artifacts["source-manifest.json"] = Path(args.sources).read_bytes()
    for name, data in artifacts.items(): write_new(out/name, data)
    write_new(out/"manifest.json", dump({"schema": SCHEMA, "files": [
        {"path":name,"bytes":len(data),"sha256":digest(data)} for name,data in sorted(artifacts.items())],
        "status":"candidate_not_frozen","production_authorized":False}))
    return {"candidate_dir": str(out), "turn_count": len(turns),
            "turns_sha256": review["candidate_sha256"], "spoken_sha256": review["spoken_sha256"],
            "warnings": review["warnings"], "estimate":est,"status":"candidate_not_frozen"}

def verify_candidate(folder):
    root = Path(folder).resolve(strict=True)
    m = obj(root/"manifest.json")
    must(m.get("schema") == SCHEMA and m.get("production_authorized") is False and
         m.get("status") == "candidate_not_frozen", "not a candidate manifest")
    files = m.get("files")
    must(isinstance(files, list), "manifest files required")
    required = {"turns.json","spoken.txt","annotated-preview.txt","offsets.json","review.json"}
    allowed = required | {"source-manifest.json"}
    seen = set()
    for e in files:
        name=e.get("path")
        must(name in allowed and name not in seen, "unexpected or duplicate artifact")
        seen.add(name)
        p = root/name
        must(p.resolve(strict=True).is_relative_to(root) and p.is_file(), f"unsafe artifact: {name}")
        must(p.stat().st_size == e.get("bytes") and filehash(p) == e.get("sha256"), f"artifact mismatch: {name}")
    must(required <= seen, "missing required artifacts")
    data = obj(root/"turns.json")
    must(data.get("schema") == SCHEMA and data.get("status") == "candidate_not_frozen" and
         data.get("production_authorized") is False, "not a candidate turn record")
    source_hash = data["input_sha256"]["source_manifest"]
    attached = "source-manifest.json" in seen
    must(attached == (source_hash is not None) and
         (not attached or source_hash == filehash(root/"source-manifest.json")),
         "bound source manifest missing or changed")
    turns = data["turns"]
    validate_turns(turns)
    must((root/"annotated-preview.txt").read_bytes() == (preview(turns)+"\n").encode("utf-8"),
         "annotated preview differs from canonical turns")
    text, offsets = spoken(turns)
    raw = text.encode("utf-8")
    must(raw == (root/"spoken.txt").read_bytes() and digest(raw) == data.get("spoken_sha256"),
         "spoken projection mismatch")
    od = obj(root/"offsets.json")
    must(od.get("ranges") == offsets and od.get("spoken_sha256") == digest(raw), "offsets mismatch")
    review = obj(root/"review.json")
    must(review.get("source_manifest_attached") is attached and
         review.get("production_authorized") is False and
         review.get("episode_id") == data["episode_id"] and
         review.get("script_version") == data["script_version"], "review scope mismatch")
    must(review.get("candidate_sha256") == filehash(root/"turns.json") and
         review.get("spoken_sha256") == digest(raw), "review candidate binding mismatch")
    return data

def diff_candidates(old, new):
    a, b = verify_candidate(old), verify_candidate(new)
    must(a["episode_id"] == b["episode_id"], "cannot compare different episodes")
    x, y = {v["id"]:v for v in a["turns"]}, {v["id"]:v for v in b["turns"]}
    removed, added = [k for k in x if k not in y], [k for k in y if k not in x]
    changed = []
    for k in x.keys() & y.keys():
        fields = sorted(key for key in (x[k].keys()|y[k].keys()) if x[k].get(key) != y[k].get(key))
        if fields: changed.append({"id":k,"changed_fields":fields})
    changed.sort(key=lambda v:list(x).index(v["id"]))
    reordered = [k for k in x if k in y] != [k for k in y if k in x]
    spoken_changed = a["spoken_sha256"] != b["spoken_sha256"]
    return {"episode_id":a["episode_id"], "old_version":a["script_version"],"new_version":b["script_version"],
            "added":added,"removed":removed,"changed":changed,"reordered_common_ids":reordered,
            "spoken_changed":spoken_changed,
            "source_manifest_changed":a["input_sha256"].get("source_manifest") != b["input_sha256"].get("source_manifest"),
            "roles_input_changed":a["input_sha256"].get("roles") != b["input_sha256"].get("roles"),
            "metadata_changed":a["input_sha256"].get("metadata") != b["input_sha256"].get("metadata"),
            "affected_downstream_requires_human_review":bool(spoken_changed or changed or added or removed or reordered
               or a["input_sha256"] != b["input_sha256"]),
            "semantic_review":"not_performed","production_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_subparsers(dest="command",required=True)
    a=s.add_parser("epub-index", help="read local EPUB spine and paragraph hash index without extracting original text")
    a.add_argument("--epub",required=True);a.add_argument("--out",required=True)
    a=s.add_parser("sources", help="hash explicit local source files with boundary labels")
    a.add_argument("--spec",required=True); a.add_argument("--root",required=True);a.add_argument("--out",required=True)
    a=s.add_parser("compile",help="validate TSV and build a NEW candidate directory")
    for k in ("meta","roles","turns","out"): a.add_argument("--"+k,required=True)
    a.add_argument("--sources");a.add_argument("--cpm",type=float,required=True,help="observed/assumed rate; not a production threshold")
    a.add_argument("--pause",type=float,default=0.3,help="rough pause seconds per sentence punctuation")
    a.add_argument("--previous", help="previous candidate directory for revisions")
    a=s.add_parser("verify",help="read back candidate byte digests and projection")
    a.add_argument("candidate")
    a.add_argument("--previous", help="require a consecutive revision against this candidate")
    a.add_argument("--turns-sha256", help="independent SHA-256 of the submitted turns.json")
    a=s.add_parser("diff",help="compare two verified candidate directories (read-only)")
    a.add_argument("old");a.add_argument("new")
    args=p.parse_args()
    try:
        if args.command == "epub-index":
            result=epub_index(args.epub)
            write_new(args.out,dump(result))
        elif args.command == "sources":
            result=source_manifest(args.spec,args.root)
            write_new(args.out,dump(result))
        elif args.command == "compile": result=compile_candidate(args)
        elif args.command == "verify":
            d=verify_candidate(args.candidate)
            if args.previous:
                check_revision(args.previous, d)
            actual = filehash(Path(args.candidate)/"turns.json")
            if args.turns_sha256 is not None:
                must(args.turns_sha256 == actual, "different candidate from submitted version")
            result={"revision_checked":bool(args.previous), "turns_sha256":actual, "submission_checked":args.turns_sha256 is not None,
                    "episode_id":d["episode_id"],"script_version":d["script_version"],
                    "turn_count":len(d["turns"]),"spoken_sha256":d["spoken_sha256"],
                    "byte_and_projection_check":"pass","status":"candidate_not_frozen","production_authorized":False}
        else: result=diff_candidates(args.old,args.new)
        print(dump(result).decode("utf-8"),end="")
    except (Invalid,OSError,ValueError,KeyError,TypeError,AttributeError,csv.Error,ET.ParseError,zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}",file=sys.stderr)
        return 2
    return 0
if __name__=="__main__":
    sys.exit(main())
