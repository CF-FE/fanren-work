"""Derive the next bounded audio repair from a confirmed speed failure."""

from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import re
from uuid import UUID

from decision_service.project_rules import Site, instant, stable_id
from audio_rework import BUDGET, budget, scope


SPEED_METHOD = "rms-184-10ms-trim-outer-silence"
SPEED_METHODS = (
    SPEED_METHOD,
    "rms-dbfs-minus40-10ms-trim-outer-silence",
    "dbfs-minus45-trim-outer-silence",
)
SPEED_UNIT = "pronounced_han_characters/second"
REFERENCE_FIELDS = ("reference_id", "reference_characters", "reference_effective_frames", "reference_sample_rate_hz")


def qualifies_integer(value):
    return type(value) is int and 0 < value <= 2**53


def timing_ratio(timing, count, standard):
    frames, rate = timing.get("effective_frames"), timing.get("sample_rate_hz")
    if (timing.get("pronounced_han_characters") != count or type(timing.get("pronounced_han_characters")) is not int
            or not all(qualifies_integer(value) for value in (frames, rate))):
        raise ValueError("speed evidence needs frozen spoken characters and real effective frames")
    ratio = Fraction(count * rate * standard["reference_effective_frames"] * 10000,
                     frames * standard["reference_characters"] * standard["reference_sample_rate_hz"])
    display = timing.get("actual_ratio_bps")
    if display is not None and (type(display) is not int or display != ratio.numerator // ratio.denominator):
        raise ValueError("reported speed does not match the exact input timing")
    return ratio


def checked_speed_measurement(criterion, measurement, execution_refs, review_refs, segments, *,
                              frozen, execution_slots, execution_artifact_sha256):
    thresholds = re.findall(r"(?:语速|字速)(?:至少|不低于|≥)参考值\s*(\d{1,3}(?:\.\d{1,2})?)\s*[%％]", criterion)
    if len(thresholds) != 1 or not (target := int(Decimal(thresholds[0]) * 100)):
        raise ValueError("speed renewal requires one explicit, frozen reference speed")
    if not isinstance(measurement, dict):
        raise ValueError("a speed conclusion needs the independent measured evidence")
    if (not isinstance(frozen, dict) or not isinstance(frozen.get("reference_id"), str) or not frozen["reference_id"].strip()
            or not all(qualifies_integer(frozen.get(k)) for k in REFERENCE_FIELDS[1:])
            or frozen.get("measurement_unit") != SPEED_UNIT or frozen.get("minimum_ratio_bps") != target):
        raise ValueError("speed renewal needs the structured reference frozen before execution")
    method = frozen.get("method", SPEED_METHOD)
    if (method not in SPEED_METHODS or measurement.get("method") != method
            or measurement.get("minimum_ratio_bps") != target
            or measurement.get("measurement_unit") != SPEED_UNIT
            or any(measurement.get(k) != frozen[k] or type(measurement.get(k)) is not type(frozen[k])
                   for k in REFERENCE_FIELDS)):
        raise ValueError("speed evidence does not match the frozen threshold and measurement method")
    artifact = measurement.get("artifact_sha256")
    if (not valid_hash(artifact) or artifact != execution_artifact_sha256
            or not isinstance(execution_refs, list) or not isinstance(review_refs, list)
            or f"sha256:{artifact}" not in execution_refs
            or f"sha256:{artifact}" not in review_refs):
        raise ValueError("speed measurement is not bound to the executed and reviewed artifact")
    parts, slots = measurement.get("segments"), frozen.get("slots")
    if not segments or not all(isinstance(rows, list) and len(rows) == len(segments)
                               for rows in (parts, slots, execution_slots)):
        raise ValueError("measure each of the original execution slots in its frozen order")
    failed, reuse, names, hashes, counts = [], {}, [], [], []
    for index, (slot, executed, part) in enumerate(zip(slots, execution_slots, parts)):
        if not all(isinstance(value, dict) for value in (slot, executed, part)):
            raise ValueError("missing execution-slot or timing evidence")
        name, count, digest = slot.get("slot_id"), slot.get("pronounced_han_characters"), part.get("sha256")
        origins = [executed.get(key) for key in ("job_id", "reused_from") if executed.get(key) is not None]
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name in names
                or name != executed.get("slot_id") or name != part.get("slot_id")
                or not qualifies_integer(count) or not valid_hash(digest) or digest in hashes
                or (digest == artifact and len(segments) != 1)
                or digest != executed.get("sha256") or f"sha256:{digest}" not in execution_refs
                or len(origins) != 1 or not isinstance(origins[0], str) or not origins[0].strip()):
            raise ValueError("the measurement must bind each unique native slot and original job or reuse receipt")
        if digest == artifact and any(part.get(field) != measurement.get(field)
                                      for field in ("effective_frames", "sample_rate_hz")):
            raise ValueError("the same whole-slot artifact must have the same measured time")
        names.append(name)
        hashes.append(digest)
        counts.append(count)
        speed = timing_ratio(part, count, frozen)
        if speed < target:
            failed.append(index)
        else:
            reuse[str(index)] = digest
    scope_match = {"artifact_sha256": artifact, "minimum_ratio_bps": target,
                   "indexes": failed, "reuse": reuse, "slot_ids": names}
    return scope_match, timing_ratio(measurement, sum(counts), frozen) < target


