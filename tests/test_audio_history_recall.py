"""Exercise the normal Fanren register path against the published service contract."""
import json
import subprocess
import sys
from io import StringIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import test_audio_authorization as native
from audio_rework import BUDGET, HISTORY_BANK
from cover_decision import main
from cover_outcome import project_client
from decision_service.app import create_app
from decision_service.settings import Settings


@pytest.fixture
def authorized_audio(request):
    fixture = native.AudioAuthorizationTest()
    request.addfinalizer(fixture.doCleanups)
    fixture.setUp()
    fixture.relay()
    fixture.pilot.rules.config.bindings[0].repository_id = "CF-FE/fanren-work"
    fixture.snap["choices"].append({
        "candidate_id": "hold-for-listening",
        "description": "Wait for the qualified listener",
        "parameters": {},
    })
    plan = fixture.prepare()
    return fixture, plan


@pytest.mark.parametrize("mode", [
    "default", "skip", "empty", "old", "wrong_bank", "single", "other_binding",
    "ordinary", "offline_then_flush", "missing_scoped_approval",
])
def test_register_default_recall_and_frozen_replay(authorized_audio, monkeypatch, tmp_path, capfd, mode):
    fixture, plan = authorized_audio
    snapshot = plan["snapshot"]
    if mode == "skip":
        snapshot["recall"] = "skip"
    if mode == "empty":
        snapshot.update(recall="auto", bank_ids=[])
    if mode == "wrong_bank":
        snapshot["bank_ids"] = ["multica-4-dot"]
    if mode == "single":
        del snapshot["choices"][1:]
    if mode == "old":
        snapshot["recall"] = "skip"
    ordinary = mode in ("ordinary", "offline_then_flush", "missing_scoped_approval")
    if ordinary:
        del fixture.rows[native.PREP]
        if mode != "missing_scoped_approval":
            for name in BUDGET:
                del snapshot["facts"][name]
    binding = fixture.pilot.rules.config.model_dump()
    if mode == "offline_then_flush":
        # The offline branch starts the original project_rules subprocess.
        # Give it real published rule blobs without accessing a real remote.
        checkout = tmp_path / "published-rules"
        checkout.mkdir()
        rules_dir = checkout / "decisions"
        rules_dir.mkdir()
        rule = Path(__file__).resolve().parents[1] / "decisions" / f"{native.AUDIO_SCENE}.json"
        (rules_dir / rule.name).write_bytes(rule.read_bytes())
        commands = [
            ["init", "-q", "-b", "published"],
            ["add", "decisions"],
            ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture rules"],
        ]
        for command in commands:
            subprocess.run(["git", "-C", str(checkout), *command], check=True, capture_output=True)
        binding["bindings"][0]["repository"] = str(checkout)
    if mode == "other_binding":
        binding["bindings"][0]["repository_id"] = "CF-FE/other-project"

    settings = Settings(
        db_path=tmp_path / "service.sqlite3",
        service_bank_ids=[HISTORY_BANK, "multica-4-dot"],
        callers={"fixture": {"caller_scope": "owner", "project_ids": [native.P],
                             "v2_grants": {native.P: ["register"]},
                             "bank_ids": [HISTORY_BANK, "multica-4-dot"]}},
        decision_outcome_pilot={"project_id": native.P, "scene_id": native.AUDIO_SCENE, "caller_scope": "owner",
                                "active_after": native.AT}, timeout_seconds=45,
    )
    recalls = []
    model_calls = []
    evidence = {"bank_id": HISTORY_BANK, "document_id": "fixture-audio-failure", "text": "Prior localized repair"}

    def retrieve(query, banks, _settings):
        recalls.append((query["question"], banks))
        return {"evidence": [evidence], "banks": [{"bank_id": HISTORY_BANK, "status": "ok"}]}

    def decide(body, snippets, provider):
        model_calls.append((body["request_id"], snippets, provider["timeout_seconds"]))
        return {"status": "ok", "answer": {"type": "choice", "choice": "retake-segment", "probabilities": []},
                "model": {"status": "confirmed"}}

    with TestClient(create_app(settings, retrieve=retrieve, decide=decide)) as service:
        requests = []
        true_client = httpx.Client

        def upstream(request):
            path = request.url.path.removeprefix("/decision-service")
            response = service.request(request.method, path + (
                "?" + request.url.query.decode() if request.url.query else ""),
                headers={"authorization": request.headers["authorization"], "content-type": "application/json"}, content=request.content)
            if path == "/v1/decisions/evaluate":
                requests.append((json.loads(request.content), request.extensions["timeout"]))
                assert response.status_code == 200, response.text
                if mode == "default":
                    raise httpx.ReadTimeout("fixture drops response after committed decision", request=request)
            else:
                assert request.extensions["timeout"]["read"] == 15
                if request.method == "POST":
                    assert response.status_code == 200, (path, response.text)
            return httpx.Response(response.status_code, headers=response.headers, content=response.content)

        monkeypatch.setattr("cover_outcome.httpx.Client",
                            lambda **kwargs: true_client(**kwargs, transport=httpx.MockTransport(upstream)))
        monkeypatch.setenv("DECISION_PROJECT_SERVICE_URL", "https://fixture.invalid/decision-service")
        monkeypatch.setenv("DECISION_PROJECT_TOKEN", "fixture")
        config = tmp_path / "binding.json"
        config.write_text(json.dumps(binding))
        policy = tmp_path / "pilot.json"
        policy.write_text(json.dumps(fixture.policy))
        checkpoint = tmp_path / "host.sqlite3"

        def run_command(value, command, *, offline=False):
            args = ["cover_decision.py", "--config", str(config), "--checkpoint", str(checkpoint),
                    "--pilot-config", str(policy)]
            if offline:
                args.append("--offline")
            with monkeypatch.context() as patch:
                patch.setattr(sys, "stdin", StringIO(json.dumps(value)))
                patch.setattr(sys, "stdout", out := StringIO())
                patch.setattr(sys, "argv", [*args, *command])
                try:
                    result = main()
                except SystemExit as error:
                    result = error.code
                return result, out.getvalue()

        def normal_register(value, *, offline=False):
            command = ["register"] if ordinary else ["register", "--require-outcome"]
            return run_command(value, command, offline=offline)

        if mode == "offline_then_flush":
            rc, output = normal_register(snapshot, offline=True)
            assert rc == 0 and not requests
            offline = json.loads(capfd.readouterr().out)
            assert offline["status"] == "needs_model"
            rc, output = run_command(None, ["flush", "--registration-id", offline["registration_id"]])
            assert rc == 0 and not json.loads(output)["pending"]
        rc, output = normal_register(snapshot)
        if mode in ("wrong_bank", "missing_scoped_approval"):
            assert rc != 0 and not requests and not recalls
            return
        assert rc == 0
        first = json.loads(output)
        if ordinary:
            assert "direct_outcome" not in first
        else:
            assert first["direct_outcome"]["target"]["registration_id"] == first["registration_id"]
        if mode == "single":
            assert not requests and not recalls and not model_calls
            return
        [(request_body, timeout)] = requests
        assert timeout == {"connect": 15, "read": 55, "write": 15, "pool": 15}
        assert first["frozen"]["question"] == request_body["question"]
        if mode in ("default", "ordinary", "offline_then_flush"):
            assert (request_body["recall"], request_body["bank_ids"]) == ("auto", [HISTORY_BANK])
            [(query, banks)] = recalls
            assert banks == [HISTORY_BANK]
            assert all(s in query for s in (
                snapshot["question"], native.AUDIO_SCENE, "P023", "未达到", snapshot["success_criteria"]))
            assert model_calls[0][1] == [evidence]
            assert 0 < model_calls[0][2] <= 45
            if mode == "default":
                assert first["decision_id"] is None
            if mode == "offline_then_flush":
                assert request_body["request_id"] == offline["request_id"]
        else:
            assert not recalls
            assert request_body.get("bank_ids") == ([] if mode == "empty" else None)
            assert request_body["recall"] == ("auto" if mode == "empty" else "skip")
        if mode == "old":
            del snapshot["recall"]
        rc, output = normal_register(snapshot)
        assert rc == 0
        replay = json.loads(output)
        assert replay["registration_id"] == first["registration_id"]
        assert replay["request_id"] == request_body["request_id"]
        assert len(requests) == len(model_calls) == 1
        assert replay["decision_id"] is not None
        path = "/v1/decisions"
        with project_client() as same_caller:
            original = same_caller.get(path, params={"request_id": replay["request_id"]}).raise_for_status().json()
        assert original["decision_id"] == replay["decision_id"]
        assert len(original["attempts"]) == 1
        changed = dict(snapshot, question="Changed decision question")
        assert normal_register(changed)[0] != 0
        if mode == "default":
            assert normal_register(dict(snapshot, recall="skip"))[0] != 0
