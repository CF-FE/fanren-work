"""Read-only exact episode compilation. No model, ticket, network or claim access."""
import argparse
import io
import wave
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from uuid import UUID

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import role_source

# CustomVoice catalog for the pinned model revision. The runtime also checks
# the installed model's supported speakers before every generation.
BUILTINS = frozenset("vivian serena uncle_fu dylan eric ryan aiden ono_anna sohee".split())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate field")
    return result


def load(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def digest(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def uuid(value):
    require(isinstance(value, str) and str(UUID(value)) == value and UUID(value).int, "invalid identity")
    return value


def asset(folder, ref):
    name = ref["file"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,149}", name) and not name.endswith("."),
            "invalid input filename")
    path = folder/name
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_file()
            and path.stat().st_nlink == 1, "linked or missing input")
    data = path.read_bytes()
    require(data and digest(data) == ref["sha256"], "input hash mismatch: "+name)
    return data


def compile_turns(spec, folder):
    require(spec.get("schema") == "fanren.first-episode/v1" and re.fullmatch(r"\d\d-\d\d", spec["episode"])
            and re.fullmatch(r"v[1-9][0-9]*", spec["version"]), "invalid episode")
    for field in ("workspace_id", "project_id", "issue_id"):
        uuid(spec[field])
    source = asset(folder, spec["source"])
    spoken = asset(folder, spec["spoken"])
    tsv = asset(folder, spec["tsv"])
    mapping = load(asset(folder, spec["mapping"]))
    require(mapping["source_sha256"] == digest(source) and mapping["spoken_sha256"] == digest(spoken)
            and mapping["encoding"] == "UTF-8 LF" and mapping["grant"] == uuid(spec["text_grant"])
            and mapping["attachment"] == uuid(spec["text_attachment"]), "wrong source mapping")
    require(tsv.endswith(b"\n") and b"\r" not in tsv and b"\r" not in spoken, "expected UTF-8 LF")
    header, *lines = tsv[:-1].decode().split("\n")
    require(header.split("\t") == "turn role direction source text sha256 voice_contract".split()
            and type(spec["count"]) is int and len(lines) == len(mapping["turns"]) == spec["count"]
            and 0 < len(lines) <= 100, "incomplete turns or unexpected TSV")
    offset, rows, speakers = 0, {}, {}
    for i, (line, record) in enumerate(zip(lines, mapping["turns"]), 1):
        key, speaker, direction, origin, text, h, voice = line.split("\t")
        turn = f"{i:03}"
        encoded = text.encode()
        end = offset+len(encoded)
        require(key == "P"+turn and speaker.strip() and text.strip() and direction.strip() and origin.strip()
                and h == digest(encoded) and spoken[offset:end+1] == encoded+b"\n"
                and canonical(record) == canonical(dict(id=key, role=speaker, source=origin, line=i,
                    start_byte=offset, end_exclusive=end, sha256=h)), "mapping mismatch "+key)
        offset = end+1
        row = dict(spoken_text=text, speaker=speaker, performance=direction, evidence=origin)
        rows[turn] = row
        speakers.setdefault(speaker, []).append((role_source.source_slot(turn,row,0,len(text)), voice))
    require(offset == len(spoken) and len(speakers) == spec["roles"], "coverage mismatch")
    pilots = spec["pilot_turns"]
    require(isinstance(pilots,list) and pilots and len(pilots)==len(set(pilots))
            and set(pilots) <= {"P"+n for n in rows}, "invalid pilot turns")
    if "reference_index" in spec:
        ref=spec["reference_index"]
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,149}",ref["file"]), "invalid index name")
        if spec["enabled"] or (folder/ref["file"]).exists():
            uuid(ref["attachment"])
            index=load(asset(folder,ref))
            require(index["execution_permitted"] is False and index["issue_id"]==spec["issue_id"]
                    and index["project_id"]==spec["project_id"] and index["pilot_turns"]==pilots
                    and len(index["turns"])==len(rows), "reference index mismatch")
            caps=index["limits"]
            require(caps["concurrency"]==1 and caps["failures_count"] is True
                    and datetime.fromisoformat(spec["valid_until"]) <= datetime.fromisoformat(index["expires_at"])
                    and all(spec["limits"][k] <= caps[v] for k,v in (
                        ("first","first_including_pilot"),("rework","defect_retake"),("per_slot","retake_per_segment"),
                        ("claims","claims"),("calls","calls"),("gpu_seconds","gpu_seconds"))),"reference limits differ")
            require({speaker:["P"+piece["turn"] for piece,_ in slots] for speaker,slots in speakers.items()}
                    == {speaker:role["turns"] for speaker,role in index["roles"].items()},"reference role mismatch")
            for key,item in (("script","source"),("mapping","mapping"),("spoken","spoken"),("check_only","tsv")):
                require(index["sources"][key]["sha256"]==spec[item]["sha256"],"foreign reference input")
            for n,(record,actual) in enumerate(zip(mapping["turns"],index["turns"]),1):
                row=rows[f"{n:03}"]
                require(all(actual[k]==v for k,v in record.items())
                        and actual["direction_sha256"]==digest(row["performance"].encode())
                        and actual["unicode_codepoints"]==len(row["spoken_text"]), "reference turn mismatch")
    return rows, speakers


