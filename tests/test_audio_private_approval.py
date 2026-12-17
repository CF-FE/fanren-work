"""Exercise private approval through the normal Fanren registration command."""
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
import sqlite3
import subprocess
import sys

import httpx
from httpx import Client as HTTPClient
import pytest

import test_audio_authorization as native
from audio_authorization import decode, digest, render_approval_scope
from audio_speed_slots import SpeedSlots
from cover_outcome import Pilot
from cover_decision import main


REQUEST = "test-fanren-private-001"
ISSUE_REF = f"https://multica.fixture.invalid/work/issues/{native.I}#comment-{native.ROOT_ID}"
REPLY = "fixture-chat:message-1"
ATTESTOR = "fixture-g8"
GRANT = {**native.GRANT, "segments": [native.GRANT["line_text"]]}
APPROVAL = dict(project_id=native.P, request_id=REQUEST, issue_ref=ISSUE_REF, status="approved",
                decision="approved", approver_id=native.OWNER, reply_ref=REPLY, attested_by=ATTESTOR,
                attested_at=native.AT, scope=render_approval_scope(GRANT))


@pytest.fixture
def prepared(request, monkeypatch, tmp_path, capfd):
    fixture = native.AudioAuthorizationTest()
    request.addfinalizer(fixture.doCleanups)
    fixture.setUp()
    fixture.snap["facts"]["segments"] = GRANT["segments"]
    fixture.rows[native.ORIGINAL] = native.row(native.ORIGINAL, native.OWNER, GRANT, kind="member")
    fixture.policy.update(audio_private_approval={
        "issue_base_url": "https://multica.fixture.invalid/work/issues",
        "attestors": [ATTESTOR],
    })
    fixture.rows[native.COPY] = native.row(native.COPY, native.LEAD, dict(
        GRANT, approval_request_id=REQUEST, approval_issue_ref=ISSUE_REF,
    ), when=native.LATER)
    receipt = APPROVAL.copy()
    calls = []
    state = {"wrapper": False, "status": 200, "upstream": None}

    def upstream(req):
        assert req.headers["Authorization"] == "Bearer fixture-consumer"
        if "/approvals/" not in req.url.path:
            return fixture.service(req)
        calls.append((req.method, req.url.path))
        assert not req.content
        if state["upstream"]:
            return state["upstream"](req)
        return httpx.Response(state["status"], json={"approval": receipt} if state["wrapper"] else receipt)

    monkeypatch.setattr("cover_outcome.httpx.Client",
                        lambda **kwargs: HTTPClient(**kwargs, transport=httpx.MockTransport(upstream)))
    monkeypatch.setenv("DECISION_PROJECT_SERVICE_URL", "https://fixture.invalid")
    monkeypatch.setenv("DECISION_PROJECT_TOKEN", "fixture-consumer")
    config, policy = tmp_path / "binding.json", tmp_path / "pilot.json"
    config.write_text(json.dumps(fixture.pilot.rules.config.model_dump()))
    checkpoint = fixture.pilot.rules.checkpoint

    def run(*, check=False):
        raw = fixture.prepare()
        policy.write_text(json.dumps(fixture.policy))
        with monkeypatch.context() as m:
            command = ["audio-approval-check"] if check else ["register", "--require-outcome"]
            m.setattr(sys, "stdin", StringIO(json.dumps(raw if check else fixture.snap)))
            m.setattr(sys, "argv", ["cover_decision.py", "--config", str(config), "--checkpoint", str(checkpoint),
                                   "--pilot-config", str(policy), *command])
            try:
                code = main()
            except SystemExit as error:
                code = error.code
        output = capfd.readouterr()
        return code, json.loads(output.out) if output.out else output.err

    return fixture, receipt, state, calls, run


