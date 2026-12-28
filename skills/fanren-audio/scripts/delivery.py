"""Assemble reviewed QA takes; never call a model or change an acceptance record.

profile is the protected contract plus script_review_ref and slots from the initial
manifest. accepted is the ordered list of independent, already validated acceptance
records. A reviewer supplies these inputs and the separately published MP3 hash.
"""
import json
import os
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

if __package__:
    from . import audio
else:
    import audio


def _selection(profile, script, accepted):
    scope = profile["scope"]
    items = profile["items"]
    if (profile["usage"] != "qa-only" or scope["local_only"] is not True or
            type(scope["max_total"]) is not int or not items or
            scope["max_total"] != len(items) or len(accepted) != len(items)):
        audio.fail("expected all locally approved QA takes")
    audio.check_hash(script, profile["script"])
    source = audio.read_json(script)
    turns = {t["id"]:t for t in source["turns"]}
    contracts = {s["turn_id"]:s for s in profile["slots"]}
    if (source.get("production_authorized") is not False or
            (source["episode_id"],source["script_version"]) != (profile["episode"],profile["version"]) or
            not turns or len(turns)!=len(source["turns"]) or len(contracts)!=len(profile["slots"]) or
            turns.keys()!=contracts.keys() or
            [i["turn_id"] for i in items if i["prior"] is None]!=list(turns)):
        audio.fail("unexpected QA script or voice contract order")
    latest = {}
    for i,item in enumerate(items):
        name, prior = item["turn_id"], item["prior"]
        if (not all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}",v) for v in (name,item["variant"])) or
                name not in turns or (prior is not None and
                (type(prior) is not int or prior!=latest.get(name) or item["seed"]!=items[prior]["seed"]))):
            audio.fail("invalid take or revision chain")
        latest[name] = i
    takes, slots = [], []
    for i, (item, record) in enumerate(zip(items, accepted)):
        turn = turns[item["turn_id"]]
        clip = contracts[turn["id"]]
        if (item["text_sha256"] != audio.textsha(turn["text"]) or
                item["character_id"] != turn["character_id"] or
                any(item[k] != clip[k] for k in ("character_id", "text_sha256", "voice_version"))):
            audio.fail("changed voice, seed or frozen line")
        refs = [UUID(record[k]) for k in ("receipt_review", "artifact_review", "acceptance")]
        if (record["issue"] != scope["issue"] or record["decision"] != "accepted" or
                record["artifact_verified"] is not True or record["receipt_verified"] is not True or
                len(set(refs)) != 3 or not all(ref.int for ref in refs) or
                record["identity"]["execution"] != record["execution"]):
            audio.fail("unconfirmed source, review or adoption")
        take = dict(turn_id=turn["id"], variant=item["variant"],
                    artifact=f"takes/{turn['id']}-{item['variant']}.wav",
                    sha256=audio.require_hash(record["wav_sha256"], "accepted WAV"),
                    execution=audio.require_text(record["execution"], "execution"),
                    receipt_ref=audio.require_text(record["receipt_ref"], "receipt"),
                    receipt_review=record["receipt_review"], review_ref=record["artifact_review"],
                    adoption_ref=record["acceptance"], selected=i == latest[turn["id"]])
        takes.append(take)
        if take["selected"]:
            slots.append(dict(take, character_id=item["character_id"], text_sha256=item["text_sha256"],
                              voice_version=item["voice_version"], stage="adopted", source_ref=take["execution"],
                              contract_sha256=audio.require_hash(clip["contract_sha256"], "voice contract")))
    if (any(len({t[k] for t in takes}) != len(items) for k in ("sha256", "execution")) or
            len({t["artifact"].casefold() for t in takes})!=len(items)):
        audio.fail("duplicate take or execution")
    selected = {slot["turn_id"]:slot for slot in slots}
    slots = [selected[name] for name in turns]
    return dict(schema=audio.SCHEMA, scope=profile["usage"], episode_id=profile["episode"],
                script_version=profile["version"], script_sha256=profile["script"],
                script_review_ref=profile["script_review_ref"], freeze_ref=profile["inputs"],
                sample_rate_hz=24000, channels=1, slots=slots), takes


def _encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _check(script, manifest, takes, out, mp3_sha256):
    for name in ("audio-manifest.json", "audio/master.wav", "audio/delivery.mp3",
                 "audio/assembly-receipt.json", *(t["artifact"] for t in takes)):
        if audio.resolve_artifact(out, name) != out / name:
            audio.fail("redirected delivery file")
    path = out / "audio-manifest.json"
    if path.read_bytes() != _encode(manifest):
        audio.fail("manifest differs from the independent selection")
    # Handoff verifies selected audio. Check every superseded take too.
    for take in takes:
        if not take["selected"]:
            audio.pcm16(out / take["artifact"], rate=24000, expected_hash=take["sha256"])
    result = audio.station(SimpleNamespace(
        action="handoff", script=script, turns_sha256=manifest["script_sha256"],
        manifest=path, manifest_sha256=audio.sha256(path), output_dir=out / "audio",
        mp3_sha256=mp3_sha256, max_seconds=audio.MAX_SECONDS))
    inventory = result.pop("inventory")
    return dict(result, scope="qa-only", script_sha256=manifest["script_sha256"],
                manifest_sha256=inventory["manifest_sha256"], takes=takes,
                sample_rate_hz=inventory["sample_rate_hz"], playback_origin_frame=0)


def deliver(work, profile, script, accepted, output):
    """Write a new bundle. Publish delivery.json last, retaining partial evidence on failure."""
    manifest, takes = _selection(profile, script, accepted)
    out = Path(output).absolute()
    out.mkdir(mode=0o777 if os.name == "nt" else 0o700, exist_ok=False)
    out = out.resolve(strict=True)
    (out / "takes").mkdir()
    for i, take in enumerate(takes):
        ident = take["turn_id"]
        source = audio.resolve_artifact(work, f"{i}/{ident}/{ident}.wav")
        audio.check_hash(source, take["sha256"])
        with source.open("rb") as src, (out / take["artifact"]).open("xb") as dest:
            shutil.copyfileobj(src, dest)
    path = out / "audio-manifest.json"
    with path.open("xb") as dest:
        dest.write(_encode(manifest))
    receipt = audio.assemble(script, path, out / "audio", mp3_bitrate=128,
                             turns_sha256=manifest["script_sha256"])
    result = _check(script, manifest, takes, out, receipt["mp3"]["sha256"])
    with (out / "delivery.json").open("xb") as dest:
        dest.write(_encode(result))
    return result


def verify(profile, script, accepted, output, mp3_sha256):
    """Read-only verification on a detached bundle. Listening and adoption remain independent."""
    manifest, takes = _selection(profile, script, accepted)
    out = Path(output).resolve(strict=True)
    result = _check(script, manifest, takes, out, mp3_sha256)
    if audio.resolve_artifact(out, "delivery.json").read_bytes() != _encode(result):
        audio.fail("delivery receipt differs from verified files")
    return result
