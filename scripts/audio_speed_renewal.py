"""Derive the next bounded audio repair from a confirmed speed failure."""

from decimal import Decimal
import hashlib
import re
from uuid import UUID

from decision_service.project_rules import Site, instant, stable_id
from audio_rework import budget, scope


SPEED_METHOD = "rms-184-10ms-trim-outer-silence"


def qualify(criterion, outcome, defect, measurement, execution_refs, review_refs, segments):
    thresholds = re.findall(r"(?:语速|字速)(?:至少|不低于|≥)参考值\s*(\d{1,3}(?:\.\d{1,2})?)\s*[%％]", criterion)
    if len(thresholds) != 1 or not (target := int(Decimal(thresholds[0]) * 100)):
        raise ValueError("speed renewal requires one explicit, frozen reference speed")
    if (outcome, defect) != ("not_met", "fail") or not isinstance(measurement, dict):
        raise ValueError("speed renewal needs the independent direct speed failure")
    if measurement.get("method") != SPEED_METHOD or measurement.get("minimum_ratio_bps") != target:
        raise ValueError("speed evidence does not match the frozen threshold and measurement method")
    ratio = measurement.get("actual_ratio_bps")
    if type(ratio) is not int or not 0 <= ratio < target:
        raise ValueError("the scoped artifact did not fail the frozen speed target")
    artifact = measurement.get("artifact_sha256")
    if (not valid_hash(artifact) or f"sha256:{artifact}" not in execution_refs
            or f"sha256:{artifact}" not in review_refs):
        raise ValueError("speed measurement is not bound to the executed and reviewed artifact")
    parts = measurement.get("segments")
    if not isinstance(parts, list) or not segments or len(parts) != len(segments):
        raise ValueError("measure each of the original segments in its frozen order")
    failed, reuse = [], {}
    for index, part in enumerate(parts):
        if not isinstance(part, dict):
            raise ValueError("missing segment timing evidence")
        digest, speed = part.get("sha256"), part.get("actual_ratio_bps")
        if (not valid_hash(digest) or f"sha256:{digest}" not in execution_refs
                or type(speed) is not int or speed < 0):
            raise ValueError("segment timing evidence does not match the executed audio")
        if speed < target:
            failed.append(index)
        else:
            reuse[str(index)] = digest
    if not failed:
        raise ValueError("no segment was demonstrated to need another generation")
    return {"artifact_sha256": artifact, "minimum_ratio_bps": target,
            "indexes": failed, "reuse": reuse}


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
    return {"ref": ref, "actor_id": record["author_id"], "actor_type": record["author_type"],
            "created_at": record["created_at"], "sha256": digest}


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
    old_thread = type(thread)(thread.policy, prior)
    execution_id, review_id = result["execution"]["event_id"], result["verification"]["event_id"]
    execution, _ = old_thread.receipt(execution_id, "execution", preparation["producer_id"])
    review, _ = old_thread.receipt(review_id, "verification", preparation["reviewer_id"])
    if site.facts["defect_ref"] not in (old_thread.reference(execution_id), old_thread.reference(review_id)):
        raise ValueError("the renewal defect must reference this measured original execution or review")
    if (review["execution_comment_id"] != execution_id or review["artifact_version"] != prior.target_version
            or execution["artifact_version"] != prior.target_version or review["outcome"] != result["outcome"]
            or review["registration_id"] != site.prior_registration_id
            or execution["audio_scope"] != scope(prior.facts) or review["audio_scope"] != execution["audio_scope"]
            or result["verification"]["evidence_ref"] != old_thread.reference(review_id)
            or result["execution"]["evidence_ref"] != old_thread.reference(execution_id)):
        raise ValueError("the confirmed outcome does not match the original producer and reviewer records")
    renewal = qualify(prior.success_criteria, result["outcome"], review["checks"]["target_defect"],
                      review.get("speed_measurement"), execution["evidence_refs"], review["evidence_refs"],
                      old_budget["segments"])
    renewal["adjustments"] = adjustments_for(site.facts.get("speed_adjustments"),
                                              prior.facts.get("speed_adjustments"), renewal["indexes"])
    renewal["source_registration_id"] = site.prior_registration_id
    authority_key = stable_id("fanren-speed-failure", (*site.identity()[:5], renewal["artifact_sha256"]))
    origin = {"ref": old_thread.reference(review_id), "actor_id": preparation["reviewer_id"],
              "actor_type": "agent", "created_at": result["verification"]["occurred_at"]}
    return {"role": "speed_renewal", "origin": origin, "poster": permit, "scope": new_budget,
            "authority_key": authority_key, "renewal": renewal}