@pytest.mark.parametrize("wrapped", [False, True])
def test_register_and_recover_same_original(prepared, wrapped):
    fixture, _, state, calls, run = prepared
    state["wrapper"] = wrapped
    code, first = run()
    assert code == 0, first
    proof = first["audio_authorization"]
    assert proof["role"] == "private_approval"
    assert proof["origin"]["request_id"] == REQUEST
    assert proof["origin"]["reply_ref"] == REPLY
    assert proof["scope"]["max_generation_per_segment"] == 1
    writes = list(fixture.requests)
    assert run() == (0, first)
    assert fixture.requests == writes
    assert calls == [("GET", f"/v2/projects/{native.P}/approvals/{REQUEST}")] * 3
    with fixture.pilot.rules.transaction() as conn:
        assert conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0] == 1
    fixture.rows[native.OTHER] = native.row(native.OTHER, native.OWNER, dict(
        kind="authorization", state="revoked", approval_ref=REPLY,
    ), kind="member", when=native.AFTER)
    code, error = run()
    assert code == 2 and "revoked" in error
    assert fixture.requests == writes


@pytest.mark.parametrize(("key", "value"), [
    ("project_id", native.OTHER),
    ("request_id", "other-request"),
    ("issue_ref", ISSUE_REF.replace(native.ROOT_ID, native.OTHER)),
    ("issue_ref", ISSUE_REF.replace(native.I, native.OTHER)),
    ("scope", render_approval_scope({**GRANT, "artifact_version": "v1"})),
    ("scope", render_approval_scope({**GRANT, "transcript_sha256": "f" * 64})),
    ("scope", APPROVAL["scope"] + " "),
    ("status", "pending"),
    ("status", "declined"),
    ("decision", "declined"),
    ("approver_id", native.G8),
    ("attested_by", "unbound-g8"),
    ("reply_ref", ""),
    ("attested_at", native.AFTER),
    ("attested_at", "2026-12-01T12:00:00Z"),
    ("attested_at", "2026-12-02T12:00:00"),
])
def test_failed_approval_keeps_registration_and_budget_untouched(prepared, key, value):
    fixture, receipt, _, calls, run = prepared
    receipt[key] = value
    code, error = run()
    assert code == 2 and "approval" in error
    assert len(calls) == 1
    assert not fixture.requests
    with fixture.pilot.rules.transaction() as conn:
        assert conn.execute("SELECT count(*) FROM fanren_outcome_units").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0] == 0


def test_missing_attestation_timestamp_fails_before_registration(prepared):
    fixture, receipt, _, _, run = prepared
    del receipt["attested_at"]
    code, error = run()
    assert code == 2 and "missing attested_at" in error
    assert not fixture.requests


def test_protected_unit_uses_only_its_original_native_path(prepared):
    fixture, _, _, calls, run = prepared
    fixture.policy["audio_private_approval"]["protected_units"] = {native.I: [GRANT["unit_id"]]}
    code, error = run()
    assert code == 2 and "existing approval and execution ledger" in error
    assert not calls and not fixture.requests
    fixture.snap["facts"]["action_authorization_ref"] = native.ref(native.ORIGINAL)
    assert run()[0] == 0


