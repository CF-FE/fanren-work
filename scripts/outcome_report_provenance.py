"""Attest proven Fanren native reporting activity for Decision Service."""

import hmac
import os
from hashlib import sha256
from uuid import UUID

from decision_service.project_rules import instant
from decision_service.storage import canonical


KEY_ENV = "DECISION_OUTCOME_REPORT_ATTESTATION_KEY"


def native_id(value):
    if not isinstance(value, str):
        return None
    try:
        return value if str(UUID(value)) == value else None
    except ValueError:
        return None


def original_marker(thread, row):
    if (row is None or row.get("type") != "comment" or row.get("deleted_at") is not None
            or row.get("revision") != 1 or not thread.in_scope(row)):
        return None
    try:
        created_at = instant(row["created_at"])
        if instant(row["updated_at"]) != created_at:
            return None
        payload = thread.fields(row)
    except (KeyError, TypeError, ValueError):
        return None
    return (payload, created_at) if payload is not None else None


def outbound_scope(thread):
    site = thread.site
    windows = thread.policy.get("service_windows")
    if isinstance(windows, dict):
        if any(not isinstance(row, dict) or row.get("scene_id") != scene
               for scene, row in windows.items()):
            raise ValueError("service_windows scene key differs from its binding")
        windows = list(windows.values())
    if not isinstance(windows, list):
        raise ValueError("service_windows must be a list or a scene mapping")
    fields = ("project_id", "scene_id", "sample_kind")
    scopes = []
    for row in windows:
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip()
                                            for k in fields):
            raise ValueError("invalid service_windows binding")
        if tuple(row[k] for k in fields) == (site.project_id, site.scene, site.sample_kind):
            scopes.append(row.get("caller_scope"))
    if len(scopes) != 1 or not isinstance(scopes[0], str) or not scopes[0].strip():
        raise ValueError("report attestation requires one bound service caller scope for this scenario")
    return scopes[0]


def source_actor(row):
    kind, actor_id = row.get("author_type"), native_id(row.get("author_id"))
    if kind in {"agent", "member"} and actor_id is not None:
        return {"kind": kind, "id": actor_id}
    return None


def native_run_matches(run, site, actor_id):
    return run is not None and (run["issue_id"], run["workspace_id"], run["agent_id"]) == (
        site.task_id, site.workspace_id, actor_id,
    )


def dot_source(thread, report, reporter, reviewer_id, owner_id, scope, execution_at, report_at):
    followup_id = native_id(report.get("dot_followup_comment_id"))
    if followup_id is None:
        return None
    configured = thread.policy.get("outcome_report_dot_sender")
    row = thread.comments.get(followup_id)
    proof = original_marker(thread, row)
    if configured is None or proof is None or source_actor(row) != configured:
        return None
    marker, sent_at = proof
    addressed_to = marker.get("target_id")
    request = native_id(marker.get("request_id"))
    lines = row["content"].splitlines()
    # The existing Multica gateway supplies both the directed mention and its
    # native idempotency marker. A prose report of a reminder is insufficient.
    if (marker.get("kind") != "result_followup" or request is None or len(lines) < 2
            or not lines[0].endswith(f"](mention://agent/{addressed_to})")
            or not lines[1].startswith(f"`audit-handoff:{request}:")
            or not lines[1].endswith("`") or native_id(lines[1][len(f"`audit-handoff:{request}:"):-1]) is None
            or addressed_to not in {reporter["id"], reviewer_id, owner_id} or not execution_at < sent_at < report_at
            or any(marker.get(key) != value for key, value in scope.items() if key != "verification_comment_id")
            or marker.get("verification_comment_id") not in {None, scope["verification_comment_id"]}):
        return None
    return {"actor": configured, "reference": thread.reference(followup_id)}


