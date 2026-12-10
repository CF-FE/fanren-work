import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audio_exact_policy as gate
from audio_speed_bridge import allow_execution
import pytest


@pytest.fixture
def spec():
    return dict(workspace_id="work", project_id="project", issue_id="issue", approval_request_id="approval",
                slot_id="T005_000_023", artifact_version="revision", limit=1, control="note", parent="delegation",
                origin_run="first-run", operator="leader", squad_id="squad")


def test_native_whole_retake_mapping_fails_closed_on_shape_and_exact_values():
    approval = dict(workspace_id='work', project_id='project', issue_id='issue', prior_registration_id='prior',
                    approval_ref='multica:test:issue:comment:approval', artifact_version='revision',
                    slot_id='T005_000_023', limit=1)
    assert gate.permits_native_whole_retake(approval, dict(approval))
    for config, request in ((None, approval), ({'audio_native_whole_retake': approval}, approval),
                            (approval, None), (approval, dict(approval, limit=True)),
                            (dict(approval, limit=1.0), approval), (approval, dict(approval, extra=1)),
                            (approval, dict(approval, slot_id='T005_000_022')),
                            (approval, {k: v for k, v in approval.items() if k != 'approval_ref'})):
        assert not gate.permits_native_whole_retake(config, request)


def test_original_and_negatives(spec, tmp_path):
    manifest = tmp_path / "config.json"
    manifest.write_text(json.dumps(spec))
    config = {"exact_policy_file": str(manifest), "execution_issues": [spec["issue_id"]]}
    product = dict(ticket_kind="private_retake", unit_id="episode:P005", **spec, slot_ids=[spec["slot_id"]],
                   scope={"max_generation_per_segment": 1})
    with patch.object(gate, "state", return_value=("published", 2)):
        allow_execution({"private_approval": config}, spec["issue_id"], product)
        for change in (dict(slot_ids=["other"]), dict(slot_ids=[spec["slot_id"],"other"]),
                       dict(artifact_version="other"), dict(approval_request_id="other"), dict(project_id="other"),
                       dict(scope={"max_generation_per_segment": True}), dict(scope={"max_generation_per_segment": 2})):
            with pytest.raises(ValueError):
                allow_execution({"private_approval": config}, spec["issue_id"], dict(product, **change))
    with patch.object(gate, "state", return_value=("revoked", 3)):
        assert not gate.permits(config, spec)
        with pytest.raises(ValueError):
            allow_execution({"private_approval": config}, spec["issue_id"], product)


def test_native_control_and_appointment(spec):
    row = dict(id="note", revision=2, type="comment", issue_id="issue", parent_id="delegation",
               source_task_id="first-run", author_type="agent", author_id="leader", content=gate.content(spec,"published"))
    team = dict(id="squad", leader_id="leader", workspace_id="work")
    for key,value in ((None,None),("author_id","other"),("source_task_id","copied"),("parent_id","other"),
                      ("content","replayed text"),("deleted_at","yesterday")):
        testrow = dict(row)
        if key:
            testrow[key]=value
        with patch.object(gate,"native",side_effect=[team,[testrow],[dict(id="first-run",issue_id="issue",workspace_id="work",agent_id="leader")]]):
            if key:
                with pytest.raises(ValueError):gate.state(spec)
            else:
                assert gate.state(spec)==("published",2)
    winrow = dict(row, content=row["content"].replace("\n", "\r\n"))
    edit = dict(id="first-run", issue_id="issue", workspace_id="work", agent_id="leader")
    with patch.object(gate, "native", side_effect=[team, [winrow], [edit]]):
        assert gate.state(spec) == ("published", 2)
    with patch.object(gate,"native",return_value=dict(team,leader_id="other")):
        with pytest.raises(ValueError):gate.state(spec)


def test_windows_bound_revision_and_revocation(spec, tmp_path):
    secret = b'x'*32
    keyfile = tmp_path/'key'
    keyfile.write_text(secret.hex())
    log = tmp_path/'audit'
    spec = dict(spec, key_file=str(keyfile), ledger=str(log), key_sha256=gate.hashlib.sha256(secret).hexdigest())
    path = tmp_path/'manifest.json'
    path.write_text(json.dumps(spec))
    config = {"exact_policy_file": str(path)}
    request = dict(spec, win_policy_revision=2)
    log.write_bytes(gate.signed_line(spec, "published", 2, secret))
    assert gate.permits(config, request)
    assert not gate.permits(config, dict(request, win_policy_revision=1))
    log.write_bytes(log.read_bytes()+gate.signed_line(spec, "revoked", 3, secret)+gate.signed_line(spec, "published", 2, secret))
    assert not gate.permits(config, request)
    log.write_bytes(gate.signed_line(spec, "published", 4, b'z'*32))
    with pytest.raises(ValueError):
        gate.permits(config, dict(request, win_policy_revision=4))


def test_episode_binding_requires_pinned_bytes_and_current_revision(spec, tmp_path):
    key = b"e" * 32
    script = tmp_path / "continue_episode.py"
    script.write_bytes(b"# original continuation")
    key_file = tmp_path / "key"
    key_file.write_text(key.hex())
    ledger = tmp_path / "ledger"
    episode_spec = dict(spec, workspace_root=str(tmp_path), continuation=script.name,
                        sha256=gate.hashlib.sha256(script.read_bytes()).hexdigest(),
                        key_file=str(key_file), key_sha256=gate.hashlib.sha256(key).hexdigest(),
                        ledger=str(ledger))
    manifest = tmp_path / "episode.json"
    manifest.write_text(json.dumps(episode_spec))
    binding = {name: episode_spec[name] for name in ("continuation", "sha256")}
    policy = {"episodes": {spec["issue_id"]: binding},
              "private_approval": {"episode_policy_file": str(manifest), "execution_issues": [spec["issue_id"]]}}
    ticket = dict(ticket_kind="private_retake", unit_id="episode:P005", **spec, slot_ids=[spec["slot_id"]],
                  scope={"max_generation_per_segment": 1}, win_episode_revision=2)
    ledger.write_bytes(gate.signed_line(episode_spec, "published", 2, key))
    allow_execution(policy, spec["issue_id"], ticket)
    assert gate.content(episode_spec, "published") == (
        f'/note\n\nAUDIO-OPS-EPISODE/1 published issue {script.name} {binding["sha256"]}'
    )
    for revision in (1, None, True):
        with pytest.raises(ValueError, match="binding is inactive or stale"):
            allow_execution(policy, spec["issue_id"], dict(ticket, win_episode_revision=revision))
    ledger.write_bytes(ledger.read_bytes() + gate.signed_line(episode_spec, "revoked", 3, key)
                       + gate.signed_line(episode_spec, "published", 2, key))
    with pytest.raises(ValueError, match="binding is inactive or stale"):
        allow_execution(policy, spec["issue_id"], ticket)
    ledger.write_bytes(gate.signed_line(spec, "published", 2, key))
    with pytest.raises(ValueError, match="unverified local policy audit"):
        allow_execution(policy, spec["issue_id"], ticket)
    ledger.write_bytes(gate.signed_line(episode_spec, "published", 2, key))
    script.write_bytes(b"# different continuation")
    with pytest.raises(ValueError, match="pinned episode continuation differs"):
        allow_execution(policy, spec["issue_id"], ticket)
