"""Offline build checks. No Windows task, Guard request, model or speech."""
import importlib.util
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import local_release as release
import local_task as task
import state416 as st
if sys.argv[1:] == ["--build-only"]:
    source = tempfile.TemporaryDirectory()
    tree = shutil.copytree(HERE.parents[1]/"skills/fanren-audio", Path(source.name).resolve()/"skill",
                           symlinks=True, ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
    CLIENT = tree/"scripts/qa_client.py"
else:
    CLIENT=Path(sys.argv[1]).resolve()
SKILL=CLIENT.parents[1]


class ReleaseFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.site=self.root/"site"
        self.site.mkdir()
        self.out=self.root/"bundle"
        pins={}
        for name in ("cert.pem","endpoint.json","quant_factory.py"):
            path=self.site/name
            path.write_bytes(b"{}")
            pins[name]=release.digest(path)
        for name in ("launcher","interpreter","bridge_python"):
            pins[name]="a"*64
        self.cfg=dict(principals=dict(writer="S-1-5-21-1-2-3-1002"),
                      supervisor=str(uuid4()),launcher=release.INT4,
                      interpreter="D:/fixture/python.exe",bridge_python="D:/fixture/python.exe",pins=pins)

        # Synthetic, self-contained selection for offline build and ledger tests.
        self.profile=st.read(HERE/"profiles/416.json")
        self.issue=str(uuid4())
        self.profile["scope"].update(issue=self.issue,purpose="fixture")
        self.profile.update(deadline=2100000000,episode="fixture",channel="offline")
        self.source=self.root/"input"
        self.source.mkdir()
        for key,name in (("inputs","content.json"),("script","script.json"),("plan","plan.json")):
            st.save(self.source/name,{"fixture":name})
            self.profile[key]=release.digest(self.source/name)
        self.path=self.root/"profile.json"

    def build(self,*,digest=None):
        path=self.site/"site.json"
        st.save(path,self.cfg)
        st.save(self.path,self.profile)
        return release.build(SKILL,self.site,self.out,release.digest(path),
                             profile_file=self.path,contract_pin=digest or release.digest(self.path))


class OfflineBuild(ReleaseFixture):
    def test_independent_assignment(self):
        site=self.site/"site.json"
        st.save(site,self.cfg)
        st.save(self.path,self.profile)
        pin=release.digest(self.path)
        result=json.loads(subprocess.check_output([
            sys.executable,"-B","-I","-S",HERE/"local_release.py","build-assignment",
            self.path,pin,SKILL,self.site,self.out,release.digest(site)]))
        self.assertFalse(result["enabled"])
        self.assertEqual(release.digest(self.out/"contract.json"),pin)
        target=release.PureWindowsPath("C:/ProgramData")/("FanrenAudio-"+self.issue)
        self.assertEqual(result["assignment"]["directory"],(target/"tasks"/self.issue/"work").as_posix())
        self.assertEqual(result["assignment"]["issue"],self.issue)
        self.assertEqual(result["assignment"]["expires"],"2036-07-18T13:20:00.000Z")
        for name in ("skill/scripts/station.py","skill/scripts/qa_client.py","program/state416.py",
                     "program/acl416.ps1","maintain.ps1"):
            content=(self.out/name).read_text().replace(chr(92),"/")
            self.assertIn(target.as_posix(),content)
            self.assertNotIn(release.TEMPLATE_ROOT.as_posix(),content)
        self.assertIn(pin,(self.out/"program/local_task.py").read_text())
        self.assertEqual(result,release.verify(self.out,result["manifest"]))

    def test_reject_unpinned_or_retired(self):
        with self.assertRaises(TypeError):
            release.build(SKILL,self.site,self.out,"a"*64)
        with self.assertRaises(PermissionError):
            self.build(digest="0"*64)
        with self.assertRaises(PermissionError):
            release.assignment(dict(self.profile,usage="production"))
        for name in ("416.json", "426.json", "427.json"):
            with self.subTest(name=name),self.assertRaises(PermissionError):
                release.assignment(st.read(HERE/"profiles"/name))
        for key,value in (("issue","../old"),("issue","ABCDABCD-ABCD-ABCD-ABCD-ABCDABCDABCD"),
                          ("agent",str(uuid4())),("project",str(uuid4())),("local_only",False),
                          ("root","C:/ProgramData/FanrenAudioLocal")):
            changed=dict(self.profile["scope"],**{key:value})
            with self.subTest(key=key),self.assertRaises(PermissionError):
                release.assignment(dict(self.profile,scope=changed))
        with self.assertRaises(PermissionError):
            release.assignment(dict(self.profile,root="C:/ProgramData/FanrenAudioQA427"))
        self.assertFalse(self.out.exists())

    def test_no_site_root_override(self):
        self.cfg["root"]="C:/ProgramData/FanrenAudioLocal"
        with self.assertRaises(PermissionError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_retired_cli(self):
        for args in (["build"], ["build-assignment","426"]):
            check=subprocess.run([sys.executable,"-B","-I","-S",HERE/"local_release.py",
                                  *args,SKILL,self.site,self.out,"0"*64],capture_output=True)
            self.assertNotEqual(check.returncode,0)
            self.assertIn(b"PROFILE_SHA",check.stderr)
            self.assertFalse(self.out.exists())

    def test_build_and_entry(self):
        result=self.build()
        self.assertFalse(result["enabled"])
        self.assertEqual(release.skill_pin(SKILL),release.SKILL)
        program=self.out/"program"
        self.assertTrue({"route416.py", "transport416.py"}.isdisjoint(release.inventory(program)))
        for path in self.out.rglob("*.py"):
            compile(path.read_bytes(),str(path),"exec")
        for file in (program/"native_qualification.py",self.out/"skill/scripts/audio.py"):
            subprocess.run([sys.executable,"-I","-B",file,"--help"],stdout=subprocess.DEVNULL,check=True)
        client=self.out/"skill/scripts/qa_client.py"
        for name in ("qa416.py", "managed_voice.py", "runtime_local.py"):
            self.assertIn(release.INT4, (program/name).read_text())
        spec=importlib.util.spec_from_file_location("offline",client)
        q=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(q)
        self.assertEqual(q.RELEASE[1],release.digest(program/"qa416.py"))
        with patch.object(q,"protected",return_value=b"fake"),patch.object(q.hashlib,"sha256") as hashfn, \
             patch.object(q.subprocess,"run") as launch,patch.object(q.Path,"is_absolute",return_value=True), \
             patch.object(q.Path,"resolve",lambda p,**kw:p),patch.object(q.Path,"read_bytes",return_value=b"bridge"):
            hashfn.return_value.hexdigest.side_effect=[q.RELEASE[1],"a"*64]
            launch.return_value.stdout=b'{"binding":{}}'
            q.bridge("preflight",{})
            self.assertEqual(launch.call_args.args[0],[release.INT4,"-B","-I",q.RELEASE[0]])
        client.write_bytes(b"changed")
        with self.assertRaises(PermissionError):
            release.verify(self.out,result["manifest"])

    def test_monitor_is_local(self):
        self.build()
        self.assertFalse((self.out/"skill/scripts/monitor.py").exists())
        self.assertEqual(st.read(self.out/"release.json")["pins"]["monitor.py"],
                         release.digest(self.out/"program/monitor.py"))
        self.assertFalse((self.out/"program/owner416.py").exists())
        for p in [self.out/"maintain.ps1",self.out/"program/acl416.ps1"]:
            for name in ("ScheduledTask","Schedule.Service","RegistrationPassword","StartWatch"):
                self.assertNotIn(name,p.read_text())

    def test_runtime_refuses_no_site(self):
        self.build()
        check=subprocess.run([sys.executable,"-B","-I","-S",self.out/"program/runtime_local.py"],
                             capture_output=True)
        self.assertNotEqual(check.returncode,0)
        self.assertIn(b"wrong managed interpreter",check.stderr)

    def test_wrong_interpreter(self):
        self.cfg["launcher"]="python"
        with self.assertRaises(PermissionError):
            self.build()

    def test_identity_collision(self):
        self.cfg["principals"]["owner"]=self.cfg["principals"]["writer"]
        with self.assertRaises(PermissionError):
            self.build()


@unittest.skipIf(os.name=="nt","synthetic ledger requires a private Unix scratch directory")
class LocalRelease(ReleaseFixture):
    def setUp(self):
        super().setUp()
        env=patch.dict(os.environ,TMPDIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.build()
        bound=patch.object(task,"PROFILE",release.digest(self.path))
        bound.start()
        self.addCleanup(bound.stop)

    def first_selection(self):
        base=self.out
        issue=st.read(base/"contract.json")["scope"]["issue"]
        home=base/"tasks"/issue
        home.mkdir(parents=True,mode=0o700)
        (home/"inputs").mkdir()
        source=self.source
        op=str(uuid4())
        files={}
        for name in ("origin.json","ticket.json","claim.json","review.json","contract","license.json","manifest.json"):
            st.save(source/name,dict(executions=[op],action="recording.produce",issue=issue,slot=0,
                                     agent=st.read(base/"contract.json")["scope"]["agent"],expires=2100000000))
            files[name]=release.digest(source/name)
        st.save(source/"index.json",dict(issue=issue,operation=op,slot=0,files=files))
        pin=release.digest(source/"index.json")
        with self.assertRaises(PermissionError):
            task.select(base,source,"0"*64)
        self.assertEqual(task.select(base,source,pin)["attempts"],0)
        return base,home,source,pin,op

    def test_prepare_rejects_retired_expired_bound_or_duplicate(self):
        base,home,source,_,op=self.first_selection()
        ticket=st.read(source/"ticket.json")
        index=st.read(source/"index.json")
        ticket.update(job=str(uuid4()),expires=st.read(base/"contract.json")["deadline"])
        def prepare(**changes):
            (source/"ticket.json").write_text(json.dumps(dict(ticket,**changes)))
            index["files"]["ticket.json"]=release.digest(source/"ticket.json")
            (source/"index.json").write_text(json.dumps(index))
            return task.select(base,source,release.digest(source/"index.json"),prepare=True)
        for bad in [dict(expires=1),dict(run=str(uuid4())),dict(agent=str(uuid4())),
                    dict(job="41ac005d-1262-42b7-9876-720dc3e00c49")]:
            with self.assertRaises(PermissionError):
                prepare(**bad)
        self.assertEqual(prepare()["attempts"],0)
        with self.assertRaises(FileExistsError):
            prepare()
        st.save(home/"work"/"0.claim",{})
        with self.assertRaises(PermissionError):
            prepare()

    def test_select_and_replay(self):
        base,home,source,pin,op=self.first_selection()
        with self.assertRaises(FileExistsError):
            task.select(base,source,pin)
        self.assertTrue(task.rollback(base)["stopped"])
        with self.assertRaises(PermissionError):
            task.select(base,source,pin)

    def test_accept_then_select_without_mp3(self):
        self.accept_sequence(False)

    def test_seal_before_publish(self):
        self.accept_sequence(True)

    def accept_sequence(self,race):
        base,home,source,pin,op=self.first_selection()
        self.assertTrue((home/"work/monitor").is_dir())
        key=dict(execution=op,job=str(uuid4()),run=str(uuid4()),supervisor=str(uuid4()),subject_sha256="e"*64,expires=1798899000)
        wav="c"*64
        binding=dict(request=dict(operation=op),**{k:v for k,v in key.items() if k!="execution"})
        raw=json.dumps(binding,sort_keys=True,separators=(",",":"))
        with st.closing(st.database(home,True)) as db,db:
            db.execute("INSERT INTO attempts VALUES(0,?,?,?,?)",(op,raw,wav,"fixture"))
        (home/"work/monitor/0").mkdir()
        st.save(home/"work/monitor/0/terminal",dict(identity=key,supervisor_final=True,pending=False,
                wav_sha256=wav,processes_after=0,calls=1,exit=0,request_sha256=st.sha256(raw.encode()).hexdigest()))
        (home/"work/0").mkdir()
        final=dict(binding=binding,receipt_ref="fixture",wav_sha256=wav,state="writer_returned",used=True,
                   pending=False,supervisor_final=True,calls=1,processes_after=0)
        st.save(home/"work/0/final",final)
        self.assertFalse(st.verify(home)["unresolved"])
        for mark in (home/"work"/(op+".stop"),home/"work/monitor"/(op+".unknown")):
            mark.touch()
            self.assertTrue(st.verify(home)["unresolved"])
            with self.assertRaises(PermissionError):
                st.verified_result(home,0)
            mark.unlink()
        proof=st.read(home/"work/monitor/0/terminal")
        for change in (dict(exit=1),dict(exit=False),dict(calls=2),dict(processes_after=1),
                       dict(identity=dict(key,run=str(uuid4()))),dict(request_sha256="f"*64)):
            (home/"work/monitor/0/terminal").write_text(json.dumps(dict(proof,**change)))
            self.assertTrue(st.verify(home)["unresolved"])
        (home/"work/monitor/0/terminal").write_text(json.dumps(proof))
        item=dict(issue=st.ISSUE,identity=key,execution=op,wav_sha256=wav,
                  final=st.sha256(json.dumps(final,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
                  receipt_ref="fixture",decision="accepted",receipt_verified=True,artifact_verified=True,
                  receipt_review=str(uuid4()),artifact_review=str(uuid4()),acceptance=str(uuid4()))
        dest=home/"inputs/0.accepted.json"
        def submit(**changes):
            path=source/str(uuid4())
            st.save(path,dict(item,**changes))
            return task.accept(base,path,release.digest(path))
        for change in [dict(execution=str(uuid4())),dict(identity={}),dict(receipt_verified=False),
                       dict(artifact_verified=False),dict(acceptance=item["receipt_review"])]:
            with self.assertRaises(PermissionError):
                submit(**change)
            self.assertFalse(dest.exists())
        second=str(uuid4())
        index=st.read(source/"index.json")
        index.update(operation=second,slot=1)
        for name in ("origin.json","ticket.json"):
            path=source/name
            path.write_text(json.dumps(dict(st.read(path),slot=1,executions=[second])))
            index["files"][name]=release.digest(path)
        (source/"index.json").write_text(json.dumps(index))
        pin=release.digest(source/"index.json")
        with self.assertRaises(FileNotFoundError):
            task.select(base,source,pin)
        self.assertFalse(any(base.rglob("*.mp3")))
        if race:
            # Pause at the actual publication syscall, after the last precheck.
            stopped=threading.Event()
            link,once=task.os.link,st.once
            def signal(path,value):
                once(path,value)
                if path==home/"work/monitor/STOP":
                    stopped.set()
            with ThreadPoolExecutor(1) as pool,patch.object(st,"once",signal):
                def publish(src,target):
                    self.assertEqual(target,dest)
                    self.sealing=pool.submit(st.seal,home,key)
                    self.assertTrue(stopped.wait(3))
                    return link(src,target)
                with patch.object(task.os,"link",publish),self.assertRaises(PermissionError):
                    submit()
                self.sealing.result(timeout=3)
            self.assertEqual(st.read(dest),item)
            self.assertEqual(st.read(home/"work/monitor"/(op+".unknown")),dict(identity=key,status="UNKNOWN"))
            self.assertTrue(st.verify(home)["unresolved"])
            with self.assertRaises(PermissionError):
                st.accepted(home,0)
            with self.assertRaises(PermissionError):
                task.select(base,source,pin)
            self.assertEqual(st.read(base/"active.json")["operation"],op)
            return
        self.assertEqual(submit(),dict(accepted_slot=0,execution=op))
        original=dest.read_bytes()
        self.assertEqual(submit()["accepted_slot"],0)
        with self.assertRaises(PermissionError):
            submit(acceptance=str(uuid4()))
        self.assertEqual(dest.read_bytes(),original)
        self.assertEqual(task.select(base,source,pin)["attempts"],1)
        self.assertEqual(st.read(base/"active.json")["operation"],second)

    def test_preserve_pending(self):
        home=self.root/"Multica"
        home.mkdir()
        profile=st.read(self.path,task.PROFILE)
        issue=profile["scope"]["issue"]
        base=home/"tasks"/issue
        base.mkdir(parents=True,mode=0o700)
        (base/"contract.json").write_bytes(self.path.read_bytes())
        op=str(uuid4())
        st.save(home/"active.json",dict(issue=issue,operation=op,contract=task.PROFILE,slot=0))
        st.bind(home)
        st.initialize(home=base)
        with st.closing(st.database(base,True)) as db,db:
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(op,'{"request":{}}'))
        for _ in range(2):
            status=task.rollback(home)
            self.assertTrue(status["unresolved"] and status["stopped"])
            self.assertEqual(status["attempts"],1)
        self.assertEqual(st.read(base/"work/monitor"/(op+".unknown"))["identity"]["execution"],op)
        with self.assertRaises(FileExistsError):
            st.initialize(base)


if __name__=="__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
