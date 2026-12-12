import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from cover_outcome import NativeThread
from outcome_report_provenance import KEY_ENV, attested_report


def build_original_thread(monkeypatch):
    project, issue, workspace, root, owner, reviewer, deputy, dot, active, deputy_run, audit_run = (
        str(uuid4()) for _ in range(11)
    )
    for name, value in {
        KEY_ENV: "fixture scoped result attestation key",
        "MULTICA_WORKSPACE_ID": workspace, "MULTICA_AGENT_ID": owner, "MULTICA_TASK_ID": active,
    }.items():
        monkeypatch.setenv(name, value)
    thread = object.__new__(NativeThread)
    thread.site = SimpleNamespace(
        project_id=project, task_id=issue, workspace_id=workspace,
        sample_kind="natural", scene="audio.targeted-rework", owner_ref=f"agent:{owner}",
        target_version="audio-unit-r4", unit_id="11-06:P023",
        origin=SimpleNamespace(instance_id="fixture", parent_comment_id=root),
    )
    thread.policy = {
        "lead_id": owner, "outcome_report_dot_sender": {"kind": "member", "id": dot},
        "service_windows": [{"project_id": project, "scene_id": thread.site.scene,
                             "sample_kind": thread.site.sample_kind, "caller_scope": "owner-scope"}],
    }
    thread.comments = {root: {"id": root, "parent_id": None, "content": "Original task thread", "type": "comment"}}
    thread.native = ["fixture-native"]
    runs = [
        {"issue_id": issue, "workspace_id": workspace, "id": name, "agent_id": actor, "status": status}
        for name, actor, status in [(active, owner, "running"), (deputy_run, deputy, "completed"),
                                     (audit_run, reviewer, "completed")]
    ]

    def query(command):
        assert command == ["fixture-native", "issue", "runs", issue]
        return runs

    thread.query = query
    registration, execution, verification = (str(uuid4()) for _ in range(3))
    scope = {
        "registration_id": registration, "registration_revision": 6,
        "artifact_version": thread.site.target_version, "unit_id": thread.site.unit_id,
        "execution_comment_id": execution, "verification_comment_id": verification,
    }

    def event(kind, author_id, time, *, header="", identifier=None, author_type="agent", parent=root, **changes):
        identifier = identifier or str(uuid4())
        row = {
            "id": identifier, "issue_id": issue, "parent_id": parent, "type": "comment",
            "author_type": author_type, "author_id": author_id, "revision": 1,
            "created_at": time, "updated_at": time,
            "source_task_id": {owner: active, deputy: deputy_run, reviewer: audit_run}.get(author_id),
            "content": header + "FANREN-ADR005\n" + json.dumps({"kind": kind, **scope, **changes}),
        }
        thread.comments[identifier] = row
        return row

    body = {
        "revision": 1, "application_registration_revision": 6, "application_event_id": "application-receipt",
        "application_revision": 1, "verification_registration_id": registration, "verification_registration_revision": 6,
        "execution": {"event_id": execution, "occurred_at": "2026-12-02T14:42:30Z",
                      "evidence_ref": thread.reference(execution)},
        "verification": {"event_id": verification, "occurred_at": "2026-12-02T15:08:36Z",
                         "evidence_ref": thread.reference(verification)},
        "outcome": "not_met", "reason": "Frozen target not reached", "evidence_refs": ["sha256:first"],
    }
    event("verification", reviewer, body["verification"]["occurred_at"], identifier=verification,
          outcome=body["outcome"], reason=body["reason"], evidence_refs=body["evidence_refs"])
    return SimpleNamespace(thread=thread, scope=scope, event=event, runs=runs, registration=registration,
                           body=body, owner=owner, reviewer=reviewer, deputy=deputy, dot=dot)


original_thread = pytest.fixture(build_original_thread, name="original_thread")


def signed(fixture):
    return attested_report(fixture.thread, {"reviewer_id": fixture.reviewer}, fixture.body, fixture.registration)


