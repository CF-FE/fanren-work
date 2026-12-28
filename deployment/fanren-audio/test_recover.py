"""Synthetic cold-ledger drills. No installed task or model."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
import wave

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from recover import digest, recover


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return sha256(path.read_bytes()).hexdigest()


class Readback(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        issue, run, op, job, supervisor = (str(uuid4()) for _ in range(5))
        self.root = Path(tmp.name).resolve()
        self.home = self.root/issue
        self.work = self.home/"work"
        self.mon = self.work/"monitor"
        self.slot = self.work/"0"
        self.gate = self.work/"gate.sqlite3"
        self.wav = self.slot/"QA"/"QA.wav"
        self.wav.parent.mkdir(parents=True)
        with wave.open(str(self.wav),"wb") as w:
            w.setparams((1,2,24000,0,"NONE",""))
            w.writeframes(b"\x01\x00"*1000)
        self.sha = sha256(self.wav.read_bytes()).hexdigest()
        scope = dict(issue=issue, agent="voice", workspace="ws", project="project", purpose="test")
        action = "recording.produce"
        turn = dict(turn_id="QA",variant="v1",voice_version="preset",character_id="actor",text_sha256="a"*64)
        profile = dict(scope=scope,items=[dict(turn,action=action)],script="b"*64,plan="c"*64)
        contract = put(self.home/"contract.json",profile)
        subject = dict(resource="QA",operation_id="test/QA/v1/generate_custom_voice")
        origin = dict(scope,id="native_test",subjects=[subject],executions=[op],action=action)
        inputs = self.home/"inputs"/("ready-"+op)
        put(inputs/"origin.json",origin)
        put(inputs/"ticket.json",dict(issue=issue,agent="voice",slot=0,job=job,
                                      supervisor=supervisor,manifest_sha256="d"*64))
        request = dict(operation=op,turns=[turn],script_sha256="b"*64,
                       acceptance_sha256="c"*64,manifest_sha256="d"*64)
        key = dict(run=run,job=job,supervisor=supervisor,subject_sha256=digest(subject),expires=1)
        binding = dict(key,scope=scope,action=action,request=request)
        put(self.slot/"consume",binding)
        put(self.wav.parent/"wave.json",dict(sha256=self.sha,purpose="test",
                                           api_action=subject["operation_id"],readback="exact_pcm"))
        self.receipt = origin["id"]+"/"+op
        with closing(sqlite3.connect(self.gate)) as db,db:
            db.executescript("CREATE TABLE gate(issue);CREATE TABLE attempts(slot,operation,binding,wav,receipt);")
            db.execute("INSERT INTO gate VALUES(?)",(issue,))
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(op,json.dumps(binding)))
        put(self.home/"anchor",dict(root=str(self.home),issue=issue,contract=contract,inode=self.gate.stat().st_ino))
        proof = dict(calls=1,supervisor_final=True,pending=False,processes_after=0,wav_sha256=self.sha)
        self.terminal = dict(proof,identity=dict(key,execution=op),request_sha256=digest(binding),exit=0)
        self.final = dict(proof,binding=binding,receipt_ref=self.receipt,state="writer_returned",used=True)
        at = "2026-01-01T00:00:00+00:00"
        self.row = dict(issue=issue,execution=op,action=action,scope=origin["id"],run=run,
                        used_at=at,committed_at=at,reported_at=at,report_run=run)
        guard = self.root/"guard.json"
        self.args = dict(issue=issue,run=run,operation=op,contract_sha256=contract,
                         guard=guard,guard_sha256=put(guard,[self.row]),wav_sha256=self.sha)

    def stop(self):
        for p in [self.work/"STOP",self.mon/"STOP",self.mon/(self.args["operation"]+".unknown")]:
            put(p,{})

    def terminal_files(self):
        put(self.mon/"0/terminal",self.terminal)
        put(self.slot/"final",self.final)

    def snapshot(self):
        return {p:(p.stat().st_mtime_ns,sha256(p.read_bytes()).digest())
                for p in self.root.rglob("*") if p.is_file()}

    def test_lost_reply_after_run_cli(self):
        self.terminal_files()
        with closing(sqlite3.connect(self.gate)) as db,db:
            db.execute("UPDATE attempts SET wav=?, receipt=?",(self.sha,self.receipt))
        before = self.snapshot()
        cmd = [sys.executable,"-IBS",str(HERE/"recover.py"),str(self.home)]
        for k,v in self.args.items():
            cmd.extend(["--"+k.replace("_","-"),str(v)])
        for _ in range(2):
            result = json.loads(subprocess.check_output(cmd))
            self.assertEqual(result["state"],"evidence_only")
            self.assertFalse(result["business_accepted"] or result["retry_permitted"] or result["unresolved"])
            self.assertTrue(result["independently_pinned"])
            self.assertEqual(self.snapshot(),before)

    def test_qa201_no_client_ack(self):
        self.terminal_files()
        self.stop()
        before = self.snapshot()
        result = recover(self.home,**self.args)
        self.assertEqual(result["missing"],["client_receipt"])
        self.assertTrue(result["guard_reported"])
        self.assertIsNone(result["client_receipt"])
        self.assertTrue(result["stopped"] and result["unknown_marker"] and result["unresolved"])
        self.assertEqual(result["artifact"]["sha256"],self.sha)
        self.assertEqual(self.snapshot(),before)

    def test_qa202_guard_report_without_exit(self):
        self.stop()
        before = self.snapshot()
        del self.args["wav_sha256"]
        result = recover(self.home,**self.args)
        self.assertEqual(result["missing"],["client_receipt","terminal","final"])
        self.assertTrue(result["unresolved"] and result["stopped"])
        self.assertFalse(result["retry_permitted"] or result["independently_pinned"])
        self.assertEqual(result["artifact"]["sha256"],self.sha)
        self.assertEqual(self.snapshot(),before)

    def test_wrong_coordinates_or_pin(self):
        before = self.snapshot()
        for key in ("issue","run","operation","guard_sha256","contract_sha256","wav_sha256"):
            with self.subTest(key=key), self.assertRaises((ValueError,PermissionError)):
                recover(self.home,**dict(self.args,**{key:str(uuid4())}))
        self.assertEqual(self.snapshot(),before)

    def test_wrong_guard_binding_even_if_export_pinned(self):
        for key in ("issue","run","execution","action","scope","report_run"):
            self.args["guard_sha256"] = put(self.args["guard"],[dict(self.row,**{key:"other"})])
            with self.subTest(key=key), self.assertRaises(ValueError):
                recover(self.home,**self.args)

    def test_tampered_audio_and_relabelled_metadata(self):
        raw = self.wav.read_bytes()[:-2]+b"\x02\x00"
        self.wav.write_bytes(raw)
        meta = self.wav.parent/"wave.json"
        put(meta,dict(json.loads(meta.read_bytes()),sha256=sha256(raw).hexdigest()))
        with self.assertRaisesRegex(ValueError,"WAV hash"):
            recover(self.home,**self.args)

    def test_terminal_from_another_job(self):
        self.terminal["identity"]["job"] = str(uuid4())
        self.terminal_files()
        with self.assertRaisesRegex(ValueError,"terminal"):
            recover(self.home,**self.args)

    def test_mismatched_receipt_rejected_even_when_artifact_missing(self):
        self.final["wav_sha256"] = "f"*64
        self.terminal_files()
        self.wav.unlink()
        with self.assertRaisesRegex(ValueError,"WAV hash"):
            recover(self.home,**self.args)

    def test_hot_gate_refused(self):
        Path(str(self.gate)+"-wal").touch()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError,"cold gate"):
            recover(self.home,**self.args)
        self.assertEqual(self.snapshot(),before)

    def test_missing_audio_and_guard_report(self):
        self.wav.unlink()
        self.args["guard_sha256"] = put(self.args["guard"],[dict(self.row,reported_at=None)])
        result = recover(self.home,**self.args)
        self.assertIsNone(result["artifact"])
        self.assertIn("wav",result["missing"])
        self.assertIn("guard_report",result["missing"])
        self.assertTrue(result["unresolved"])


if __name__ == "__main__":
    unittest.main()
