"""Apply an explicitly selected project policy to a frozen measurement reference."""

import json
from fractions import Fraction

from audio_pace import basis_points, measure_wav, normalize_standard


def load_policy(path):
    policy = json.loads(path.read_text(encoding="utf-8-sig"))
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