def test_private_ticket_requires_opt_in_exact_adoption_and_live_approval(prepared, monkeypatch):
    fixture, receipt, _, _, run = prepared
    instruction = "保持原词，改为连贯正常对白。"
    grant = dict(GRANT, retake_instruction=instruction)
    fixture.snap["facts"]["retake_instruction"] = instruction
    receipt["scope"] = render_approval_scope(grant)
    fixture.rows[native.COPY] = native.row(native.COPY, native.LEAD, dict(
        grant, approval_request_id=REQUEST, approval_issue_ref=ISSUE_REF,
    ), when=native.LATER)
    code, output = run()
    assert code == 0, output
    target = output["direct_outcome"]["target"]
    identifier, revision = target["registration_id"], target["registration_revision"]
    pilot = fixture.pilot
    adoption = dict(kind="adoption", unit_id=grant["unit_id"], artifact_version="v2",
                    candidate_id="retake-segment", registration_id=identifier, registration_revision=revision)
    fixture.rows[native.OTHER] = native.row(native.OTHER, native.LEAD, adoption, when=native.AFTER)
    record = dict(kind="application", revision=1, task_id=native.I, unit_id=grant["unit_id"], artifact_version="v2",
                  observed_at=native.AFTER, effective_candidate_id="retake-segment", selection="recommended",
                  reason="Owner confirmed the approved retake", evidence_refs=[native.ref(native.OTHER)])
    pilot.rules.record(identifier, record)
    pilot.rules.flush(pilot.client)
    readonly = Pilot(pilot.rules.config.model_dump(), pilot.rules.checkpoint, fixture.policy, pilot.client, read_only=True)
    read_thread = readonly.thread

    def thread(site):
        bound = read_thread(site)
        bound.load_approval = lambda _: receipt
        return bound

    monkeypatch.setattr(readonly, "thread", thread)
    monkeypatch.setattr(readonly, "current", lambda *_: dict(status="pending", target=target))
    assert readonly.speed_ticket(identifier) is None
    fixture.policy["audio_private_approval"]["execution_issues"] = [native.I]
    ticket = readonly.speed_ticket(identifier)
    assert ticket["ticket_kind"] == "private_retake"
    assert ticket["approval_request_id"] == REQUEST
    assert ticket["scope"]["retake_instruction"] == ticket["adjustments"]["0"] == instruction
    assert ticket["slot_ids"] == [f"T023_000_{len(GRANT['line_text']):03d}"]
    assert readonly.speed_ticket(identifier) == ticket
    import audio_exact_policy
    exact = dict(project_id=ticket["project_id"], workspace_id=ticket["workspace_id"],
                 issue_id=native.I, approval_request_id=REQUEST, slot_id=ticket["slot_ids"][0],
                 artifact_version=ticket["artifact_version"], limit=1)
    fixture.policy["audio_private_approval"].update(execution_issues=[], exact_policy_file="isolated")
    monkeypatch.setattr(audio_exact_policy, "load_spec", lambda path: exact)
    monkeypatch.setattr(audio_exact_policy, "state", lambda spec: ("published", 2))
    assert readonly.speed_ticket(identifier) == ticket
    monkeypatch.setitem(exact, "approval_request_id", "different-approval")
    assert readonly.speed_ticket(identifier) is None
    monkeypatch.setitem(exact, "approval_request_id", REQUEST)
    revoke = native.uid(91)
    fixture.rows[revoke] = native.row(revoke, native.OWNER,
        dict(kind="authorization", state="revoked", approval_ref=REPLY), kind="member", when=native.AFTER)
    with pytest.raises(ValueError, match="revoked"):
        readonly.speed_ticket(identifier)


def test_producer_uses_same_readable_scope_before_the_relay_exists(prepared):
    fixture, _, _, _, _ = prepared
    del fixture.snap["facts"]["action_authorization_ref"]
    result = subprocess.run([sys.executable, str(native.ROOT / "scripts" / "audio_authorization.py")],
                            input=json.dumps(fixture.snap), capture_output=True, text=True, check=True)
    assert result.stdout == APPROVAL["scope"] + "\n"
    assert result.stdout.startswith('请批准第 "11-06" 集 P023 的定点补录')
    assert "每片最多生成 1 次" in result.stdout


def test_packet_and_private_readback_use_same_frozen_grant(prepared):
    fixture, _, _, _, run = prepared
    result = subprocess.run([sys.executable, str(native.ROOT / "scripts" / "audio_authorization.py"), "--packet"],
                            input=json.dumps(fixture.snap), capture_output=True, text=True, check=True)
    packet = json.loads(result.stdout)
    assert packet["scope"] == APPROVAL["scope"]
    assert packet["scope_sha256"] == digest(APPROVAL["scope"])
    assert packet["parent_comment_id"] == native.ROOT_ID
    marker, grant = packet["native_approval_draft"].split("\n", 1)
    assert (marker, decode(grant)) == ("FANREN-ADR005", GRANT)
    code, verified = run(check=True)
    assert code == 0 and verified["status"] == "verified"
    assert verified["scope_sha256"] == packet["scope_sha256"]
    assert not fixture.requests


@pytest.mark.parametrize("upstream_status, grant_status, reason", [
    (404, "approved", "source_not_found"),
    (503, "approved", "source_unavailable"),
    (200, "pending", "awaiting_reply"),
    (200, "declined", "declined"),
])
def test_preflight_reports_actual_source_state_without_reserving(prepared, upstream_status, grant_status, reason):
    fixture, receipt, state, _, run = prepared
    state["status"] = upstream_status
    receipt["status"] = grant_status
    code, result = run(check=True)
    assert (code, result["status"], result["reason_code"]) == (2, "blocked", reason)
    assert not fixture.requests
    with fixture.pilot.rules.transaction() as conn:
        assert conn.execute("SELECT count(*) FROM fanren_outcome_units").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0] == 0


