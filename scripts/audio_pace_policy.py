"""Apply an explicitly selected project policy to a frozen measurement reference."""

import json

from audio_pace import basis_points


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
