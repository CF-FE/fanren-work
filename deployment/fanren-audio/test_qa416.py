"""No runtime, credentials, native operations, GPU, production ledger or speech."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from install416 import stage

CLIENT, INPUTS = map(lambda x: Path(x).resolve(strict=True), sys.argv[1:])
BRIDGE = sha256((BASE/"qa416.py").read_bytes()).hexdigest()


def uid():
    return str(uuid4())


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tree = Path(cls.tmp.name).resolve()/"disabled"
        stage(cls.tree, CLIENT, BRIDGE)
        from fixture_audio import fixture
        fixture(cls.tree.parent,INPUTS)
        sys.path.insert(0, str(cls.tree))
        global b, q
        import qa416 as b
        import qa_contract as q
        q.RELEASE = (str(cls.tree/"qa416.py"), BRIDGE, None)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()
        self.db = root/"gate.sqlite3"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE gate(issue TEXT)")
            db.execute("INSERT INTO gate VALUES(?)", (q.SCOPE["issue"],))
        self.host = Mock(root=root)
        self.host.admitted.return_value = self.host.current.return_value = self.host.available.return_value = True
        self.data = root/"input"
        self.data.write_bytes(b"synthetic")
        self.pin = sha256(b"synthetic").hexdigest()
        self.run, self.job, self.grant = uid(), uid(), uid()
        self.binding = self.request(0)

    def request(self, n):
        i = min(n, 1)
        turn = dict(turn_id=("QA101","QA102")[i], character_id=("QA-A","QA-B")[i],
                    voice_version=("Vivian","Ryan")[i], text_sha256=q.ITEMS[n]["text_sha256"],
                    prior_sha256=self.pin if n == 2 else None, contract_sha256=self.pin,
                    variant="v2" if n == 2 else "v1")
        req = dict(schema="fanren.audio-request/v1", action=q.ITEMS[n]["command"], operation=uid(),
                   turns=[turn], manifest_sha256=self.pin, script_sha256=q.SCRIPT, acceptance_sha256=q.PLAN)
        return dict(scope=q.SCOPE, request=req, direction=q.ITEMS[n]["direction"],
                    action="recording.rework" if n == 2 else "recording.produce")

    def build(self):
        req = self.binding["request"]
        _, unit = b.material(self.binding)
        ticket = dict(workspace_id=q.SCOPE["workspace"], project_id=q.SCOPE["project"],
                      issue_id=q.SCOPE["issue"], grant_id=self.grant)
        raw = dict(ticket=dict(ticket, run_id=self.run, job_id=self.job, execution_permitted=True),
                   claim=dict(ticket, operation_id="fixture", version=self.pin, resource=unit["source_slot"]["id"]),
                   run=self.run, job=self.job, execution=req["operation"], issue=q.SCOPE["issue"],
                   request=req, supervisor=uid(), supervised=True, actor=q.SCOPE["agent"],
                   reviewer=q.SCOPE["reviewer"], approved=True, independent_pass=True, licensed=True,
                   contract=self.data, manifest=self.data, params=unit, expires=int(q.DEADLINE))
        self.host.snapshot.return_value = raw
        return b.rebuild(self.host,self.binding)

    def test_installed_process(self):
        with self.assertRaises(FileExistsError):
            stage(self.tree, CLIENT, BRIDGE)
        import subprocess
        for mode in ("preflight","dispatch","receipt"):
            with self.assertRaises(subprocess.CalledProcessError) as caught:
                q.bridge(mode, self.binding)
            self.assertEqual(caught.exception.returncode, 1)
        with self.assertRaises(PermissionError):
            b.provider()
        with patch.object(b, "RELEASE", self.pin), self.assertRaises(FileNotFoundError):
            b.provider()

    def test_client_to_dispatch_without_runtime(self):
        # The installed contract and native Job logic run unchanged. Only the
        # disposable release pins, host, Guard transport and synthetic IDs differ.
        job = self.build()
        tree = self.root/"simulation"
        stage(tree, CLIENT, BRIDGE)
        raw = self.host.snapshot.return_value
        for key in ("manifest","contract"):
            raw[key] = str(raw[key])
        (tree/"snapshot").write_text(json.dumps(raw))
        (tree/"subject").write_text(json.dumps(job.subject(job.slot)))
        from fixture_audio import fixture
        fixture(tree.parent,INPUTS,self.binding["request"]["operation"])
        provider = tree/"host416.py"
        provider.write_text("""
