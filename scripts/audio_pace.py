"""Measure speech pace and limit further claims to a previously planned sample."""

import array
from fractions import Fraction
import hashlib
from io import BytesIO
import re
import sys
import wave
from pathlib import Path


def basis_points(count, frames, sample_rate, reference_count, reference_frames, reference_rate):
    """Return the exact rate ratio in basis points, before display rounding."""
    return Fraction(count * sample_rate * reference_frames * 10000,
                    frames * reference_count * reference_rate)


def _positive(value, field):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def normalize_standard(standard):
    if not isinstance(standard, dict):
        raise ValueError("the measurement requires a reference and a detector")
    fields = ("unit", "reference_id", "reference_units", "reference_effective_frames",
              "reference_sample_rate_hz", "minimum_ratio_bps")
    normalized = {key: standard.get(key) for key in fields}
    for key in fields[:2]:
        if not isinstance(normalized[key], str) or not normalized[key].strip():
            raise ValueError(f"{key} must identify the count unit or frozen reference")
    for key in fields[2:]:
        _positive(normalized[key], key)
    detector = standard.get("detector")
    if not isinstance(detector, dict) or detector.get("kind") not in ("sample_peak", "frame_peak", "frame_rms"):
        raise ValueError("detector.kind must be sample_peak, frame_peak, or frame_rms")
    raw_threshold = detector.get("threshold_pcm16")
    if (type(raw_threshold) not in (str, int)
            or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,9})?", str(raw_threshold))):
        raise ValueError("threshold_pcm16 must be an exact decimal PCM16 amplitude")
    threshold = Fraction(raw_threshold)
    if not 0 < threshold < 32768:
        raise ValueError("threshold_pcm16 must be within the PCM16 amplitude range")
    kind = detector["kind"]
    label = detector.get("method", kind)
    if not isinstance(label, str) or not label.strip():
        raise ValueError("detector.method must be a nonempty identifier")
    config = {"kind": kind, "method": label, "threshold_pcm16": str(raw_threshold)}
    if kind != "sample_peak":
        config["window_ms"] = _positive(detector.get("window_ms"), "window_ms")
    normalized["detector"] = config
    return normalized


