"""Prepare voice direction before freezing a draft and read back a native render."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def fields(items):
    return "。".join(
        label + "：" + value.strip().rstrip("。")
        for label, value in items
        if value and value.strip()
    )


def prepare_turn(turn, delivery, phrasing, ending):
    if not isinstance(turn, dict):
        raise ValueError("Expected one draft JSON object")
    cue = fields([("力度", delivery), ("停连", phrasing), ("收尾", ending)])
    if (
        not cue
        or not isinstance(turn.get("scene_intent"), str)
        or not turn["scene_intent"].strip()
    ):
        raise ValueError(
            "Supply the source scene_intent and at least one audible direction"
        )
    if "performance" in turn:
        raise ValueError(
            "Existing performance: review the bound instruction before replacing it"
        )
    if (
        "canonical_id" in turn
        and "annotation_span_id" in turn
        and "text_sha256" in turn
    ):
        if turn["canonical_id"] == "NARRATOR":
            raise ValueError("Use the existing narrator contract")
        intent = turn["scene_intent"]
        return dict(
            turn,
            scene_intent=intent if intent.endswith("\n" + cue) else intent + "\n" + cue,
        )
    if (
        not turn.get("id")
        or not turn.get("character_id")
        or not isinstance(turn.get("text"), str)
        or not turn["text"].strip()
    ):
        raise ValueError("Expected a source segment or a draft scene-control entry")
    if turn["character_id"] == "NARRATOR" or "annotation_span_id" in turn:
        raise ValueError(
            "Use the narrator contract or the complete pre-freeze scene-control entry"
        )
    return dict(
        turn,
        performance={
            "instruct": cue,
            "scene_intent": turn["scene_intent"],
            "source_text_sha256": hashlib.sha256(turn["text"].encode()).hexdigest(),
        },
    )


def one(rows, segment_id):
    matches = [r for r in rows if r["id"] == segment_id]
    if len(matches) != 1:
        raise ValueError("Expected one entry for the exact segment ID")
    return matches[0]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    data = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def preview(plan, segment_id, expected, base=None):
    request = one(plan["segments"], segment_id)
    if "performance" in expected:
        bound = expected["performance"]
        source_role = request["canonical_id"]
        if expected["character_id"] != source_role and "source" in plan:
            source_role = one(plan["source"]["segments"], segment_id)["character_id"]
        if (
            expected["id"] != segment_id
            or expected["character_id"] != source_role
            or expected["text"] != request["text"]
            or request.get("performance") != bound
        ):
            raise ValueError("Plan did not use this exact turn performance")
        required = [bound["instruct"], bound["scene_intent"]]
    else:
        provenance = request.get("scene_control_provenance") or {}
        if (
            provenance.get("entry_id") != expected["id"]
            or request["canonical_id"] != expected["canonical_id"]
            or provenance.get("dialogue_turn_id") != expected["dialogue_turn_id"]
        ):
            raise ValueError("Plan did not use this scene-control entry")
        required = [expected["scene_intent"]]
    if base is not None:
        required.append(base["base_instruct"])
    instruction = request["instruct"]
    if request["voice"]["mode"] != "preset" or not all(
        cue and cue in instruction for cue in required
    ):
        raise ValueError("Direction absent from the resolved preset instruction")
    return {
        "stage": "plan",
        "segment_id": segment_id,
        "role": request["canonical_id"],
        "instruct": instruction,
    }


def receipt(run, cache, segment_id):
    plan = read_json(run / "plan.json")
    manifest = read_json(run / "manifest.json")
    if manifest["plan_hash"] != digest(plan):
        raise ValueError("Run manifest and plan differ")
    request = one(plan["resolved_requests"], segment_id)
    clip = one(manifest["completed"], segment_id)
    index = plan["resolved_requests"].index(request)
    key = clip["cache_key"]
    if (
        key != plan["keys"][index]
        or clip["canonical_id"] != request["canonical_id"]
        or len(key) != 64
        or any(c not in "0123456789abcdef" for c in key)
    ):
        raise ValueError("Completed clip does not match the planned role and cache key")
    entry = cache / key
    meta = read_json(entry / "cache.json")
    payload = meta["payload"]
    if (
        key != meta["key"]
        or digest(payload) != key
        or file_hash(entry / "raw.wav") != meta["raw_sha256"]
        or file_hash(entry / "processed.wav") != meta["audio_sha256"]
        or meta["audio_sha256"] != clip["audio_sha256"]
    ):
        raise ValueError("Request, cache or audio digest mismatch")
    for name in ("canonical_id", "voice", "source_text_sha256", "instruct", "text"):
        if payload["request"][name] != request[name]:
            raise ValueError("Cached request differs from the resolved plan: " + name)
    backend = payload["backend"]
    gen = meta["generation"]
    if (
        backend["backend"] != "qwen"
        or gen.get("mock") is not False
        or gen.get("speech") is not True
        or gen["backend"] != "qwen"
    ):
        raise ValueError("No real Qwen speech receipt for this clip")
    settings = backend["settings"]
    instruction = settings["instruct"]
    if (
        instruction != request["instruct"]
        or gen["instruction_applied"] != bool(instruction.strip())
        or gen["model_sha256"] != settings["model_sha256"]
        or gen["generation_seed"] != settings["generation"].get("seed")
    ):
        raise ValueError("Generation and resolved instruction disagree")
    return {
        "run_id": manifest["run_id"],
        "segment_id": segment_id,
        "role": request["canonical_id"],
        "voice_mode": settings["mode"],
        "speaker": settings["speaker"],
        "language": settings["language"],
        "model_revision": settings["revision"],
        "model_sha256": settings["model_sha256"],
        "generation": settings["generation"],
        "reference_sha256": gen.get("reference_sha256"),
        "instruct": instruction,
        "instruction_applied": gen["instruction_applied"],
        "source_text_sha256": request["source_text_sha256"],
        "raw_sha256": meta["raw_sha256"],
        "cache_key": key,
        "cache_hit": clip["cache_hit"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    base = sub.add_parser(
        "base", help="Compose a reusable candidate for a character's base_instruct"
    )
    for name in ("age", "timbre", "baseline"):
        base.add_argument("--" + name)
    turn = sub.add_parser(
        "turn", help="Output a new draft segment or scene entry; input stays untouched"
    )
    turn.add_argument("input", type=Path)
    for name in ("delivery", "phrasing", "ending"):
        turn.add_argument("--" + name)
    pre = sub.add_parser(
        "preview",
        help="Check that the native plan actually includes the proposed direction",
    )
    pre.add_argument("--plan", type=Path, required=True)
    pre.add_argument(
        "--base", type=Path, help="Optional approved base_instruct fragment to check"
    )
    pre.add_argument("--expected", type=Path, required=True)
    pre.add_argument("--segment-id", required=True)
    check = sub.add_parser(
        "receipt", help="Read a completed native Qwen clip without loading a model"
    )
    check.add_argument("--run", type=Path, required=True)
    check.add_argument("--cache", type=Path, required=True)
    check.add_argument("--segment-id", required=True)
    args = parser.parse_args()
    if args.command == "base":
        value = fields(
            [("表演年龄感", args.age), ("音色", args.timbre), ("常态表达", args.baseline)]
        )
        if not value:
            parser.error("Supply at least one role direction")
        result = {"base_instruct": value}
    elif args.command == "turn":
        result = prepare_turn(
            json.loads(args.input.read_text(encoding="utf-8")),
            args.delivery,
            args.phrasing,
            args.ending,
        )
    elif args.command == "preview":
        result = preview(
            read_json(args.plan),
            args.segment_id,
            read_json(args.expected),
            read_json(args.base) if args.base else None,
        )
    else:
        result = receipt(args.run, args.cache, args.segment_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, TypeError, ImportError) as exc:
        sys.exit(str(exc))
