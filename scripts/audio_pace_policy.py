"""Apply an explicitly selected project policy to a frozen measurement reference."""

from fractions import Fraction
from hashlib import sha256
import json
from math import ceil
import re

from audio_pace import basis_points, measure_wav, normalize_standard


def load_policy(path):
    return _checked_policy(json.loads(path.read_text(encoding="utf-8-sig")))


def _checked_policy(policy):
    fields = ("minimum_ratio_bps", "target_minimum_ratio_bps", "target_maximum_ratio_bps")
    if not isinstance(policy, dict) or set(policy) != set(fields):
        raise ValueError("pace policy needs a minimum and both target range limits")
    minimum, low, high = (policy[field] for field in fields)
    if any(type(ratio) is not int for ratio in (minimum, low, high)) or not 0 < minimum <= low <= high:
        raise ValueError("pace policy ratios must be positive, ordered basis-point integers")
    return policy


def apply_policy(standard, policy):
    return {**standard, "minimum_ratio_bps": policy["minimum_ratio_bps"]}


def with_listening_requirement(measurement, policy):
    """Flag the same-version listening review required outside the target band."""
    required = None
    if measurement["effective_frames"]:
        standard = measurement["standard"]
        ratio = basis_points(measurement["unit_count"], measurement["effective_frames"],
                             measurement["sample_rate_hz"], standard["reference_units"],
                             standard["reference_effective_frames"], standard["reference_sample_rate_hz"])
        required = (policy["minimum_ratio_bps"] <= ratio < policy["target_minimum_ratio_bps"]
                    or ratio > policy["target_maximum_ratio_bps"])
    return {**measurement, "adjacent_listening_required": required}


def plan_direction(standard, policy, units, intent, *, wav=None, sha256=None, retain_ms=200):
    """Draft before freezing. A low-level interval is not permission to edit audio."""
    if type(units) is not int or units <= 0 or not isinstance(intent, str) or not intent.strip():
        raise ValueError("provide a positive frozen unit count and the scene intention")
    if type(retain_ms) is not int or retain_ms <= 0:
        raise ValueError("the diagnostic pause duration must be positive")
    if (wav is None) != (sha256 is None):
        raise ValueError("an existing take requires both WAV and SHA-256")
    standard = normalize_standard(standard)
    base = Fraction(units * standard["reference_effective_frames"],
                    standard["reference_sample_rate_hz"] * standard["reference_units"])
    minimum = base * 10000 / policy["minimum_ratio_bps"]
    fast = base * 10000 / policy["target_maximum_ratio_bps"]
    slow = base * 10000 / policy["target_minimum_ratio_bps"]
    target = min(max(base, fast), slow)
    plan = dict(reference_id=standard["reference_id"], frozen_units=units, unit=standard["unit"],
                policy=policy, reference_rate_per_second=round(float(units / base), 4),
                target_seconds=[round(float(t), 4) for t in (fast, slow)],
                project_max_seconds=round(float(minimum), 4), strategy="first_take",
                draft_instruction=None)
    cue = "按日常对话的节奏说，按意群连读，重音用轻重变化。"
    if wav is not None:
        gaps = []
        m = measure_wav(wav, standard=apply_policy(standard, policy), frozen_units=units, low_runs=gaps)
        if m["artifact_sha256"] != sha256:
            raise ValueError("WAV digest differs from the selected original")
        plan["measurement"] = with_listening_requirement(m, policy)
        if not m["effective_frames"]:
            return dict(plan, strategy="check_source")
        if m["status"] == "meets_minimum":
            return dict(plan, strategy="review_existing")
        rate = m["sample_rate_hz"]
        keep = Fraction(retain_ms, 1000)
        elapsed = Fraction(m["effective_frames"], rate)
        long_gaps = [(a, b) for a, b in gaps if b-a > keep * rate]
        possible = sum((Fraction(b-a, rate) - keep for a, b in long_gaps), Fraction(0))
        estimate = elapsed - possible
        plan.update(retain_ms=retain_ms, low_intervals_frames=long_gaps,
                    excess_over_floor_seconds=round(float(elapsed - minimum), 4),
                    simulated_seconds=round(float(estimate), 4),
                    remaining_to_target_seconds=round(float(max(0, estimate - slow)), 4))
        if estimate <= slow:
            plan["strategy"] = "link_phrases"
            cue = "保持自然字速，句间紧接，逗号只转语气，完整意群间短换气。"
        else:
            plan["strategy"] = "tighten_syllables"
            cue = "按紧凑口语连说，字头清楚，韵尾短收，轻重分明，换气后立刻接话。"
    plan["draft_instruction"] = f"{intent.strip().rstrip('。')}。{cue}整轮约{float(target):.1f}秒，原词完整说一遍。"
    return plan



GENERATION_SCHEMA = "fanren.audio-generation-plan.v1"
VOICE_FIELDS = ("character_id", "preset", "seed", "language", "model", "model_revision")
ROLE_STYLE = {
    "tone": {
        "calm": "语气沉稳", "measured": "从容克制", "direct": "语气直接",
        "gentle": "语气温和", "assertive": "语气坚定", "grave": "语气凝重",
    },
    "cadence": {
        "natural": "语调自然", "connected": "意群衔接清楚", "compact": "气口利落",
    },
}
_PACE_CUE = re.compile(
    r"[语語]速|字速|慢[读讀说說]|放慢|[读讀说說]慢|[缓緩]慢|拖[长長]|拉[长長]|(?:[长長]|延[长長])停[顿頓]|逐字(?:念|[读讀顿頓])"
    r"|\d+\s*(?:[.．]\s*\d+\s*)?(?:秒|倍速|倍|s\b)|(?:speak|read)\s+slow(?:er|ly)?",
    re.IGNORECASE,
)
_TEXT_QUOTE = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"')