def compile_profile(spec, folder):
    require(spec["enabled"] is True, "missing approved contracts")
    profile, scope, roles = _compile_inputs(spec, folder)
    profile["grant"] = {"id":uuid(spec["grant_id"])}
    return profile, scope, roles


def check_supply(spec, folder):
    """Check the actual local handoff without a grant or an executable profile."""
    require(spec["enabled"] is False and "grant_id" not in spec and spec.get("execution_permitted") is False
            and "segments" in spec, "not a disabled supply")
    asset(folder, spec["reference_index"])
    profile, scope, roles = _compile_inputs(spec, folder)
    return dict(roles=len(roles), turns=len(scope["rows"]), pilots=len(profile["pilot_slots"]),
                projection=profile["segments"]["projection"], execution_permitted=False)


def role_group(spec, rows, turns, ref, contract, cast):
    role = contract["character_id"]
    targets, units = {}, {}
    for piece, voice in turns:
        slot, turn = piece["id"], piece["turn"]
        require(voice in ("UNVERIFIED",ref["sha256"]), "conflicting voice evidence")
        targets[slot] = piece["sha256"]
        units[slot] = sum("\u4e00" <= c <= "\u9fff" for c in rows[turn]["spoken_text"])
        require(units[slot] > 0, "unmeasurable turn")
        cast[turn] = dict(character_id=role,source_slot=piece)
    first, rep = ref["first"], ref["representative"]
    require(first in targets and rep in targets and (first == rep) == (len(targets)==1),
            "first/representative coverage mismatch")
    common = {key: spec[key] for key in ("workspace_id","project_id","issue_id","episode","version")}
    return dict(first=first, representative=rep, targets=targets, units=units,
                authorization="first_once",voice=contract["preset"]+"/"+str(contract["seed"]),
                scope_id=digest(canonical([common,spec["freeze"],spec["tsv"],ref,spec["limits"],
                                           spec["pilot_turns"],spec.get("reference_index")])),anchor=ref)


T001_RELEASE = "1a290e4b932ed967210d466daf5469043b350aae2df4b1a327524495336094f9"
T001_SLOT = "T001_000_089"


def narrator_profile(spec, folder, slot, retry):
    """Only the first narrator slot can use the single-role material check."""
    require(digest(canonical(spec)) == T001_RELEASE and spec["enabled"] is True
            and slot == T001_SLOT and retry == 0, "not the reviewed narrator release")
    profile, scope, roles = _compile_inputs(spec, folder, narrator_only=True)
    require(scope["cast"]["001"]["character_id"]=="NARRATOR"
            and profile["groups"]["NARRATOR"]["first"]==slot
            and slot in profile["pilot_slots"], "different narrator slot")
    profile["grant"] = {"id":uuid(spec["grant_id"])}
    return profile,scope,roles