def test_preflight_never_uses_confirmation_newer_than_prepare(prepared):
    fixture, receipt, _, _, run = prepared
    fixture.rows[native.COPY].update(created_at="2026-12-03T12:00:00Z", updated_at="2026-12-03T12:00:00Z")
    code, result = run(check=True)
    assert (code, result["reason_code"]) == (2, "source_after_prepare")
    fixture.rows[native.COPY].update(created_at=native.LATER, updated_at=native.LATER)
    receipt["attested_at"] = native.AFTER
    code, result = run(check=True)
    assert (code, result["reason_code"]) == (2, "source_time_mismatch")
    receipt["attested_at"] = native.AT
    receipt["scope"] += "另一个范围"
    code, result = run(check=True)
    assert (code, result["reason_code"]) == (2, "scope_mismatch")
    assert not fixture.requests


def test_disable_private_approval_without_changing_native_registration(prepared):
    fixture, _, _, calls, run = prepared
    del fixture.policy["audio_private_approval"]
    code, error = run()
    assert code == 2 and "private audio approval is disabled" in error
    assert not calls and not fixture.requests
    fixture.snap["facts"]["action_authorization_ref"] = native.ref(native.ORIGINAL)
    code, output = run()
    assert code == 0, output
    assert output["audio_authorization"]["origin"]["ref"] == native.ref(native.ORIGINAL)
    assert not calls


@pytest.mark.parametrize("private_first", [False, True])
def test_native_and_private_share_the_existing_unit_and_version_budget(prepared, private_first):
    fixture, _, _, _, run = prepared
    old = native.snapshot()
    old.update(question_key="earlier version", target_version="v1")
    fixture.snap["prior_registration_id"] = fixture.pilot.rules.register(old)["registration_id"]
    native_ref, private_ref = map(native.ref, (native.ORIGINAL, native.COPY))
    first, second = (private_ref, native_ref) if private_first else (native_ref, private_ref)
    fixture.snap["facts"]["action_authorization_ref"] = first
    code, output = run()
    assert code == 0, output
    writes = list(fixture.requests)
    fixture.snap["question_key"] = "same v2 through a different channel"
    fixture.snap["facts"]["action_authorization_ref"] = second
    code, error = run()
    assert code == 2 and "original audio slot already belongs" in error
    assert fixture.requests == writes
    with fixture.pilot.rules.transaction() as conn:
        assert conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0] == 1