def measure_wav(path, *, standard, frozen_units, verified_units=None, low_runs=None):
    """Measure this exact mono PCM16 artifact using the caller's frozen standard.

    The caller can provide a same-version verified count. A text count provides
    an estimate, and has no authority over actual speech completeness.
    """
    standard = normalize_standard(standard)
    count = _positive(frozen_units, "frozen_units")
    count_basis = "text_estimate"
    if verified_units is not None:
        if type(verified_units) is not int or verified_units < 0:
            raise ValueError("verified_units must be a nonnegative integer")
        count, count_basis = verified_units, "verified_performance"
    data = Path(path).read_bytes()
    try:
        with wave.open(BytesIO(data), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (1, 2, "NONE"):
                raise ValueError("speech measurement requires mono, uncompressed PCM16 WAV")
            rate, size = wav.getframerate(), wav.getnframes()
            pcm = wav.readframes(size)
    except (EOFError, wave.Error) as exc:
        raise ValueError("invalid PCM WAV") from exc
    if len(pcm) != 2 * size:
        raise ValueError("the WAV PCM payload is shorter than the declared size")
    samples = array.array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    start, end = _effective_range(samples, rate, standard["detector"], low_runs)
    frames = end - start
    ratio = None
    if frames:
        ratio = basis_points(count, frames, rate, standard["reference_units"],
                             standard["reference_effective_frames"], standard["reference_sample_rate_hz"])
    status = "unmeasurable"
    if ratio is not None:
        status = "meets_minimum" if ratio >= standard["minimum_ratio_bps"] else "below_minimum"
    return {
        "artifact_sha256": hashlib.sha256(data).hexdigest(), "standard": standard,
        "unit": standard["unit"], "unit_count": count, "frozen_units": frozen_units,
        "count_basis": count_basis, "sample_rate_hz": rate, "effective_frames": frames,
        "start_frame": start, "end_frame": end,
        "actual_ratio_bps": ratio.numerator // ratio.denominator if ratio is not None else None,
        "status": status,
    }


def _effective_range(samples, rate, detector, low_runs=None):
    threshold = Fraction(detector["threshold_pcm16"])
    if detector["kind"] == "sample_peak":
        first = next((i for i, val in enumerate(samples) if abs(val) > threshold), None)
        if first is None:
            return 0, 0
        last = next(i for i in range(len(samples) - 1, first - 1, -1)
                    if abs(samples[i]) > threshold)
        if low_runs is not None:
            start = None
            for index in range(first, last + 1):
                if abs(samples[index]) <= threshold:
                    if start is None:
                        start = index
                elif start is not None:
                    low_runs.append((start, index))
                    start = None
        return first, last + 1
    step, remainder = divmod(rate * detector["window_ms"], 1000)
    if not step or remainder:
        raise ValueError("window_ms must represent a whole number of frames at the WAV sample rate")
    threshold_squared = threshold * threshold
    use_peak = detector["kind"] == "frame_peak"
    first, last = None, 0
    for index in range(0, len(samples), step):
        window = samples[index:index + step]
        if use_peak:
            active = max(map(abs, window)) > threshold
        else:
            active = sum(value * value for value in window) > threshold_squared * len(window)
        if active:
            if first is None:
                first = index
            elif low_runs is not None and index > last:
                low_runs.append((last, index))
            last = index + len(window)
    return (0, 0) if first is None else (first, last)


def _measured(document, standard, expected_units):
    if not isinstance(document, dict):
        return "missing"
    if not isinstance(digest := document.get("artifact_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return "unmeasurable"
    try:
        reference = normalize_standard(document.get("standard"))
        frozen = _positive(document.get("frozen_units"), "frozen_units")
        rate = _positive(document.get("sample_rate_hz"), "sample_rate_hz")
        count, frames = document.get("unit_count"), document.get("effective_frames")
        if (standard is not None and reference != standard
                or expected_units is not None and frozen != expected_units
                or document.get("unit") != reference["unit"]
                or type(count) is not int or count < 0):
            return "unmeasurable"
        count_basis = document.get("count_basis")
        if (count_basis not in ("text_estimate", "verified_performance")
                or count_basis == "text_estimate" and count != frozen):
            return "unmeasurable"
        _positive(frames, "effective_frames")
    except ValueError:
        return "unmeasurable"
    exact = basis_points(count, frames, rate, reference["reference_units"],
                         reference["reference_effective_frames"], reference["reference_sample_rate_hz"])
    reported = document.get("actual_ratio_bps")
    if type(reported) is not int or reported != exact.numerator // exact.denominator:
        return "unmeasurable"
    return "meets_minimum" if exact >= reference["minimum_ratio_bps"] else "below_minimum"


def _completeness(document, review):
    if (document.get("count_basis") == "verified_performance"
            and document.get("unit_count") != document.get("frozen_units")):
        return "defect"
    if (isinstance(review, dict) and review.get("artifact_sha256") == document["artifact_sha256"]
            and isinstance(review.get("reference"), str) and review["reference"].strip()):
        return review.get("status", "unverified")
    return "unverified"


def _evidence(receipt, standard, expected_units=None):
    if not isinstance(receipt, dict):
        return "missing", "unverified", False, False
    raw, edited = receipt.get("raw"), receipt.get("edited")
    status = _measured(raw, standard, expected_units)
    if status in ("missing", "unmeasurable"):
        return status, "unverified", False, False
    completeness = _completeness(raw, receipt.get("completeness"))
    adopted = receipt.get("adopted_sha256")
    if adopted == raw["artifact_sha256"]:
        return status, completeness, True, False
    edited_adopted = (_measured(edited, standard if standard is not None else normalize_standard(raw["standard"]),
                                raw["frozen_units"]) == "meets_minimum"
                      and adopted == edited["artifact_sha256"]
                      and adopted != raw["artifact_sha256"]
                      and _completeness(edited, receipt.get("edited_completeness")) != "defect")
    return status, completeness, edited_adopted, edited_adopted


def _representative(rows, explicit_id):
    rows = [row for row in rows if row.get("representative_candidate") is True]
    if explicit_id is not None:
        if explicit_id not in {row["slot_id"] for row in rows}:
            raise ValueError("the representative must be a marked whole line in this original planned group")
        return explicit_id
    if not rows:
        return None
    ordered_counts = sorted(row["frozen_units"] for row in rows)
    middle = len(ordered_counts) // 2
    median_twice = ordered_counts[middle - 1] + ordered_counts[middle] if len(rows) % 2 == 0 else 2 * ordered_counts[middle]
    return min(rows, key=lambda row: abs(2 * row["frozen_units"] - median_twice))["slot_id"]


def _reference_scope_error(release, plan_rows):
    """Check the normalized scope against the host's original plan."""
    scope = release.get("scope")
    if (not isinstance(scope, dict) or scope.get("scene") != "audio.continuation-contract"
            or any(not isinstance(scope.get(field), str) or not scope[field].strip()
                   for field in ("project_id", "issue_id", "text_version", "owner_id"))
            or any(row.get("continuation_scope") != scope for row in plan_rows)):
        return "business reference authorization differs from the original continuation scope"
    if (release.get("authorization_status") != "approved"
            or release.get("revoked", False) is not False or release.get("withdrawn", False) is not False):
        return "business reference authorization is missing or withdrawn"
    if (not isinstance(release.get("owner_ref"), str) or not release["owner_ref"].strip()
            or type(release.get("maximum_attempts")) is not int or release["maximum_attempts"] != 1):
        return "owner receipt and one attempt per target are required"
    return None


def _representative_release(release, first, rows, receipts, standard, explicit):
    """Validate a host-verified authorization scoped to exact native slots."""
    awaiting = "awaiting_representative_evidence"
    if not isinstance(release, dict):
        return awaiting, set(), None, "missing or invalid representative authorization"
    mode = release.get("mode", "verified_representative")
    if mode not in ("verified_representative", "approved_reference"):
        return awaiting, set(), None, "unknown representative mode"
    business_reference = mode == "approved_reference"
    representative = release.get("slot_id")
    plan = {row["slot_id"]: row for row in rows}
    if (not isinstance(first, str) or not first or not isinstance(representative, str) or representative == first
            or representative not in plan or plan[representative].get("representative_candidate") is not True
            or explicit is not None and explicit != representative
            or release.get("first_slot_id") != first):
        return awaiting, set(), None, "representative or first slot differs from the original group"

    target_ids = release.get("target_slot_ids")
    voice = release.get("voice_binding")
    if (not isinstance(target_ids, list) or not target_ids
            or any(not isinstance(slot, str) for slot in target_ids)
            or len(set(target_ids)) != len(target_ids)
            or not set(target_ids) <= plan.keys() - {first, representative}):
        return awaiting, set(), representative, "authorized targets differ from the original group"
    if (not isinstance(voice, str) or not voice.strip()
            or any(plan[slot].get("voice_binding") != voice for slot in [representative, *target_ids])):
        return awaiting, set(), representative, "representative and targets must share the authorized voice binding"
    reference_use = "adopted"
    if business_reference:
        scope_error = _reference_scope_error(release, [plan[slot] for slot in [representative, *target_ids]])
        if scope_error:
            return awaiting, set(), representative, scope_error
        reference_use = release.get("reference_use")
        if reference_use not in ("adopted", "reference_only"):
            return awaiting, set(), representative, "business reference use must be explicit"
    adoption_or_ref = "reference_ref" if reference_use == "reference_only" else "adoption_ref"
    if any(not isinstance(release.get(field), str) or not release[field].strip()
           for field in ("version", adoption_or_ref, "authority_ref")):
        return awaiting, set(), representative, "version, adopted or reference receipt and group authorization are required"
    if any(not isinstance(release.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", release[field])
           for field in ("raw_sha256", "artifact_sha256")):
        return awaiting, set(), representative, "original and selected WAV digests are required"

    receipt = receipts.get(representative)
    if not isinstance(receipt, dict):
        return awaiting, set(), representative, "representative has no adopted or reference receipt"
    prefix = "reference" if reference_use == "reference_only" else "adopted"
    if any(receipt.get(key) != release[field] for key, field in (
            (prefix + "_sha256", "artifact_sha256"), (prefix + "_version", "version"),
            (adoption_or_ref, adoption_or_ref), ("voice_binding", "voice_binding"))):
        return awaiting, set(), representative, f"{prefix} version, digest or voice binding differs"

    raw = receipt.get("raw")
    artifact = release["artifact_sha256"]
    if (standard is None or not isinstance(raw, dict)
            or _measured(raw, standard, plan[representative]["frozen_units"]) not in ("meets_minimum", "below_minimum")
            or raw.get("artifact_sha256") != release.get("raw_sha256")):
        return awaiting, set(), representative, "original WAV measurement or digest differs"
    is_edited = artifact != raw["artifact_sha256"]
    selected = receipt.get("edited") if is_edited else raw
    review = release.get("review")
    fields = ("words", "voice", "seams", "representative")
    if not isinstance(selected, dict) or selected.get("artifact_sha256") != artifact:
        return awaiting, set(), representative, "selected WAV measurement missing or mismatched"
    if (not isinstance(review, dict) or review.get("artifact_sha256") != artifact
            or review.get("version") != release["version"]
            or not isinstance(review.get("reference"), str) or not review["reference"].strip()):
        return awaiting, set(), representative, "review is not bound to the selected WAV and version"
    completeness = receipt.get("edited_completeness" if is_edited else "completeness")
    speed = _measured(selected, standard, plan[representative]["frozen_units"])
    if (_completeness(raw, receipt.get("completeness")) == "defect"
            or _completeness(selected, completeness) == "defect" or speed == "below_minimum"
            or any(review.get(key) in ("defect", "fail", "failed", "not_met") for key in (*fields, "overall"))):
        return "repair_required", set(), representative, "selected representative has a verified defect or is below the current minimum"
    if business_reference:
        if speed != "meets_minimum" or review.get("overall") != "accepted":
            return awaiting, set(), representative, "approved same-version listening and current minimum pace are required"
        return "approved_reference_pass", set(target_ids), representative, None
    if (speed != "meets_minimum" or selected.get("count_basis") != "verified_performance"
            or any(review.get(key) != "verified" for key in fields)):
        return awaiting, set(), representative, "same-version verified count, words, voice, joins and representative review required"
    return "edited_representative_pass" if is_edited else "representative_pass", set(target_ids), representative, None


def eligible_slots(plan, ready_ids, first_by_group, receipts, *, representatives=None, standard=None,
                   representative_releases=None):
    """Intersect native readiness with a release decision per explicitly scoped group.

    Order and representative_candidate flags in the plan are stable across restarts.
    Mark only whole lines that cover a typical delivery in the group. An explicit
    representative takes precedence over the nearest-to-median eligible line.
    Receipts are read from the original ledger by the caller. This function
    creates no claims and has no authority to make an unavailable slot ready.
    """
    plan = tuple(plan)
    ids = set()
    grouped = {}
    for row in plan:
        slot, group = row["slot_id"], row["group"]
        _positive(row["frozen_units"], "frozen_units")
        if not all(isinstance(key, str) and key.strip() for key in (slot, group)) or slot in ids:
            raise ValueError("the original plan must identify each unique slot and its group")
        ids.add(slot)
        grouped.setdefault(group, []).append(row)
    ready_ids = set(ready_ids)
    if ready_ids - ids:
        raise ValueError("ready slots must come from the original plan")
    if any(first in ids and all(row["slot_id"] != first for row in grouped.get(group, ()))
           for group, first in first_by_group.items()):
        raise ValueError("a first line in the plan must belong to the original group it releases")
    if standard is not None:
        standard = normalize_standard(standard)
    representatives = {} if representatives is None else representatives
    representative_releases = {} if representative_releases is None else representative_releases
    if (not isinstance(representative_releases, dict)
            or representative_releases.keys() - (grouped.keys() & first_by_group.keys())):
        raise ValueError("representative releases must belong to groups in the original plan")
    decision = {}
    allowed = set()
    for group, rows in grouped.items():
        first = first_by_group.get(group)
        following = [row for row in rows if row["slot_id"] != first]
        candidates = {row["slot_id"] for row in following}
        representative = None
        reason = None
        if group in representative_releases:
            status, permitted, representative, reason = _representative_release(
                representative_releases[group], first, rows, receipts, standard, representatives.get(group))
        elif group not in first_by_group:
            status, permitted = "outside_gate", candidates
        elif not first:
            status, permitted = "awaiting_first", set()
        else:
            first_row = next((row for row in rows if row["slot_id"] == first), None)
            first_receipt = receipts.get(first)
            first_units = first_row["frozen_units"] if first_row else None
            first_speed, first_words, adopted, edited_adopted = _evidence(first_receipt, standard, first_units)
            if first_receipt is None and first_row is not None and first in ready_ids:
                status, permitted = "first_ready", {first}
            elif not following:
                status, permitted = "no_remaining_slots", set()
            elif first_words == "defect":
                status, permitted = "repair_required", set()
            elif first_speed == "meets_minimum" and adopted and first_words == "verified":
                status, permitted = "raw_first_pass", candidates
            elif first_speed == "below_minimum" and not edited_adopted:
                status, permitted = "repair_required", set()
            elif first_speed != "below_minimum":
                status, permitted = "awaiting_first_evidence", set()
            else:
                representative = _representative(following, representatives.get(group))
                target = next((row for row in following if row["slot_id"] == representative), None)
                evidence = receipts.get(representative)
                speed, words, _, _ = _evidence(evidence, standard, target["frozen_units"] if target else None)
                if target is None:
                    status, permitted = "representative_unavailable", set()
                elif evidence is None:
                    status, permitted = "awaiting_representative", {representative}
                elif speed == "below_minimum" or words == "defect":
                    status, permitted = "repair_required", set()
                elif speed == "meets_minimum" and words == "verified":
                    status, permitted = "representative_pass", candidates - {representative}
                else:
                    status, permitted = "awaiting_review", set()
        decision[group] = {"status": status, "first_slot_id": first,
                           "representative_slot_id": representative}
        if reason is not None:
            decision[group]["reason"] = reason
        allowed.update(permitted & ready_ids)
    return {"eligible_slot_ids": [row["slot_id"] for row in plan if row["slot_id"] in allowed],
            "groups": decision}
