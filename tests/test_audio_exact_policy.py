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
