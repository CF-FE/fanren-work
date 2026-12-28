"""Synthetic fixtures shared with multica-platform's two episode.accept checks."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4


class EpisodeDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo = self.root / "fanren-work"
        self.repo.mkdir()
        (self.repo / "README.md").write_text("Synthetic existing dispatch", encoding="utf8")
        folder = Path(__file__).resolve().parents[1] / "workflows/episode-delivery"
        self.workflow = self.repo / "workflows/episode-delivery"
        self.workflow.mkdir(parents=True)
        for name in ("workflow.py", "definition.py", "acceptance-pairs.json"):
            shutil.copyfile(folder / name, self.workflow / name)
        self.module = runpy.run_path(str(self.workflow / "workflow.py"))
        self.state = self.root / "episode.sqlite"
        self.executor = dict(name="worker", pane="worker-pane", thread="worker-thread", session="worker-session")
        self.owner = dict(name="owner", pane="owner-pane", thread="owner-thread", session="owner-session", generation=1)
        dispatch = dict(type="agent_prompted", agent=dict(name="worker", pane_id="worker-pane"))
        self.request = dict(
            schema_version=1, project="fanren-work", task_id="existing-task", contact_ref="original-contact",
            unit_id="existing-unit", native_turn_id="worker-turn", deliverable_kind="episode_delivery",
            executor=self.executor, acceptor=self.owner, due_at="2030-01-01T00:00:00Z",
            scope={"mode": "inspect_existing"}, deliverables=["report"], prior_refs=["original-plan"],
            inputs=[self.artifact("input.json", {})], owner_plan=self.artifact("plan.json", {}),
            existing_dispatch=self.artifact("dispatch.json", dict(exit_code=0, stdout=json.dumps(dict(result=dispatch)))),
            result_manifest_path=str(self.root / "result.json"),
            multica={k: str(uuid4()) for k in ("workspace_id", "project_id", "issue_id")})

    @staticmethod
    def json_bytes(data):
        return (json.dumps(data, sort_keys=True) + "\n").encode()

    def write_json(self, name, data):
        path = self.root / name
        path.write_bytes(self.json_bytes(data))
        return path

    def artifact(self, name, data):
        path = self.write_json(name, data)
        raw = path.read_bytes()
        return dict(path=str(path), bytes=len(raw), sha256=sha256(raw).hexdigest())

    def native(self, actor, turn, text):
        items = [dict(type="userMessage", content=[dict(type="text", text=self.request["contact_ref"])]),
                 dict(type="agentMessage", phase="final", text=text)]
        return self.artifact(turn + ".json", dict(thread=dict(id=actor["thread"]), turns=[dict(id=turn, items=items)]))

    def execute(self, command, **kwargs):
        return self.module["execute"](SimpleNamespace(command=command, project_root=None, state=str(self.state), **kwargs))

    def initialize(self):
        return self.execute("start", task=self.request["task_id"], input=self.write_json("request.json", self.request))

    def manifest(self, action):
        return dict(schema_version=1, task_id=self.request["task_id"], unit_id=self.request["unit_id"],
                    action_id=action, executor=self.executor, deliverable_kind=self.request["deliverable_kind"],
                    status="DELIVERED", summary="Checked existing fixture.", native_turn_id="worker-turn",
                    native_receipt=self.native(self.executor, "worker-turn", "delivered"),
                    artifacts=[self.artifact("qa-result.txt", "fixture")])

    def collect(self, manifest):
        raw = self.json_bytes(manifest)
        Path(self.request["result_manifest_path"]).write_bytes(raw)
        return self.execute("receive", action=manifest["action_id"], status="COLLECTED",
                            evidence="sha256:" + sha256(raw).hexdigest())

    def decision(self):
        claim = dict(task_id=self.request["task_id"], unit_id=self.request["unit_id"], choice="accept",
                     result_sha256=sha256(Path(self.request["result_manifest_path"]).read_bytes()).hexdigest())
        return dict(schema_version=1, owner=self.owner, native_turn_id="owner-turn", **claim,
                    native_receipt=self.native(self.owner, "owner-turn", json.dumps(claim)))

    def evidence(self):
        raw = self.json_bytes(self.decision())
        digest = sha256(raw).hexdigest()
        self.state.with_name(self.state.name + ".owner-" + digest + ".json").write_bytes(raw)
        return dict(step="owner_acceptance", choice="accept", evidence="sha256:" + digest)

    def run_guard(self):
        guarded = Mock(side_effect=lambda action, subject, effect: effect())
        fake = dict(operation=lambda *_: "fixture-execution", run_protected=guarded)
        self.enterContext(patch.dict(self.module["accept_episode"].__globals__, writer=lambda: fake))
        return guarded

    def set_source(self, version):
        with closing(sqlite3.connect(self.state)) as db, db:
            run = json.loads(db.execute("SELECT data FROM checkpoint WHERE id=1").fetchone()[0])
            run["source_sha256"] = version
            self.module["save_run"](db, run)

    def test_current_accepts_bound_receipt_only_once(self):
        started = self.initialize()
        self.assertEqual(started["source_sha256"], started["outputs"]["prepare"]["source_sha256"])
        self.assertFalse(started["outputs"]["prepare"]["dispatch_required"])
        self.collect(self.manifest(started["action"]["id"]))
        decision = self.evidence()
        guarded = self.run_guard()
        (self.root / "qa-result.txt").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "artifact"):
            self.execute("decide", **decision)
        guarded.assert_not_called()
        self.artifact("qa-result.txt", "fixture")
        for _ in range(2):
            done = self.execute("decide", **decision)
            self.assertEqual((done["step"], done["acceptance_execution"]), ("accepted", "fixture-execution"))
        guarded.assert_called_once()

    def test_retired_dispatch_rejected_before_creating_state(self):
        self.request["mode"] = "PREPARE_NEW"
        with self.assertRaisesRegex(ValueError, "retired"):
            self.initialize()
        self.assertFalse(self.state.exists())

    def test_no_old_production_unit_or_missing_authority(self):
        for changes in ({"deliverable_kind": "audio-qa-report"}, {"multica": {}}):
            with patch.dict(self.request, changes), self.assertRaises(ValueError):
                self.initialize()

    def test_unknown_or_older_sources_cannot_resume(self):
        self.initialize()
        self.set_source("0" * 64)
        with self.assertRaisesRegex(ValueError, "version conflict"):
            self.execute("status")
        for version in ("6e7efb7af47592ce35166d6de67a3fb37a680ea50fcda765d1182552a2c7568a",
                        "08f49ceee0ee4427769fd78c039fd6fcc3ce23db491316e48e561f6d756133c9",
                        *self.module["PREVIOUS_PAIR"]):
            self.set_source(version)
            before = self.state.read_bytes()
            self.assertEqual(self.execute("status")["source_sha256"], version)
            with self.assertRaisesRegex(ValueError, "read-only|version conflict|unverified acceptance"):
                self.execute("resume")
            self.assertEqual(before, self.state.read_bytes())

    def test_old_approval_cannot_cross_a_second_source_change(self):
        self.collect(self.manifest(self.initialize()["action"]["id"]))
        self.set_source(self.previous_pair())
        before = self.state.read_bytes()
        with (self.workflow / "definition.py").open("ab") as f:
            f.write(b"\n# future version\n")
        guarded = self.run_guard()
        with self.assertRaisesRegex(ValueError, "unverified acceptance"):
            self.execute("decide", **self.evidence())
        self.assertEqual(self.execute("status")["source_sha256"], self.previous_pair())
        self.assertEqual(before, self.state.read_bytes())
        guarded.assert_not_called()

    def previous_pair(self):
        if b"\r\n" in (self.workflow / "workflow.py").read_bytes():
            return "b53b15f6889f1ca7f861f01df4418da776c80130111cd81038d9ec5c3e7e58c0"
        return "dc176827d59746943e2ef52ccaab1732b5b1040acfcc6f2dcbc508040117fdc3"

    def test_bound_previous_pair_preserves_source_under_guard(self):
        self.collect(self.manifest(self.initialize()["action"]["id"]))
        self.set_source(self.previous_pair())
        before = self.execute("status")
        decision = self.evidence()
        guarded = self.run_guard()
        with self.assertRaisesRegex(ValueError, "retired"):
            self.execute("decide", **dict(decision, choice="revise"))
        guarded.assert_not_called()
        self.assertEqual(self.execute("status"), before)
        done = self.execute("decide", **decision)
        self.assertEqual(done["source_sha256"], before["source_sha256"])
        self.assertEqual(done["acceptance_execution"], "fixture-execution")
        guarded.assert_called_once()


if __name__ == "__main__":
    unittest.main()