import json
from pathlib import Path
import managed_voice as voice
class Host:
    root = Path(__file__).parent.parent
    def snapshot(self, op, evidence):
        row = json.loads((self.root/"simulation"/"snapshot").read_bytes())
        for k in ("manifest","contract"):
            row[k] = Path(row[k])
        return row
    def current(self, key):
        return True
    available = current
    def stop_and_reconcile(self, op):
        (self.root/"reconcile").write_text(op)
def connect():
    voice.ENTRY = Host.root/"absent"
    return Host()
""")
        entry = tree/"qa416.py"
        entry.write_text(entry.read_text().replace("RELEASE = None", "RELEASE = "+repr(
            sha256(provider.read_bytes()).hexdigest())))
        # Never derive any native execution number. Exercise parent and grant checks.
        with (tree/"guard_writer.py").open("a") as f:
            f.write("""
snapshot = json.loads((ROOT/"snapshot").read_bytes())
def operation(*args):
    return snapshot["execution"] if args[0] != "recording.claim" else "fixture-claim"
def resolve(action):
    t = snapshot["ticket"]
    a = dict(agent=snapshot["actor"], task=t["run_id"],
             **{k:t[k+"_id"] for k in ("workspace","project","issue")})
    rule = dict(a, action=action, executions=[operation(action)], decision_id="test", id="scope",
                adapter="external_effect", subjects=[json.loads((ROOT/"subject").read_bytes())],
                purpose="QA-AUDIO-01", max_uses=1, review_ref="fixture", auto_bound=True,
                valid_until="2027-01-02T14:10:00Z")
    return a, None, [rule]
def request(token, req):
    assert req["mode"] == "receipt" and req["execution"] == "fixture-claim"
    return dict(req, status="writer_returned", decision="test", action="recording.claim")