def attested_report(thread, prep, body, registration_id):
    secret = os.environ.get(KEY_ENV)
    if secret is None:
        return None
    if len(secret) < 32:
        raise ValueError("configured result report attestation key is too short")
    caller_scope = outbound_scope(thread)
    site = thread.site
    owner_id, reviewer_id = thread.policy["lead_id"], prep["reviewer_id"]
    if site.owner_ref != f"agent:{owner_id}":
        raise ValueError("result report signer is outside the frozen registration ownership")
    native_owner = {"kind": "agent", "id": owner_id}
    verifier = {"kind": "agent", "id": reviewer_id}
    verification_id = body["verification"]["event_id"]
    verification_row = thread.comments.get(verification_id)
    original = original_marker(thread, verification_row)
    if original is None or source_actor(verification_row) != verifier:
        return None
    verified, verification_at = original
    evidence_refs = verified.get("evidence_refs")
    if ((verified.get("kind"), verified.get("unit_id"), verified.get("execution_comment_id"),
         verified.get("registration_id"), verified.get("registration_revision"), verification_at) !=
            ("verification", site.unit_id, body["execution"]["event_id"], body["verification_registration_id"],
             body["verification_registration_revision"], instant(body["verification"]["occurred_at"]))
            or (verified.get("outcome"), verified.get("reason")) != (body["outcome"], body["reason"])
            or not isinstance(evidence_refs, list) or any(not isinstance(ref, str) for ref in evidence_refs)
            or list(dict.fromkeys(evidence_refs)) != body["evidence_refs"]):
        return None
    actual_run = native_id(os.environ.get("MULTICA_TASK_ID"))
    if (actual_run is None or os.environ.get("MULTICA_AGENT_ID") != owner_id
            or os.environ.get("MULTICA_WORKSPACE_ID") != site.workspace_id):
        return None
    rows = thread.query([*thread.native, "issue", "runs", site.task_id])
    by_id = {run["id"]: run for run in rows}
    current = by_id.get(actual_run)
    if (len(by_id) != len(rows) or not native_run_matches(current, site, owner_id) or current["status"] != "running"
            or not native_run_matches(by_id.get(verification_row.get("source_task_id")), site, reviewer_id)):
        return None
    proof = {
        "verifier": verifier, "native_reporter": None, "represented": None, "report_reference": None,
        "delegation_reference": None, "dot_followup": None,
    }
    scope = {
        "registration_id": registration_id, "registration_revision": body["verification_registration_revision"],
        "artifact_version": site.target_version, "unit_id": site.unit_id,
        "execution_comment_id": body["execution"]["event_id"],
        "verification_comment_id": verification_id,
    }
    if body["verification_registration_id"] == registration_id:
        proof.update(original_native_report(thread, body, scope, verification_at, native_owner, verifier, by_id))
    # The service model owns canonical time and optional-field normalization.
    # Import here so an ordinary installation without the optional key does
    # not depend on the new provenance support.
    from decision_service.v2_decision_outcomes import ObserveOutcome

    checked = ObserveOutcome.model_validate({**body, "report_attestation": {**proof, "signature": "0" * 64}})
    business = checked.model_dump(exclude={"report_attestation"})
    message = canonical(["decision-service.outcome-report.v1", site.project_id, registration_id,
                         caller_scope, business, proof]).encode("utf-8")
    return {**proof, "signature": hmac.new(secret.encode("utf-8"), message, sha256).hexdigest()}


def original_native_report(thread, body, scope, verification_at, native_owner, verifier, runs):
    site, owner_id = thread.site, native_owner["id"]
    candidates = []
    for row in thread.comments.values():
        reporter = source_actor(row)
        if (reporter is None or reporter["kind"] != "agent"
                or not native_run_matches(runs.get(row.get("source_task_id")), site, reporter["id"])):
            continue
        evidence = original_marker(thread, row)
        if evidence is None:
            continue
        report, report_at = evidence
        if (report.get("kind") != "result_report" or report_at <= verification_at
                or any(report.get(key) != value for key, value in scope.items())):
            continue
        represented, delegation_row = None, None
        if reporter != native_owner:
            delegate_id = native_id(report.get("delegation_comment_id"))
            delegation_row = thread.comments.get(delegate_id)
            delegation = original_marker(thread, delegation_row)
            if (delegation is None or source_actor(delegation_row) != native_owner
                    or not native_run_matches(runs.get(delegation_row.get("source_task_id")), site, owner_id)):
                continue
            permitted, granted_at = delegation
            if (permitted.get("kind") != "result_report_delegation" or permitted.get("delegate") != reporter
                    or not verification_at < granted_at < report_at
                    or any(permitted.get(key) != value for key, value in scope.items())):
                continue
            represented = native_owner
        candidates.append((row, reporter, represented, delegation_row, report, report_at))
    if len(candidates) != 1:
        return {}
    row, reporter, represented, delegation_row, report, report_at = candidates[0]
    return {
        "native_reporter": reporter, "represented": represented,
        "report_reference": thread.reference(row["id"]),
        "delegation_reference": thread.reference(delegation_row["id"]) if delegation_row is not None else None,
        "dot_followup": dot_source(thread, report, reporter, verifier["id"], owner_id, scope,
                                   instant(body["execution"]["occurred_at"]), report_at),
    }