def _compile_inputs(spec, folder, *, narrator_only=False):
    require("reference_index" in spec, "missing project input index")
    rows, speakers = compile_turns(spec, folder)
    require(set(speakers) == set(spec["contracts"]), "missing approved contracts")
    import first_direction
    first_direction.check_cast(spec,speakers)
    import first_quota
    import managed_voice
    first_quota.validate_limits(spec["limits"])
    require(spec["count"] <= spec["limits"]["first"], "insufficient first-take budget")
    common = {key: spec[key] for key in ("workspace_id", "project_id", "issue_id", "episode", "version")}
    freeze = load(asset(folder, spec["freeze"]))
    require(freeze == dict(**common, source_sha256=spec["tsv"]["sha256"],
        map_sha256=spec["mapping"]["sha256"], spoken_sha256=spec["spoken"]["sha256"],
        execution_id=uuid(spec["freeze_execution"])), "wrong production freeze")
    registry=load(asset(folder,spec["registry"]))
    presets = spec.get("builtin_presets", {})
    require(type(presets) is dict and presets.keys() <= speakers.keys()
            and not presets.keys() & set(spec.get("required_base", [])), "invalid builtin scope")
    groups, roles, cast = {}, {}, {}
    for speaker, turns in speakers.items():
        ref = spec["contracts"][speaker]
        contract = load(asset(folder, ref))
        role = contract["character_id"]
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}",role) and role not in groups
                and contract["speaker"] == speaker and contract["episode_scope"] == common
                and contract["freeze_sha256"] == spec["freeze"]["sha256"]
                and contract["source_sha256"] == spec["tsv"]["sha256"]
                and contract["text_version"] == spec["version"]
                and (contract["issue_id"],contract["episode"]) == (spec["issue_id"],spec["episode"])
                and contract["identity_note"] == role and contract["language"] == "Chinese"
                and type(contract["seed"]) is int
                and contract["revision"] and contract["registry_id"] and uuid(contract["approval_id"]),
                "unverified role, model or anchor")
        entry = dict(approval_id=contract["approval_id"], revision=contract["revision"],
                     character_id=role, contract_sha256=ref["sha256"])
        if narrator_only and role == "C001":
            # Only the independently signed roster is needed for the other
            # speaker. Never construct a usable role or fetch its private pair.
            approval = spec["base_approvals"][role]
            proof = load(asset(folder,approval))
            entry.update(base_approval_sha256=approval["sha256"],
                         reference_sha256=contract["reference"]["sha256"])
            require(proof["approved"] is True and proof["role"] == role
                    and proof["wav_sha"]==entry["reference_sha256"]
                    and proof["contract_sha"]==contract["original"]["sha256"]
                    and registry["references"][contract["registry_id"]]==entry,
                    "unconfirmed roster entry")
            groups[role] = role_group(spec,rows,turns,ref,contract,cast)
            continue
        if speaker in presets:
            require(contract["model"] == managed_voice.MODEL_ID
                    and contract["preset"] in BUILTINS and presets[speaker] == contract["preset"]
                    and "reference" not in contract and "original" not in contract
                    and any(piece["id"] == ref["first"] and
                            contract["spoken_text"] == rows[piece["turn"]]["spoken_text"]
                            for piece, _ in turns),
                    "unverified builtin preset or source")
            entry["builtin_preset"] = contract["preset"]
        else:
            require("reference" in contract, "missing reference")
            reference = asset(folder,contract["reference"])
            entry["reference_sha256"] = digest(reference)
        roles[speaker] = dict(character_id=role, instruct=contract["instruct"])
        if speaker in presets and ("voice_register" in spec or "direction_schema" in contract):
            first_direction.validate(contract)
            plans = contract["turn_plans"]
            require(plans.keys()=={p["id"] for p,_ in turns}
                    and all(re.fullmatch("[0-9a-f]{64}",v) for v in plans.values()),
                    "incomplete built-in turn plans")
            roles[speaker]["turn_plans"] = plans
        if contract["model"] == managed_voice.MODEL_ID:
            require((contract["model_revision"],contract["model_manifest_sha256"])
                    == (managed_voice.MODEL_REVISION,managed_voice.MANIFEST_SHA)
                    and re.fullmatch(r"[A-Za-z0-9_-]+", contract["preset"])
                    and contract["preset"] != "base_fixed_reference" and "original" not in contract
                    and contract["instruct"].strip() and contract["spoken_text"].strip(),
                    "unverified role, model or anchor")
            if speaker not in presets:
                with wave.open(io.BytesIO(reference),"rb") as wav:
                    frames = wav.getnframes()
                    require(frames > 0 and wav.getnchannels()==1 and wav.getsampwidth()==2
                            and len(wav.readframes(frames))==frames*2, "invalid reference audio")
        else:
            import first_reference
            approval = spec.get("base_approvals", {}).get(role)
            require(bool(approval), "unverified role, model or anchor")
            roles[speaker]["base"] = first_reference.compile_base(
                contract, folder, approval, reference, ["P"+piece["turn"] for piece,_ in turns],
                spec.get("custody",{}).get(role))
            entry["base_approval_sha256"] = approval["sha256"]
        require(registry["references"][contract["registry_id"]] == entry, "unbound registry entry")
        groups[role] = role_group(spec,rows,turns,ref,contract,cast)
    if narrator_only:
        require("C001" in groups and "NARRATOR" in groups, "missing narrator roster")
        roles = {k:v for k,v in roles.items() if v["character_id"]=="NARRATOR"}
    require(set(spec.get("base_approvals", {})) - ({"C001"} if narrator_only else set()) ==
            {r["character_id"] for r in roles.values() if "base" in r}, "base approval coverage")
    pilots = tuple(cast[key[1:]]["source_slot"]["id"] for key in spec["pilot_turns"])
    # All pilot dependencies must remain inside the pilot set, otherwise
    # pilot -> non-pilot -> all pilots would deadlock before recording.
    for group in groups.values():
        included=set(pilots).intersection(group["targets"])
        require(not included or (group["first"] in included and
                (len(included)==1 or group["representative"] in included)), "cyclic pilot dependencies")
    import first_division
    division = first_direction.check_contracts(spec,folder,rows,speakers)
    first_division.check(spec,division,pilots,groups)
    profile = dict(pilot_slots=pilots,episode=spec["episode"],directory=spec["directory"], version=spec["version"],
        source_sha256=spec["tsv"]["sha256"],freeze_sha256=spec["freeze"]["sha256"],
        detector=spec["detector"],groups=groups)
    if division:
        profile["segments"] = division
    scope = dict(issue_id=spec["issue_id"], episode=spec["episode"],text_version=spec["version"],
                 source_sha256=profile["source_sha256"],freeze_sha256=profile["freeze_sha256"],rows=rows,cast=cast)
    return profile,scope,roles


def inspect(spec,folder):
    rows, speakers = compile_turns(spec,folder)
    if spec["enabled"] is True:
        compile_profile(spec,folder)
    return dict(issue=spec["issue_id"],episode=spec["episode"],turns=len(rows),
                pilot_turns=spec["pilot_turns"],
                reference_index_checked="reference_index" in spec and (folder/spec["reference_index"]["file"]).is_file(),
                roles={k:len(v) for k,v in speakers.items()},
                unverified_in_tsv=sum(voice=="UNVERIFIED" for turns in speakers.values() for _,voice in turns),
                status="offline_validated" if spec["enabled"] is True else "disabled",
                execution_permitted=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["inspect"])
    parser.add_argument("spec",type=Path)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    print(json.dumps(inspect(load(args.spec.read_bytes()),args.folder.absolute()),ensure_ascii=False))