def qualify(criterion, outcome, defect, measurement, execution_refs, review_refs, segments, *,
            frozen=None, execution_slots=None, execution_artifact_sha256=None):
    if (outcome, defect) != ("not_met", "fail") or not isinstance(measurement, dict):
        raise ValueError("speed renewal needs the independent direct speed failure")
    checked, failed = checked_speed_measurement(
        criterion, measurement, execution_refs, review_refs, segments,
        frozen=frozen, execution_slots=execution_slots, execution_artifact_sha256=execution_artifact_sha256,
    )
    if not failed:
        raise ValueError("the scoped artifact did not fail the frozen speed target")
    if not checked["indexes"]:
        raise ValueError("no segment was demonstrated to need another generation")
    return checked


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def adjustments_for(new, old, failed):
    if not isinstance(new, dict) or set(new) != {str(i) for i in failed}:
        raise ValueError("give one new adjustment for each failed segment only")
    prior = old if isinstance(old, dict) else {}
    result = {}
    for index, text in new.items():
        if not isinstance(text, str) or not text.strip() or text.strip() == prior.get(index):
            raise ValueError("a new round needs a materially changed adjustment on each selected segment")
        result[index] = text.strip()
    return result


def policy_receipt(thread, before):
    pin = thread.policy.get("audio_speed_renewal")
    if not pin:
        raise ValueError("standing audio speed renewal is not enabled")
    if "pilot_source" in pin and pin["pilot_source"]["registration_id"] != thread.site.prior_registration_id:
        raise ValueError("standing speed renewal is limited to the authorized pilot source registration")
    issue_id, comment_id = pin["issue_id"], pin["comment_id"]
    if any(str(UUID(value)) != value for value in (issue_id, comment_id)):
        raise ValueError("standing speed policy needs canonical native references")
    native = [*thread.native, "issue"]
    issue = thread.query([*native, "get", issue_id])
    if (issue["id"], issue["workspace_id"], issue["project_id"]) != (
        issue_id, thread.site.workspace_id, thread.site.project_id
    ):
        raise ValueError("standing speed policy is outside this original project")
    rows = thread.query([*native, "comment", "list", issue_id, "--thread", comment_id, "--full"])
    record = next((row for row in rows if row["id"] == comment_id and row["issue_id"] == issue_id), None)
    if (record is None or record.get("deleted_at") or record["revision"] != 1
            or record["author_type"] not in ("member", "user") or record["author_id"] != pin["actor_id"]
            or record["author_id"] not in thread.policy["audio_authorizers"]
            or instant(record.get("updated_at") or record["created_at"]) != instant(record["created_at"])
            or instant(record["created_at"]) > instant(before)):
        raise ValueError("standing speed policy needs the original immutable approved member record")
    digest = hashlib.sha256(record["content"].encode("utf-8")).hexdigest()
    ref = f"multica:{thread.site.origin.instance_id}:{issue_id}:comment:{comment_id}"
    if digest != pin["sha256"] or ref != thread.site.facts["action_authorization_ref"]:
        raise ValueError("speed renewal refers to a different standing policy")
    from audio_authorization import decode_stored
    for update in rows:
        if (update["issue_id"], update["author_id"], update["author_type"]) != (issue_id, record["author_id"], record["author_type"]) \
                or update.get("deleted_at") or instant(update["created_at"]) < instant(record["created_at"]):
            continue
        document = thread.document(update)
        if document and comment_id in document:
            fields = decode_stored(document)
            if (fields.get("kind"), fields.get("state")) == ("authorization", "revoked") and any(
                fields.get(key) in (comment_id, ref) for key in ("authorization_comment_id", "approval_ref")
            ):
                raise ValueError("the standing audio speed authorization was revoked")
    return {"ref": ref, "actor_id": record["author_id"], "actor_type": record["author_type"],
            "created_at": record["created_at"], "sha256": digest}


