"""Scope and independent acceptance checks for one Fanren audio repair."""

import re


SCENE = "audio.targeted-rework"
ACTIONS = {"retake-segment", "hold-for-listening"}
CHECKS = {"transcript", "voice", "target_defect", "seams", "technical"}
SCOPE_FIELDS = ("episode_id", "segment_id", "transcript_revision", "line_text", "voice_reference", "defect_ref",
                "action_authorization_ref")
BUDGET = ("transcript_sha256", "segments", "max_generation_per_segment")


def budget(fields):
    value = {key: fields.get(key) for key in BUDGET}
    parts, count = value["segments"], value["max_generation_per_segment"]
    sha = value["transcript_sha256"]
    if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)
            and isinstance(parts, list) and parts and all(isinstance(x, str) and x.strip() for x in parts)
            and "".join(parts) == fields.get("line_text") and type(count) is int and count > 0):
        raise ValueError("audio authorization needs the exact transcript digest, ordered segments and positive per-segment limit")
    return value


def scope(facts):
    item = {key: facts.get(key) for key in SCOPE_FIELDS}
    if any(not isinstance(value, str) or not value.strip() for value in item.values()):
        raise ValueError("audio needs the frozen segment, words, voice, defect and original action authorization")
    if not re.fullmatch(r"P[0-9]{3,}", item["segment_id"]):
        raise ValueError("the audio pilot needs one native P-numbered segment")
    for key in ("required_checks", "preservation_checks"):
        values = facts.get(key)
        if not isinstance(values, list) or len(values) > len(CHECKS) or any(
            not isinstance(value, str) or value not in CHECKS for value in values
        ) or len(set(values)) != len(values):
            raise ValueError("freeze the audio target and preservation check lists")
        item[key] = sorted(values)
    if "target_defect" not in item["required_checks"]:
        raise ValueError("always freeze a check of the directly affected defect")
    if any(key in facts for key in BUDGET):
        item.update(budget(facts))
    if "speed_adjustments" in facts:
        item["speed_adjustments"] = facts["speed_adjustments"]
    if "speed_standard" in facts:
        item["speed_standard"] = facts["speed_standard"]
    return item


def snapshot(value):
    if value.get("scene") != SCENE or not isinstance(value.get("origin"), dict):
        raise ValueError("audio rework must belong to the original project Issue and thread")
    facts = value.get("facts")
    if not isinstance(facts, dict):
        raise ValueError("audio facts must be an object")
    bound = scope(facts)
    if value.get("unit_id") != f"{bound['episode_id']}:{bound['segment_id']}":
        raise ValueError("use the stable episode:segment unit identifier across versions")
    if any(type(facts.get(key)) is not bool for key in ("defect_confirmed", "scope_verified", "action_authorized")):
        raise ValueError("record the native scope and original defect checks")
    if not isinstance(value.get("choices"), list) or any(
        not isinstance(item, dict) or item.get("candidate_id") not in ACTIONS for item in value["choices"]
    ):
        raise ValueError("audio repair is limited to the original segment or a listening hold")
    return value


def verify(source_facts, checked_facts, execution, verification):
    original = scope(source_facts)
    if (scope(checked_facts) != original or execution.get("audio_scope") != original
            or verification.get("audio_scope") != original):
        raise ValueError("the executed and verified versions must keep the same frozen segment, words and voice")
    checks = verification.get("checks")
    if (not isinstance(checks, dict) or set(checks) != CHECKS
            or any(value not in ("pass", "fail", "pending") for value in checks.values())):
        raise ValueError("independent audio acceptance must give each required check explicitly")
    required = set(original["required_checks"]) | set(original["preservation_checks"])
    values = {checks[key] for key in required}
    outcome = verification["outcome"]
    if (outcome == "met" and values != {"pass"}) or (outcome == "not_met" and "fail" not in values):
        raise ValueError("the audio conclusion has insufficient independent listening evidence")