def test_optional_key_preserves_ordinary_report_and_direct_does_not_alias_reviewer(original_thread, monkeypatch):
    f = original_thread
    plain = signed(f)
    assert plain["verifier"] == {"kind": "agent", "id": f.reviewer}
    assert plain["native_reporter"] is None and plain["report_reference"] is None
    report = f.event("result_report", f.owner, "2026-12-02T15:10:00Z")
    proved = signed(f)
    assert proved["verifier"] == {"kind": "agent", "id": f.reviewer}
    assert proved["native_reporter"] == {"kind": "agent", "id": f.owner}
    assert proved["represented"] is None and proved["dot_followup"] is None
    assert proved["report_reference"] == f.thread.reference(report["id"])
    assert signed(f) == proved
    f.body["reason"] = "Claim does not match the signed native verification"
    assert signed(f) is None
    monkeypatch.delenv(KEY_ENV)
    assert signed(f) is None
    monkeypatch.setenv(KEY_ENV, "bad")
    with pytest.raises(ValueError, match="too short"):
        signed(f)


def test_proxy_requires_frozen_owner_delegation_and_dot_requires_real_original(original_thread):
    f = original_thread
    deputy = {"kind": "agent", "id": f.deputy}
    # A business execution grant by the right owner does not delegate reporting.
    business = f.event("authorization", f.owner, "2026-12-02T15:09:00Z", delegate=deputy)
    report = f.event("result_report", f.deputy, "2026-12-02T15:11:00Z", delegation_comment_id=business["id"])
    assert signed(f)["native_reporter"] is None
    del f.thread.comments[report["id"]]
    # The reviewer owns verification and cannot delegate on the owner's behalf.
    claimed = f.event("result_report_delegation", f.reviewer, "2026-12-02T15:09:00Z", delegate=deputy)
    report = f.event("result_report", f.deputy, "2026-12-02T15:11:00Z", delegation_comment_id=claimed["id"])
    assert signed(f)["native_reporter"] is None
    del f.thread.comments[report["id"]]
    approved = f.event("result_report_delegation", f.owner, "2026-12-02T15:09:03Z", delegate=deputy)
    request_id, key = str(uuid4()), str(uuid4())
    header = f"[@审计接手人](mention://agent/{f.deputy})\n`audit-handoff:{request_id}:{key}`\n\n"
    dot_receipt = f.event("result_followup", f.reviewer, "2026-12-02T15:09:11Z", header=header,
                          request_id=request_id, target_id=f.deputy, author_type="member")
    report = f.event("result_report", f.deputy, "2026-12-02T15:11:00Z", delegation_comment_id=approved["id"],
                     dot_followup_comment_id=dot_receipt["id"])
    assert signed(f)["dot_followup"] is None
    dot_receipt["author_id"] = f.dot
    proved = signed(f)
    assert proved["native_reporter"] == deputy and proved["represented"] == {"kind": "agent", "id": f.owner}
    assert proved["dot_followup"] == {"actor": {"kind": "member", "id": f.dot},
                                     "reference": f.thread.reference(dot_receipt["id"])}
    assert proved["report_reference"] == f.thread.reference(report["id"])
    assert proved["delegation_reference"] == f.thread.reference(approved["id"])
    report["source_task_id"] = f.runs[0]["id"]  # A report requires the native author's same-Issue Run.
    assert signed(f)["native_reporter"] is None


@pytest.mark.parametrize("scene", ["cover.internal_review", "audio.targeted-rework"])
def test_scene_map_and_list_sign_same_receipt(original_thread, scene):
    f = original_thread
    f.thread.site.scene = scene
    row, = f.thread.policy["service_windows"]
    row["scene_id"] = scene
    expected = signed(f)
    other = "audio.targeted-rework" if scene == "cover.internal_review" else "cover.internal_review"
    f.thread.policy["service_windows"] = {
        other: dict(row, scene_id=other, caller_scope="other"), scene: row,
    }
    assert expected and signed(f) == expected


def test_bad_windows_cannot_sign(original_thread):
    f = original_thread
    row, = f.thread.policy["service_windows"]
    for bad in (None, "scene", {}, [row, row], [42], {row["scene_id"]: "bad"},
                {"unrelated": row}, [dict(row, caller_scope=" ")], [dict(row, project_id="other")],
                [dict(row, sample_kind="exercise")], [dict(row, scene_id="other")]):
        f.thread.policy["service_windows"] = bad
        with pytest.raises(ValueError):
            signed(f)