def carried_standard(old_thread, source_registration_id, preparation):
    """Read an existing standard or a host-verified pre-existing native reference."""
    prior = old_thread.site
    if "speed_standard" in prior.facts:
        return prior.facts["speed_standard"], None
    pin = old_thread.policy.get("audio_prior_speed_standards", {}).get(source_registration_id)
    if pin is None:
        raise ValueError("the source has no structured or historically verified speed reference")
    row = old_thread.comments.get(pin["comment_id"])
    if (row is None or not old_thread.in_scope(row) or row.get("deleted_at") or row["revision"] != 1
            or row["author_type"] != "agent"
            or row["author_id"] not in (preparation["producer_id"], preparation["reviewer_id"])
            or instant(row.get("updated_at") or row["created_at"]) != instant(row["created_at"])
            or instant(row["created_at"]) >= instant(prior.observed_at)
            or hashlib.sha256(row["content"].encode("utf-8")).hexdigest() != pin["sha256"]
            or pin["transcript_sha256"] != prior.facts["transcript_sha256"]):
        raise ValueError("the historical reference must match an unchanged original-role record from before this decision")
    return pin["standard"], old_thread.reference(row["id"])


def executed_speed_manifest(execution, source_run, prior, source_id, standard, historical):
    """Use the producer's explicit main/slot roles or the retained Win split receipt."""
    artifact = execution.get("speed_artifact_sha256")
    slots = execution.get("speed_slots")
    refs = execution["evidence_refs"]
    if artifact is not None or slots is not None or not historical:
        return artifact, slots, refs
    action_keys, raw_digests, pace = (
        execution.get("api_actions"), execution.get("wav_sha256"), execution.get("pace")
    )
    slots = standard["slots"]
    if (not isinstance(refs, list) or not isinstance(pace, dict)
            or not isinstance(source_run, str) or not source_run
            or not all(isinstance(items, list) and len(items) == len(slots) for items in (action_keys, raw_digests))
            or execution.get("registration_id") != source_id
            or type(execution.get("registration_revision")) is not int or execution["registration_revision"] < 1):
        raise ValueError("the retained Win execution needs its original main asset and actual per-slot actions")
    episode, revision = prior.facts["episode_id"], prior.facts["transcript_revision"]
    main_filename = prior.facts["segment_id"] + ".wav"
    main = pace.get(main_filename)
    if not isinstance(main, dict) or not valid_hash(main.get("sha256")) or f'sha256:{main["sha256"]}' not in refs:
        raise ValueError("the original execution did not label the joined main asset")
    slot_results, all_refs = [], list(refs)
    for index, (slot, action, digest) in enumerate(zip(slots, action_keys, raw_digests), start=1):
        name = slot["slot_id"]
        expected = "/".join((source_run, episode, revision, prior.facts["segment_id"].lower() + "-split", source_id,
                             f'r{execution["registration_revision"]}', name, "generate_custom_voice", "1"))
        part = pace.get(f"part{index}.wav")
        if (action != expected or not valid_hash(digest) or not isinstance(part, dict) or
                part.get("sha256") != digest):
            raise ValueError("the retained Win execution must identify each actual slot, original action and wave")
        slot_results.append({"slot_id": name, "job_id": action, "sha256": digest})
        all_refs.append(f"sha256:{digest}")
    return main["sha256"], slot_results, all_refs