""")
        release = (str(entry),sha256(entry.read_bytes()).hexdigest(),None)
        with patch.object(q,"RELEASE",release), sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE attempts(slot INTEGER PRIMARY KEY, operation TEXT UNIQUE, binding TEXT, wav TEXT, receipt TEXT)")
            import subprocess
            with self.assertRaises(subprocess.CalledProcessError):
                q.transact(db,self.binding["request"],0,False)
            self.assertEqual(job.record("launch"), job.binding)
            self.assertEqual((self.root/"reconcile").read_text(),job.identity["execution"])
            self.assertTrue((self.root/"STOP").is_file())
            self.assertFalse((job.folder/"prepare").exists())
            self.assertIsNone(db.execute("SELECT wav FROM attempts").fetchone()[0])

    def test_parameters(self):
        units = [b.material(self.request(i))[1] for i in range(3)]
        self.assertEqual([u["preset"] for u in units], ["Vivian","Ryan","Ryan"])
        for k in ("generation","preset","seed","spoken_text","character_id"):
            self.assertEqual(units[1][k],units[2][k])
        self.assertNotEqual(units[1]["instruct"],units[2]["instruct"])
        self.binding = self.request(2)
        with self.assertRaises(FileNotFoundError):
            self.build()

    def test_job_reconstruction(self):
        job = self.build()
        self.assertIsInstance(job,b.voice.Job)
        self.assertEqual(job.subject(job.slot)["issue_id"], q.SCOPE["issue"])
        self.host.snapshot.return_value["run"] = uid()
        with self.assertRaises(PermissionError):
            b.rebuild(self.host,self.binding)
        self.host.snapshot.return_value["run"] = self.run
        self.host.snapshot.return_value["supervisor"] = q.SCOPE["agent"]
        with self.assertRaises(PermissionError):
            b.rebuild(self.host,self.binding)

    def test_lost_launch(self):
        job = self.build()
        with patch.object(b.Job,"preflight"), patch.object(b,"launch",side_effect=TimeoutError) as start:
            with self.assertRaises(TimeoutError):
                b.handle(self.host,"dispatch",job.binding)
            with self.assertRaises(FileExistsError):
                b.handle(self.host,"dispatch",job.binding)
            self.assertEqual(start.call_count,1)
        b.stop(self.host,job.identity["execution"])
        with self.assertRaises(PermissionError):
            job.current()
        self.host.stop_and_reconcile.assert_called_once_with(job.identity["execution"])

    def test_exchange(self):
        job = self.build()
        job.folder.mkdir()
        b.voice.write_new(job.folder/"launch",job.binding)
        subject = job.subject(job.slot)
        op = job.identity["execution"]
        actor = {k:q.SCOPE[k] for k in ("workspace","project","issue","agent")}
        actor["task"] = self.run
        grant = dict(id=uid(), review_ref="review", decision_id=uid(), candidate=self.pin,
                     policy="fixture", purpose=q.SCOPE["purpose"], level=2, max_uses=1)
        def transport(token, req):
            with sqlite3.connect(self.db,timeout=0) as db, self.assertRaises(sqlite3.OperationalError):
                db.execute("BEGIN IMMEDIATE")
            if req["mode"] == "consume":
                raise ConnectionError("lost")
            return dict(req,result="prepared", reasons=[], decision=grant["decision_id"],
                        action=job.operation, candidate=self.pin, policy="fixture",purpose=q.SCOPE["purpose"],
                        level=2,remaining=1,actor=actor,version=self.pin,ticket=uid())
        context = (dict(request=transport,valid_hash=b.guard.valid_hash,valid_uuid=b.guard.valid_uuid),
                   actor,None,grant,subject,op)
        with patch.object(job,"preflight",return_value=context):
            prepared = job.exchange(job.slot,context)
            with self.assertRaises(ConnectionError):
                job.exchange(job.slot,context,prepared)
            with self.assertRaises(FileExistsError):
                job.exchange(job.slot,context,prepared)
        self.assertEqual(job.record("consume"),job.binding)

    def test_independent_observer(self):
        import job_observer
        identity = self.build().identity
        evidence = dict(run=json.dumps(dict(job=dict(pid=42, actual_exit_code=0,
                                                       own_job_active_processes_after=0))))
        with patch.object(job_observer, "_Kernel") as kernel:
            sample = kernel.return_value.sample
            sample.side_effect = [(42,None,1,1), (42,0,1,2), (42,0,0,2), (42,0,0,2)]
            observer = b.observe(identity, (1,2), 42, lambda key: evidence)
            with self.assertRaises(ValueError):
                observer(identity, "start")
            self.assertEqual(observer(identity, "start")["processes_after"], 0)

    def test_prior_bytes(self):
        self.binding = self.request(1)
        old = self.build()
        old.output.mkdir(parents=True)
        path = old.output/"QA102.wav"
        path.write_bytes(b"synthetic")
        b.voice.write_new(old.folder/"final",dict(binding=old.binding,wav_sha256=self.pin))
        self.binding = self.request(2)
        job = self.build()
        self.assertEqual(job.operation,"recording.rework")
        path.write_bytes(b"changed")
        with self.assertRaises(PermissionError):
            job.current()

    def test_terminal(self):
        job = self.build()
        job.output.mkdir(parents=True)
        (job.output/"QA101.wav").write_bytes(b"synthetic")
        for phase in ("launch","consume"):
            b.voice.write_new(job.folder/phase, job.binding)
        proof = dict(identity=job.identity, request_sha256=b.digest(job.binding), supervisor_final=True,pending=False,
                     processes_after=1,calls=1,exit=0,wav_sha256=self.pin)
        self.host.terminal.return_value = proof
        with self.assertRaises(PermissionError):
            b.terminal(job)
        proof["processes_after"] = 0
        actor = {k:q.SCOPE[k] for k in ("workspace","project","issue","agent")}
        actor["task"] = self.run
        op = job.identity["execution"]
        rule = dict(id=uid(),decision_id=uid(),executions=[op],subjects=[job.subject(job.slot)])
        row = dict(status="writer_returned",used=True,decision=rule["decision_id"],scope=rule["id"],
                   execution=op,task=self.run,action=job.operation)
        with patch.object(b.guard,"resolve",return_value=(actor,None,[rule])), patch.object(
                b.guard,"request",return_value=row), patch.object(b,"launch") as start:
            q.check_terminal(b.handle(self.host,"receipt",job.binding))
            row["execution"] = uid()
            with self.assertRaises(PermissionError):
                b.handle(self.host,"receipt",job.binding)
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