def _role_style(reference, override):
    inherited = reference.get("generation_plan")
    inherited = inherited.get("role_style", {}) if isinstance(inherited, dict) else {}
    style = {}
    for labels in (inherited, {} if override is None else override):
        if (not isinstance(labels, dict)
                or any(key not in ROLE_STYLE or not isinstance(value, str) or value not in ROLE_STYLE[key]
                       for key, value in labels.items())):
            raise ValueError("role_style requires approved tone and cadence labels")
        style.update(labels)
    return style


def _scene_intent(intent, text, reference):
    if not isinstance(intent, str) or not 0 < len(intent.strip()) <= 240:
        raise ValueError("provide the current scene intent within 240 characters")
    plain = _TEXT_QUOTE.sub("", intent)
    # Strip transcript fragments and rate cues from otherwise useful role directions.
    script_phrases = {phrase.strip() for script in (text, reference.get("spoken_text", ""))
                      for phrase in re.split(r"[。；;，,！？!?、\n]+", script) if len(phrase.strip()) >= 6}
    clauses = (part.strip() for part in re.split(r"[。；;，,！？!?\n]+", plain))
    kept = [part for part in clauses if part and not _PACE_CUE.search(part)
            and not any(phrase in part for phrase in script_phrases)]
    return "，".join(kept) or "按本场人物关系自然表达"


def plan_generation(standard, policy, units, *, text, intent, role_style=None, reference, profile):
    """Plan one generation from a trusted role request and the target slot's frozen text."""
    policy = _checked_policy(policy)
    standard = normalize_standard(standard)
    if not isinstance(text, str) or not text.strip() or not isinstance(reference, dict) or not isinstance(profile, dict):
        raise ValueError("provide frozen text, an approved reference request and the managed profile")
    if (any(reference.get(field) != profile.get(field) for field in VOICE_FIELDS)
            or any(not isinstance(reference.get(field), str) or not reference[field].strip()
                   for field in VOICE_FIELDS if field != "seed")
            or type(reference.get("seed")) is not int or type(profile.get("seed")) is not int):
        raise ValueError("reference and managed role, voice, model and seed must agree")
    if not isinstance(reference.get("spoken_text"), str) or not reference["spoken_text"].strip():
        raise ValueError("approved reference must identify its original spoken text")
    generation = reference.get("generation")
    if not isinstance(generation, dict):
        raise ValueError("missing original generation parameters")
    legacy_cap = generation.get("max_new_tokens")
    hard_cap = profile.get("max_new_tokens")
    minimum_tokens = profile.get("min_new_tokens", 128)
    rate = str(profile.get("tokens_per_second"))
    if (any(type(n) is not int or n <= 1 for n in (legacy_cap, hard_cap, minimum_tokens))
            or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,6})?", rate)
            or Fraction(rate) <= 0):
        raise ValueError("invalid managed generation cap, short-line minimum or codec rate")
    rate = Fraction(rate)
    cap = min(legacy_cap, hard_cap)
    style = _role_style(reference, role_style)
    scene = _scene_intent(intent, text, reference)
    style_cues = "，".join(ROLE_STYLE[key][style[key]] for key in ROLE_STYLE if key in style)
    direction = "，".join(filter(None, (style_cues, scene)))
    plan = plan_direction(standard, policy, units, direction)
    base = Fraction(units * standard["reference_effective_frames"],
                    standard["reference_sample_rate_hz"] * standard["reference_units"])
    slow = base * 10000 / policy["target_minimum_ratio_bps"]
    floor_duration = base * 10000 / policy["minimum_ratio_bps"]
    # Preserve a natural ending, including an EOS token. Allow more raw audio
    # when trimming pauses could recover an otherwise intact slow recording.
    ending_margin = Fraction(1, 2)
    with_margin = max(slow * Fraction(115, 100) + Fraction(3, 2), floor_duration + ending_margin)
    recovery_duration = floor_duration * Fraction(7, 5) + ending_margin
    required = max(128, minimum_tokens, ceil(rate * 10) + 1, ceil(rate * with_margin) + 1)
    desired = max(required, ceil(rate * recovery_duration) + 1)
    applied = min(desired, cap)
    enough = required <= cap
    reserve_limited = desired > cap
    warning = None
    if not enough:
        warning = "the whole-turn plan exceeds the managed codec budget"
    elif reserve_limited:
        warning = "the managed codec cap limits the reserve for repairable pauses"
    canonical_policy = json.dumps(policy, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {
        **plan, "schema": GENERATION_SCHEMA, "policy_version": sha256(canonical_policy).hexdigest(),
        "status": "ready" if enough else "resource_limit",
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "voice": {field: reference[field] for field in VOICE_FIELDS},
        "role_style": style, "maximum_generation_calls": 1,
        "generation": {**generation, "max_new_tokens": applied},
        "token_budget": {
            "required_tokens": required, "desired_tokens": desired, "hard_cap_tokens": cap,
            "termination_tokens": 1, "tokens_per_second": float(rate),
            "estimated_required_seconds": round(float(with_margin), 4),
            "recovery_target_seconds": round(float(recovery_duration), 4),
            "recovery_reserve_limited": reserve_limited,
            "capacity_seconds": round(float(Fraction(cap - 1) / rate), 4),
            "planned_seconds": round(float(Fraction(applied - 1) / rate), 4),
        },
        "warning": warning,
    }