def retained_review_scope(site, source_id, review):
    expected = scope(site.facts)
    return ("speed_standard" not in expected
            and (review.get("registration_id"), review.get("artifact_version")) == (source_id, site.target_version)
            and review.get("audio_scope") == {key: value for key, value in expected.items() if key not in BUDGET})


def check_retained_execution(pilot, thread, preparation, source_id, execution_id, execution, expected, original_budget):
    site = thread.site
    visible_scope = {key: value for key, value in expected.items() if key not in BUDGET}
    proof = preparation.get("audio_authorization")
    if (execution.get("audio_scope") != visible_scope or proof is None or proof["role"] == "speed_renewal"
            or execution.get("registration_id") != source_id or "speed_standard" in expected
            or execution.get("transcript_sha256") != original_budget["transcript_sha256"]
            or original_budget["max_generation_per_segment"] != 1):
        raise ValueError("the original execution does not match the frozen audio scope")
    confirmed, prepared_at = thread.receipt(preparation["comment_id"], "prepare", pilot.policy["lead_id"])
    if (confirmed.get("audio_scope") != expected or confirmed.get("execution_started") is not False
            or (confirmed.get("producer_id"), confirmed.get("reviewer_id")) !=
               (preparation["producer_id"], preparation["reviewer_id"])):
        raise ValueError("the historical execution must match the original preparation and frozen roles")
    _, adoption_at = thread.receipt(execution["adoption_comment_id"], "adoption", pilot.policy["lead_id"])
    native = thread.comments[execution_id]
    thread.check_audio_authorization(expected, adoption_at, valid_until=native["created_at"], frozen=proof)
    with pilot.rules.transaction() as conn:
        original_target = conn.execute("""SELECT receipt FROM fanren_outcome_outbox
            WHERE id=? AND operation='target' AND receipt IS NOT NULL""", (source_id,)).fetchone()
    if original_target is None:
        raise ValueError("historical execution needs the original online target acknowledgement")
    target = json.loads(original_target["receipt"])["target"]
    if ((target["registration_id"], target["project_id"], target["registration_revision"]) !=
            (source_id, site.project_id, execution.get("registration_revision"))
            or not instant(prepared_at) <= instant(target["frozen_at"]) <= instant(adoption_at)):
        raise ValueError("historical execution must match the target frozen before the actual adoption")


def check_renewal_slots(pilot, thread, preparation, slots):
    permit = preparation.get("audio_authorization") or {}
    if permit.get("role") != "speed_renewal":
        return
    renewal = permit["renewal"]
    previous_id = renewal["source_registration_id"]
    if previous_id != thread.site.prior_registration_id or [slot["slot_id"] for slot in slots] != renewal["slot_ids"]:
        raise ValueError("the executed slots must match the frozen renewal")
    reuse = renewal["reuse"]
    prior_refs = ()
    checked_refs = set()
    if reuse:
        with pilot.rules.transaction() as conn:
            prior_preparation, _, prior_snapshot = pilot.state(conn, previous_id)
        prior = Site.model_validate(prior_snapshot)
        prior_thread = type(thread)(thread.policy, prior)
        action = pilot.confirmed_registration(previous_id)["first_effective_action"]
        if not action:
            raise ValueError("reuse requires the confirmed predecessor action")
        prior_refs = action["evidence_refs"]
    for index, slot in enumerate(slots):
        reference = slot.get("reused_from")
        if index in renewal["indexes"]:
            if reference is not None:
                raise ValueError("a generation slot cannot be reported as reused")
            continue
        if reuse.get(str(index)) != slot["sha256"] or not reference or reference not in prior_refs:
            raise ValueError("reuse must match the frozen digest and confirmed predecessor action")
        if reference in checked_refs:
            continue
        comment = reference.rsplit(":", 1)[-1]
        original, occurred = prior_thread.receipt(comment, "execution", prior_preparation["producer_id"])
        if (reference != prior_thread.reference(comment) or original.get("registration_id", previous_id) != previous_id
                or original["artifact_version"] != prior.target_version
                or instant(occurred) != instant(action["occurred_at"])):
            raise ValueError("reuse must identify the original producer execution receipt")
        checked_refs.add(reference)


