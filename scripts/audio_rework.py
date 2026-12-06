"""Scope and independent acceptance checks for one Fanren audio repair."""

import json
import re


SCENE = "audio.targeted-rework"
ACTIONS = {"retake-segment", "hold-for-listening"}
HISTORY_QUESTION = "\n\n历史经验检索："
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
    if "retake_instruction" in facts:
        instruction = facts["retake_instruction"]
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("the frozen retake instruction must be nonempty text")
        item["retake_instruction"] = instruction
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



def project_history_enabled(rules, site):
    binding = rules.binding(site) if site.scene == SCENE else None
    return binding is not None and binding.repository_id == "CF-FE/fanren-work"


def with_project_history(conn, identifier, staged, supplied, frozen=None):
    if frozen is None:
        prior = conn.execute("SELECT input FROM sites WHERE id=?", (identifier,)).fetchone()
        frozen = json.loads(prior["input"]) if prior is not None else None
    if frozen is not None:
        # An omitted setting keeps the original, including the old default skip.
        # An explicit change still reaches the ordinary frozen-input check.
        for name, default in (("recall", "skip"), ("bank_ids", None)):
            if name not in supplied:
                staged[name] = frozen.get(name, default)
        original, separator, _ = frozen["question"].partition(HISTORY_QUESTION)
        if separator and staged["question"] == original:
            staged["question"] = frozen["question"]
        return staged
    if staged["bank_ids"]:
        raise ValueError("new Fanren audio registrations use the service's project bank; omit bank_ids")
    if supplied.get("recall") == "skip" or staged["bank_ids"] == []:
        return staged

    facts = staged["facts"]
    criterion = staged["success_criteria"]
    staged["recall"] = "auto"
    staged["question"] += (
        f"{HISTORY_QUESTION}{SCENE} 音频定点返工，{facts['episode_id']} {facts['segment_id']}。"
        f"查找同类未达到「{criterion}」的失败原因、已验证的调整和局部复用做法；"
        "保留原词、原声线和已通过的片段。"
    )
    return staged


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
