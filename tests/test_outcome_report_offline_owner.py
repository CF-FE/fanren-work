from uuid import uuid4

from test_outcome_report_provenance import original_thread, signed


def test_recovered_owner_keeps_verifier_and_prior_native_delegation(original_thread, monkeypatch):
    fixture = original_thread
    old_run = fixture.runs[0]
    delegation = fixture.event(
        "result_report_delegation", fixture.owner, "2026-12-02T15:09:00Z",
        delegate={"kind": "agent", "id": fixture.deputy},
    )
    proxy_report = fixture.event(
        "result_report", fixture.deputy, "2026-12-02T15:11:00Z",
        delegation_comment_id=delegation["id"],
    )

    old_run["status"] = "completed"
    assert signed(fixture) is None

    resumed_run = {**old_run, "id": str(uuid4()), "status": "running"}
    fixture.runs.append(resumed_run)
    monkeypatch.setenv("MULTICA_TASK_ID", resumed_run["id"])
    proof = signed(fixture)
    assert proof["verifier"] == {"kind": "agent", "id": fixture.reviewer}
    assert proof["native_reporter"] == {"kind": "agent", "id": fixture.deputy}
    assert proof["represented"] == {"kind": "agent", "id": fixture.owner}
    assert proof["report_reference"] == fixture.thread.reference(proxy_report["id"])
    assert proof["delegation_reference"] == fixture.thread.reference(delegation["id"])

    # Without a verifiable original grant, the proxy still has evidence but
    # the recovered owner cannot attest that the proxy represented them.
    del fixture.thread.comments[delegation["id"]]
    unattributed = signed(fixture)
    assert unattributed["verifier"] == proof["verifier"]
    assert unattributed["native_reporter"] is None
    assert unattributed["delegation_reference"] is None