def checked_audio_receipts(pilot, thread, preparation, source_id, execution_id, execution, review):
    """Reconcile the speed result before publishing it, regardless of scope shape."""
    site = thread.site
    expected = scope(site.facts)
    partial_execution = execution.get("audio_scope") != expected
    partial_review = retained_review_scope(site, source_id, review)
    measurement = review.get("speed_measurement")
    checks = review.get("checks")
    speed_check = checks.get("target_defect") if isinstance(checks, dict) else None
    has_standard = ("speed_standard" in expected or source_id in thread.policy.get("audio_prior_speed_standards", {}))
    needs_speed_proof = (partial_execution or partial_review or measurement is not None
                         or (has_standard and speed_check in ("pass", "fail")))
    if not needs_speed_proof:
        return execution, review

    original_budget = budget(site.facts)
    if partial_execution:
        check_retained_execution(pilot, thread, preparation, source_id, execution_id, execution, expected, original_budget)
    standard, historical_ref = carried_standard(thread, source_id, preparation)
    if ((review.get("registration_id"), review.get("artifact_version"), review.get("execution_comment_id")) !=
            (source_id, site.target_version, execution_id)
            or (not (partial_review and historical_ref) and review.get("audio_scope") != expected)):
        raise ValueError("the speed review must refer to the same original execution and frozen scope")
    allowed = {*REFERENCE_FIELDS, "measurement_unit", "method", "minimum_ratio_bps", "artifact_sha256",
               "pronounced_han_characters", "effective_frames", "sample_rate_hz", "actual_ratio_bps", "segments"}
    if not isinstance(measurement, dict) or measurement.keys() - allowed:
        raise ValueError("the review needs unambiguous native speed evidence")
    artifact, slots, refs = executed_speed_manifest(
        execution, thread.comments[execution_id].get("source_task_id"), site, source_id, standard, historical_ref is not None,
    )
    _, failed = checked_speed_measurement(
        site.success_criteria, measurement, refs, review.get("evidence_refs"),
        original_budget["segments"], frozen=standard, execution_slots=slots, execution_artifact_sha256=artifact,
    )
    check_renewal_slots(pilot, thread, preparation, slots)
    if speed_check != ("fail" if failed else "pass") or (failed and review["outcome"] != "not_met"):
        raise ValueError("the speed conclusion contradicts the frozen measurement")
    if partial_execution:
        execution = {**execution, "audio_scope": expected}
    if partial_review:
        review = {**review, "audio_scope": expected}
    return execution, review


