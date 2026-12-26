"""Private synthetic host only. Never import credentials, attachments or model code."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]/"scripts"
PYTHON = [sys.executable, "-B", "-I", "-S"]
HOST = """
import json, sys, time
from pathlib import Path
p = Path(__file__).parent
r = json.load(sys.stdin)
b = r["binding"]
mode = r["mode"]
with (p/"calls").open("a") as f:
    print(mode, b["action"], file=f)
flag = (p/"flag").read_text()
if mode == "dispatch" and flag == "lost":
    sys.exit(3)
if mode == "preflight":
    result = dict(binding=b, authorized=flag!="denied", supervised=flag!="absent",
                  licensed=True, independent_pass=True, active=True, pending=False,
                  remaining=1, expires=int(time.time())+300, execution=b["request"]["operation"],
                  run="1"*8+"-1111-1111-1111-"+"1"*12, job=b["request"]["operation"],
                  supervisor="22222222-2222-2222-2222-222222222222",subject_sha256="d"*64)
else:
    result = dict(binding=b, state="writer_returned", used=True, pending=False,
                  supervisor_final=True, processes_after=0, calls=1,
                  receipt_ref="fixture", wav_sha256="c"*64)
print(json.dumps(result))
"""


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(p):
    spec = importlib.util.spec_from_file_location(p.stem, p)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


class Integration(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        target = self.root/"disabled"
        self.stage = PYTHON+[ROOT/"stage_qa.py", target, sha(ROOT/"audio.py"), sha(ROOT/"qa_client.py")]
        subprocess.check_output(self.stage)
        self.skill = load(target/"audio.py")
        self.client = target/"qa_client.py"
        self.qa = load(self.client)
        self.db = self.root/"state"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE attempts(slot INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, binding TEXT NOT NULL, wav TEXT, receipt TEXT)")
        self.flag = self.root/"flag"
        self.flag.write_text("ok")

    def bind_fixture(self):
        host = self.root/"host.py"
        host.write_text(HOST)
        release = (str(host), sha(host), str(self.db))
        source = self.client.read_text().replace("RELEASE = None", "RELEASE = "+repr(release))
        self.client = self.root/"fixture.py"
        self.client.write_text(source)
        self.skill.QA_CLIENT = (str(self.client), sha(self.client))

    def send(self, n, prior="c"*64):
        i = min(n, 1)
        turn = ("QA101", "QA102")[i]
        args = SimpleNamespace(turn=[turn], action=self.qa.ACTIONS[n], acceptance=True,
                               operation=str(uuid.uuid4()), turns_sha256=self.qa.SCRIPT,
                               manifest_sha256="a"*64)
        row = dict(turn_id=turn, character_id=("QA-A","QA-B")[i], text_sha256=self.qa.TEXT[i],
                   voice_version=("Vivian","Ryan")[i], contract_sha256="b"*64)
        return self.skill.managed(args, dict(plan=[row], missing=[] if n==2 else [turn]),
                                  {turn: dict(sha256=prior) if n==2 else {}})

    def calls(self):
        return (self.root/"calls").read_text().splitlines()

    def test_disabled_install_rollback(self):
        with self.assertRaisesRegex(PermissionError, "disabled"):
            self.send(0)
        self.assertNotEqual(subprocess.run(self.stage, stderr=subprocess.DEVNULL).returncode, 0)
        self.assertFalse((self.root/"calls").exists())
        self.assertEqual(sha(self.client), sha(ROOT/"qa_client.py"))

    def test_limit_and_prior(self):
        self.bind_fixture()
        for n in (0, 1):
            self.assertEqual(self.send(n)["receipt_ref"], "fixture")
        with self.assertRaises(ValueError):
            self.send(2, "e"*64)
        self.send(2)
        for n in range(3):
            with self.assertRaises(ValueError):
                self.send(n)
        self.assertEqual(self.calls()[1::2], ["dispatch recording.produce"]*2+["dispatch recording.rework"])

    def test_concurrent_first(self):
        self.bind_fixture()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.send, 0) for _ in range(2)]
        self.assertEqual(sum(j.exception() is None for j in jobs), 1)
        self.assertEqual(self.calls(), ["preflight recording.produce", "dispatch recording.produce"])

    def test_denied(self):
        self.bind_fixture()
        self.send(0)
        self.flag.write_text("denied")
        with self.assertRaises(ValueError):
            self.send(1)
        self.flag.write_text("ok")
        with self.assertRaises(ValueError):
            self.send(1)
        self.assertEqual(len(self.calls()), 3)

    def test_supervision_missing(self):
        self.bind_fixture()
        self.flag.write_text("absent")
        with self.assertRaises(ValueError):
            self.send(0)
        self.assertEqual(len(self.calls()), 1)

    def test_disconnect_recovery(self):
        self.bind_fixture()
        self.flag.write_text("lost")
        with self.assertRaisesRegex(ValueError, "STOP UNKNOWN"):
            self.send(0)
        with sqlite3.connect(self.db) as db:
            binding = json.loads(db.execute("SELECT binding FROM attempts").fetchone()[0])
        cmd = PYTHON+[self.client,"--receipt"]
        out = json.loads(subprocess.check_output(cmd, input=json.dumps(binding["request"]).encode()))
        self.assertFalse(out["retry_permitted"])
        self.assertEqual(out["operation"], binding["request"]["operation"])
        for n in (0,1):
            with self.assertRaises(ValueError):
                self.send(n)
        self.assertEqual(len(self.calls()), 3)
        self.assertTrue(self.calls()[-1].startswith("receipt "))


if __name__ == "__main__":
    unittest.main()
