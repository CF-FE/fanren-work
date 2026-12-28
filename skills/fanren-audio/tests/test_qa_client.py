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
        target = self.root/"program"
        self.stage = PYTHON+[ROOT/"stage_qa.py", target, sha(ROOT/"audio.py"), sha(ROOT/"qa_client.py")]
        subprocess.check_output(self.stage)
        self.skill = load(target/"audio.py")
        self.client = target/"qa_client.py"
        self.flag = self.root/"flag"
        self.flag.write_text("ok")
        self.acceptance = self.root/"plan"
        self.acceptance.write_bytes(b"fixture plan")
        self.a = self.provision("A")
        self.other = self.provision("B")
        self.select(self.a,0)

    def provision(self, label):
        scope = {k:str(uuid.uuid4()) for k in ("workspace","project","issue","agent","reviewer")}
        scope.update(engine="CustomVoice",cost=0,local_only=True,max_total=3)
        items = []
        for n in range(3):
            i = min(n,1)
            items.append(dict(turn_id=label+str(i),character_id="C"+str(i),
                voice_version="fixture"+str(i),text_sha256=str(i)*64,seed=i,
                variant="v2" if n==2 else "v1", prior=1 if n==2 else None,
                command=("first","batch","revise")[n],direction="fixture",
                action="recording.rework" if n==2 else "recording.produce"))
        profile = dict(usage="qa-only",scope=scope,lead=str(uuid.uuid4()),items=items,deadline=2100000000,
                       plan=sha(self.acceptance),script=hashlib.sha256(label.encode()).hexdigest())
        home = self.root/"tasks"/scope["issue"]
        (home/"work").mkdir(parents=True)
        (home/"contract.json").write_text(json.dumps(profile))
        db = home/"work/gate.sqlite3"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE gate(issue TEXT)")
            con.execute("INSERT INTO gate VALUES(?)",(scope["issue"],))
            con.execute("CREATE TABLE attempts(slot INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, binding TEXT NOT NULL, wav TEXT, receipt TEXT)")
        anchor = dict(issue=scope["issue"],root=str(home),inode=db.stat().st_ino,contract=sha(home/"contract.json"))
        (home/"anchor").write_text(json.dumps(anchor))
        return home

    def select(self,home,n,op=None):
        self.db = home/"work/gate.sqlite3"
        self.active = dict(issue=home.name,contract=sha(home/"contract.json"),slot=n,
                           operation=op or str(uuid.uuid4()))
        (self.root/"active.json").write_text(json.dumps(self.active))

    def bind_fixture(self):
        # One private test release. Only the external bridge is synthetic.
        host = self.client.parent/"host.py"
        host.write_text(HOST.replace("Path(__file__).parent","Path(__file__).parent.parent"))
        release = (str(host),sha(host))
        self.client.write_text(self.client.read_text().replace("RELEASE = None","RELEASE = "+repr(release)))
        self.skill.CLIENT = (str(self.client), sha(self.client))

    def send(self,n,prior="c"*64,home=None,wrong=False):
        profile = json.loads(((home or self.a)/"contract.json").read_text())
        item = profile["items"][n]
        turn = item["turn_id"]
        args = SimpleNamespace(turn=[turn],operation=self.active["operation"],action=item["command"],
                  acceptance=self.acceptance,turns_sha256="e"*64 if wrong else profile["script"],
                  manifest_sha256="a"*64)
        row = {k:item[k] for k in ("turn_id","character_id","text_sha256","voice_version")}
        row["contract_sha256"]="b"*64
        return self.skill.managed(args, dict(plan=[row], missing=[] if n==2 else [turn]),
                                  {turn:dict(sha256=prior) if n==2 else {}})

    def test_switch(self):
        self.bind_fixture()
        def pins():
            return {p.name:sha(p) for p in self.client.parent.iterdir()}
        before = pins()
        op = self.active["operation"]
        self.assertEqual(self.send(0)["receipt_ref"],"fixture")
        self.select(self.a,1,op)
        with self.assertRaises(ValueError):
            self.send(1)
        (self.a/"work/STOP").touch()
        self.select(self.a,1)
        with self.assertRaises(ValueError):
            self.send(1)
        self.select(self.other,0)
        for wrong in (False,True):
            with self.assertRaises(ValueError):
                self.send(0,home=self.other if wrong else self.a,wrong=wrong)
        self.assertEqual(self.send(0,home=self.other)["receipt_ref"],"fixture")
        self.assertEqual(len(self.calls()),4)
        self.assertEqual(before,pins())
        self.select(self.a,0,op)
        result=self.skill.invoke_client(dict(operation=op),True)
        self.assertFalse(result["retry_permitted"])
        self.assertEqual(self.calls()[-1],"receipt recording.produce")

    def test_expired(self):
        self.bind_fixture()
        contract=self.a/"contract.json"
        doc=json.loads(contract.read_text())
        doc["deadline"]=1
        contract.write_text(json.dumps(doc))
        self.select(self.a,0)
        anchor=self.a/"anchor"
        anchor.write_text(json.dumps(dict(json.loads(anchor.read_text()),contract=sha(contract))))
        with self.assertRaises(ValueError):
            self.send(0)
        self.assertFalse((self.root/"calls").exists())

    def calls(self):
        return (self.root/"calls").read_text().splitlines()

    def test_disabled_install_rollback(self):
        with self.assertRaisesRegex(PermissionError, "disabled"):
            self.send(0)
        self.assertNotEqual(subprocess.run(self.stage, stderr=subprocess.DEVNULL).returncode, 0)
        self.assertFalse((self.root/"calls").exists())
        self.assertEqual(sha(self.client), sha(ROOT/"qa_client.py"))

    def test_forked_revision_prevents_call(self):
        self.bind_fixture()
        path=self.a/"contract.json"
        profile=json.loads(path.read_bytes())
        profile["items"].append(dict(profile["items"][-1],variant="v3"))
        profile["scope"]["max_total"]=4
        path.write_text(json.dumps(profile))
        anchor=self.a/"anchor"
        anchor.write_text(json.dumps(dict(json.loads(anchor.read_bytes()),contract=sha(path))))
        self.select(self.a,0)
        with self.assertRaises(ValueError):
            self.send(0)
        self.assertFalse((self.root/"calls").exists())

    def test_monitor_stop_alone_prevents_call(self):
        self.bind_fixture()
        (self.a/"work/monitor").mkdir()
        (self.a/"work/monitor/STOP").touch()
        with self.assertRaises((PermissionError,ValueError)):
            self.send(0)
        self.assertFalse((self.root/"calls").exists())

    def test_limit_and_prior(self):
        self.bind_fixture()
        for n in (0, 1):
            self.select(self.a,n)
            self.assertEqual(self.send(n)["receipt_ref"], "fixture")
        with self.assertRaises(ValueError):
            self.select(self.a,2)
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
        self.select(self.a,1)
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
        out = json.loads(subprocess.check_output(cmd, input=json.dumps(dict(operation=binding["request"]["operation"])).encode()))
        self.assertFalse(out["retry_permitted"])
        self.assertEqual(out["operation"], binding["request"]["operation"])
        for n in (0,1):
            with self.assertRaises(ValueError):
                self.send(n)
        self.assertEqual(len(self.calls()), 3)
        self.assertTrue(self.calls()[-1].startswith("receipt "))


if __name__ == "__main__":
    unittest.main()