def authorization(pilot, thread, before, *, allow_newer_review=False):
    site = thread.site
    permit = policy_receipt(thread, before)
    if site.prior_registration_id is None:
        raise ValueError("speed renewal requires a prior failed registration")
    with pilot.rules.transaction() as conn:
        preparation, _, previous = pilot.state(conn, site.prior_registration_id)
    prior = Site.model_validate(previous)
    if prior.identity()[:5] != site.identity()[:5] or prior.target_version == site.target_version:
        raise ValueError("speed renewal must stay on the original project, slot and version chain")
    old_budget, new_budget = budget(prior.facts), budget(site.facts)
    if new_budget != {**old_budget, "max_generation_per_segment": 1} or any(
        prior.facts[key] != site.facts[key] for key in ("episode_id", "segment_id", "line_text",
                                                       "voice_reference", "transcript_revision")
    ):
        raise ValueError("speed renewal must preserve frozen words, voice and segment boundaries")
    old_thread = type(thread)(thread.policy, prior)
    standard, reference_ref = carried_standard(old_thread, site.prior_registration_id, preparation)
    if site.facts.get("speed_standard") != standard:
        raise ValueError("speed renewal cannot replace the prior frozen reference")
    state = pilot.current(site.prior_registration_id, "/outcome")
    reference = state.get("reference")
    if (state.get("status") != "not_met" or not reference
            or (reference["registration_id"], reference["project_id"]) != (site.prior_registration_id, site.project_id)):
        raise ValueError("the prior artifact has no current confirmed direct failure")
    exact = pilot.current(site.prior_registration_id, f'/outcome/observations/{reference["revision"]}')
    result = exact["observation"]
    if (exact["reference"] != reference or exact["current"] is not True or result["outcome"] != "not_met"
            or result["application"]["effective_candidate_id"] != "retake-segment"
            or result["application_artifact_version"] != prior.target_version
            or result["verification_artifact_version"] != prior.target_version
            or (not allow_newer_review and instant(result["recorded_at"]) > instant(before))):
        raise ValueError("speed renewal requires the exact prior same-product failure before freeze")
    execution_id, review_id = result["execution"]["event_id"], result["verification"]["event_id"]
    execution, _ = old_thread.receipt(execution_id, "execution", preparation["producer_id"])
    review, _ = old_thread.receipt(review_id, "verification", preparation["reviewer_id"])
    execution, review = checked_audio_receipts(
        pilot, old_thread, preparation, site.prior_registration_id, execution_id, execution, review,
    )
    if site.facts["defect_ref"] not in (old_thread.reference(execution_id), old_thread.reference(review_id)):
        raise ValueError("the renewal defect must reference this measured original execution or review")
    if (review["execution_comment_id"] != execution_id or review["artifact_version"] != prior.target_version
            or execution["artifact_version"] != prior.target_version or review["outcome"] != result["outcome"]
            or review["registration_id"] != site.prior_registration_id
            or execution["audio_scope"] != scope(prior.facts) or review["audio_scope"] != execution["audio_scope"]
            or result["verification"]["evidence_ref"] != old_thread.reference(review_id)
            or result["execution"]["evidence_ref"] != old_thread.reference(execution_id)):
        raise ValueError("the confirmed outcome does not match the original producer and reviewer records")
    artifact, slots, refs = executed_speed_manifest(
        execution, old_thread.comments[execution_id].get("source_task_id"), prior,
        site.prior_registration_id, standard, reference_ref is not None,
    )
    renewal = qualify(prior.success_criteria, result["outcome"], review["checks"]["target_defect"],
                      review.get("speed_measurement"), refs, review["evidence_refs"],
                      old_budget["segments"], frozen=standard, execution_slots=slots,
                      execution_artifact_sha256=artifact)
    pin = thread.policy["audio_speed_renewal"]
    if "pilot_source" in pin:
        allowed = pin["pilot_source"]
        actual = [renewal["slot_ids"][index] for index in renewal["indexes"]]
        if allowed["artifact_sha256"] != renewal["artifact_sha256"] or allowed["slot_ids"] != actual:
            raise ValueError("the original failure asset or authorized pilot slots differ")
    renewal["adjustments"] = adjustments_for(site.facts.get("speed_adjustments"),
                                              prior.facts.get("speed_adjustments"), renewal["indexes"])
    renewal["source_registration_id"] = site.prior_registration_id
    if reference_ref:
        renewal["historical_standard_ref"] = reference_ref
    authority_key = stable_id("fanren-speed-failure", (*site.identity()[:5], renewal["artifact_sha256"]))
    origin = {"ref": old_thread.reference(review_id), "actor_id": preparation["reviewer_id"],
              "actor_type": "agent", "created_at": result["verification"]["occurred_at"]}
    return {"role": "speed_renewal", "origin": origin, "poster": permit, "scope": new_budget,
            "authority_key": authority_key, "renewal": renewal}