def test_adoption_and_existing_slot_recover_after_lost_reply(prepared, tmp_path, monkeypatch):
    fixture, _, _, _, run = prepared
    code, output = run()
    assert code == 0, output
    target = output["direct_outcome"]["target"]
    identifier, revision = target["registration_id"], target["registration_revision"]
    adoption = dict(kind="adoption", unit_id=GRANT["unit_id"], artifact_version="v2",
                    candidate_id="retake-segment", registration_id=identifier, registration_revision=revision)
    fixture.rows[native.OTHER] = native.row(native.OTHER, native.LEAD, adoption, when=native.AFTER)
    record = dict(kind="application", effective_candidate_id="retake-segment", observed_at=native.AFTER,
                  evidence_refs=[native.ref(native.OTHER)])
    # The supervised execution fixture supplies the pre-existing ledger identity.
    # Neither A's request ID nor the native relay ID determines the original slot.
    original_grant_id, slot_id = native.uid(410), "existing-slot"
    execution = dict(workspace_id=native.W, project_id=native.P, issue_id=native.I, registration_id=identifier,
                     target_revision=revision, slot_id=slot_id, run_id=native.uid(411))
    now = datetime.now(timezone.utc)
    slot_checkpoint = tmp_path / "win-slot.sqlite"
    checked = []
    with monkeypatch.context() as m:
        def read_approval(request_id):
            assert request_id == REQUEST
            checked.append(request_id)
            return APPROVAL

        original_thread = fixture.pilot.thread
        def thread(site):
            native_thread = original_thread(site)
            native_thread.load_approval = read_approval
            return native_thread

        m.setattr(fixture.pilot, "thread", thread)

        def authorized_ticket(registration_id):
            assert registration_id == identifier
            fixture.pilot.check_audio_application(registration_id, record)
            return dict(**execution, registration_revision=revision, grant_id=original_grant_id,
                        slot_ids=[slot_id], indexes=[0], scope=output["audio_authorization"]["scope"],
                        adjustments={"0": "保持原词，连贯补录。"}, window=dict(
                            run_id=execution["run_id"], status="open", window_id="isolated-window",
                            not_before=(now - timedelta(seconds=10)).isoformat(),
                            expires_at=(now + timedelta(minutes=1)).isoformat()))

        revoke_id = native.uid(412)
        revocation = native.row(revoke_id, native.OWNER,
                                dict(kind="authorization", state="revoked", approval_ref=REPLY),
                                kind="member", when=native.AFTER)
        fixture.rows[revoke_id] = revocation
        with pytest.raises(ValueError, match="revoked"):
            SpeedSlots(slot_checkpoint, authorized_ticket).claim(identifier, slot_id, execution=execution)
        assert not slot_checkpoint.exists()
        del fixture.rows[revoke_id]
        ledger = SpeedSlots(slot_checkpoint, authorized_ticket)
        monkeypatch.setattr("audio_speed_slots.protected", lambda a, t, r, effect: effect())
        claim = ledger.claim(identifier, slot_id, execution=execution)
        assert claim["status"] == "claimed" and claim["grant_id"] == original_grant_id
        ledger.record_job(claim, "isolated-original-job")
        fixture.rows[revoke_id] = revocation
        retry = {**execution, "run_id": native.uid(413)}
        recovered = SpeedSlots(slot_checkpoint, authorized_ticket).claim(identifier, slot_id, execution=retry)
        assert recovered["status"] == "existing" and recovered["action_key"] == claim["action_key"]
        assert recovered["job_id"] == "isolated-original-job" and checked == [REQUEST, REQUEST]
        with sqlite3.connect(slot_checkpoint) as db:
            assert db.execute("SELECT count(*) FROM audio_speed_slot_claims").fetchone()[0] == 1
        assert claim["action_key"].endswith("/existing-slot/generate_custom_voice/1")
        print(json.dumps({"registration": identifier, "slot_claim": claim, "recovered": recovered}, ensure_ascii=False))


@pytest.mark.skipif(not os.environ.get("FANREN_ISOLATED_APPROVAL_URL"), reason="requires A's loopback candidate")
def test_live_candidate_readback(prepared):
    fixture, _, state, calls, run = prepared
    url = httpx.URL(os.environ["FANREN_ISOLATED_APPROVAL_URL"])
    assert url.scheme in ("http", "https") and url.host == "127.0.0.1"
    assert url.path == "/" and not (url.userinfo or url.query or url.fragment)
    token = os.environ["FANREN_ISOLATED_APPROVAL_TOKEN"]
    path = f"/v2/projects/{native.P}/approvals/{REQUEST}"
    with HTTPClient(base_url=url, headers={"Authorization": f"Bearer {token}"}, follow_redirects=False,
                      trust_env=False, timeout=10) as live:
        receipt = live.get(path).raise_for_status().json()
        attested = datetime.fromisoformat(receipt["attested_at"])
        relay, prepare = (attested + timedelta(seconds=n) for n in (1, 2))
        fixture.rows[native.COPY].update(created_at=relay.isoformat(), updated_at=relay.isoformat())
        fixture.snap.update(observed_at=prepare.isoformat(), evidence_ready_at=relay.isoformat())
        make_prepare = fixture.prepare

        def prepare_live():
            raw = make_prepare()
            fixture.rows[native.PREP].update(created_at=prepare.isoformat(), updated_at=prepare.isoformat())
            return raw

        fixture.prepare = prepare_live
        state["upstream"] = lambda req: live.get(req.url.path)
        code, output = run()
        assert code == 0, output
        assert output["audio_authorization"]["origin"]["sha256"]
        assert all(call == ("GET", path) for call in calls)
        print(json.dumps({"approval_readback": receipt, "fanren_registration": output}, ensure_ascii=False))
