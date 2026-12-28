"""Offline only. No active release, authorization calls, Windows process or media."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
import install_host416 as install
import state416 as st

if sys.argv[1]=="reserve":
    try:
        st.ISSUE,st.CONTRACT = sys.argv[3:5]
        st.LIMIT = int(sys.argv[5])
        st.reserve(Path(os.environ["TMPDIR"])/st.ISSUE,0,dict(execution=sys.argv[2]))
    except FileExistsError:
        sys.exit(3)
    sys.exit(0)

CLIENT,INPUT = [Path(p).resolve(strict=True) for p in sys.argv[1:]]


class TestHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tree = Path(cls.tmp.name).resolve()/"program"
        cls.pin = install.aggregate(install.package())
        install.stage(cls.tree,CLIENT,cls.pin)
        from fixture_audio import fixture
        fixture(cls.tree.parent,INPUT)
        sys.path.insert(0,str(cls.tree))
        global h,o
        import host416 as h
        sys.path.insert(1,str(CLIENT.parent))
        import monitor as o

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        tmp = Path(t.name).resolve()
        env = patch.dict(os.environ,TMPDIR=str(tmp))
        env.start()
        self.addCleanup(env.stop)
        self.base = tmp/st.ISSUE
        self.base.mkdir(mode=0o700)
        st.initialize(self.base)
        self.op = str(uuid4())
        self.key = dict(execution=self.op)
        for module in (h,o):
            p = patch.multiple(module,HOME=self.base,OWNER=self.base/"work/monitor",ROOT=self.base/"work")
            p.start()
            self.addCleanup(p.stop)

    def pending(self):
        with closing(st.database(self.base,True)) as db,db:
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(self.op,'{"request":{}}'))

    def test_live_binding_refuses_other_actor_and_run(self):
        run=str(uuid4())
        ticket=dict(slot=0,job=str(uuid4()))
        claim={"resource":"fixture"}
        with patch.dict(os.environ,MULTICA_AGENT_ID=str(uuid4()),MULTICA_TASK_ID=run):
            with self.assertRaises(PermissionError):
                h.active_run(ticket,claim,self.op)
            os.environ["MULTICA_AGENT_ID"]=h.S["agent"]
            self.assertEqual(h.active_run(ticket,claim,self.op),run)
            with patch.object(h.b.guard,"operation",return_value="reservation"):
                st.save(h.ROOT/"0.claim",dict(subject=claim,claim="reservation",
                        identity=dict(run=run,execution=self.op,job=ticket["job"])))
                self.assertEqual(h.active_run(ticket,claim,self.op),run)
                os.environ["MULTICA_TASK_ID"]=str(uuid4())
                with self.assertRaises(PermissionError):
                    h.active_run(ticket,claim,self.op)

    def test_reserved_once_for_selected_run(self):
        import claim416
        from types import SimpleNamespace
        from unittest.mock import Mock
        b=h.b
        actor={k:h.S[k] for k in ("workspace","project","issue","agent")}
        actor["task"]=str(uuid4())
        unit=dict(source_slot=dict(id="QA101"),variant="v1")
        grant=str(uuid4())
        version=b.digest(dict(grant_id=grant,profile_sha256=b.qa.POLICY,unit=unit))
        claim=dict(operation_id="QA-AUDIO-01/QA101/v1/generate_custom_voice",resource="QA101",version=version,grant_id=grant)
        cid=b.guard.operation("recording.claim",claim,h.S["project"])
        spec=SimpleNamespace(key=dict(run=actor["task"],expires=b.qa.DEADLINE),claim=claim,unit=unit,
                             work=h.ROOT/"0",origin={},n=0)
        rule=dict(action="recording.claim",purpose=h.S["purpose"],adapter="external_effect",executions=[cid])
        def execute(action, subject, nonce, effect, *, context, recheck):
            self.assertEqual(action,"recording.claim")
            recheck(rule,cid)
            effect()
        with patch.multiple(h,installation=Mock(),load=Mock(return_value=spec),lookup=Mock(return_value="eligible"),
                            route_for=Mock(return_value="eligible"),veto=Mock(),confirm_claim=Mock()), \
             patch.multiple(b,SELECTION=dict(operation=self.op,slot=0),INT4=Path(sys.executable)), \
             patch.multiple(b.guard,resolve=Mock(return_value=(actor,None,[rule])),_execute=Mock(side_effect=execute)):
            for obj, change in [(actor,dict(task=str(uuid4()))),(claim,dict(version="0"*64))]:
                with patch.dict(obj,change), self.assertRaises(PermissionError):
                    claim416.reserve(h,self.op)
            b.guard._execute.assert_not_called()
            self.assertEqual(claim416.reserve(h,self.op),cid)
            self.assertEqual(st.read(h.ROOT/"0.claim")["claim"],cid)
            with self.assertRaises(PermissionError):
                claim416.reserve(h,self.op)
            b.guard._execute.assert_called_once()
            h.confirm_claim.assert_called_once_with(spec)

    def test_readback(self):
        self.assertEqual(install.verify(self.tree,self.pin),install.package())
        with self.assertRaises(FileExistsError):
            install.stage(self.tree,CLIENT,self.pin)
        with self.assertRaises(PermissionError):
            install.verify(self.tree,"0"*64)
        for fn in (h.connect,h.b.provider):
            with self.assertRaises(PermissionError):
                fn()
        self.assertFalse((self.tree/"owner416.py").exists())

    def test_client_disabled_in_full_package(self):
        q = h.b.qa
        with patch.object(q,"RELEASE",(str(self.tree/"qa416.py"), install.BRIDGE, None)):
            for verb in ("preflight","dispatch","receipt"):
                with self.assertRaises(subprocess.CalledProcessError):
                    q.bridge(verb,{"request":{"operation":self.op}})
        self.assertEqual(st.verify(self.base)["attempts"],0)

    def test_no_reinit_or_relocation(self):
        with self.assertRaises(FileExistsError):
            st.initialize(self.base)
        moved = self.base.with_name("another")
        moved.mkdir(mode=0o700)
        with self.assertRaises(PermissionError):
            st.initialize(moved)
        st.dbpath(self.base).rename(self.base/"held")
        with self.assertRaises(FileNotFoundError):
            st.verify(self.base)
        with self.assertRaises(FileExistsError):
            st.initialize(self.base)

    def test_stop_sources_are_independent(self):
        for rel in ("owner/STOP","work/monitor/STOP","work/STOP","inputs/REVOKED"):
            mark=self.base/rel
            mark.touch()
            self.assertTrue(st.verify(self.base)["stopped"])
            with self.assertRaises(PermissionError):
                st.reserve(self.base,0,self.key)
            mark.unlink()
        with patch.object(Path,"lstat",side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                st.stopped(self.base)
        self.assertFalse(st.stopped(self.base))

    def test_concurrent_intent(self):
        self.pending()
        procs = [subprocess.Popen([sys.executable,"-I","-B","-S",__file__,"reserve",self.op,st.ISSUE,st.CONTRACT,str(st.LIMIT)]) for i in range(4)]
        self.assertEqual(sorted(p.wait(timeout=10) for p in procs),[0,3,3,3])
        self.assertEqual(st.read(self.base/"work/monitor/0.intent"),self.key)

    def test_rollback(self):
        self.pending()
        for _ in range(2):
            row = install.rollback(self.base)
            self.assertTrue(row["unresolved"] and row["stopped"])
        with self.assertRaises(PermissionError):
            st.reserve(self.base,0,self.key)
        with closing(st.database(self.base,True)) as db,self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM attempts")

    def test_confirmed_not_reset(self):
        self.pending()
        with closing(st.database(self.base,True)) as db,db:
            db.execute("UPDATE attempts SET binding=?",('{"request":{},"job":"fixture"}',))
            db.execute("UPDATE attempts SET wav=?,receipt=?",("a"*64,"fixture"))
        result = install.rollback(self.base)
        self.assertEqual(result["used_confirmed"],1)
        self.assertTrue(result["unresolved"])
        with closing(st.database(self.base,True)) as db,self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE attempts SET wav=NULL")

    def test_owner_seals_on_missing_identity(self):
        from types import SimpleNamespace
        import time
        self.pending()
        s = SimpleNamespace(n=0, key=dict(self.key,expires=time.time()+120),owner=h.OWNER/"0")
        with self.assertRaises((TypeError,PermissionError)):
            o.Monitor({},s).execute()
        self.assertTrue(st.verify(self.base)["stopped"])
        self.assertTrue((h.OWNER/(self.op+".unknown")).exists())
        self.assertEqual(len(list(h.OWNER.glob("*.audit"))),1)

    def test_unknown_sticks(self):
        self.pending()
        for _ in range(2):
            st.seal(self.base,self.key)
        self.assertEqual(st.read(h.OWNER/(self.op+".unknown"))["identity"],self.key)
        self.assertTrue(st.verify(self.base)["stopped"])
        with self.assertRaises(PermissionError):
            st.reserve(self.base,0,self.key)

    def test_timeout_reclaims_once(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import time
        s=SimpleNamespace(n=0,key=dict(self.key,expires=time.time()+90),owner=h.OWNER/"0")
        s.key.update(job=str(uuid4()),run=str(uuid4()),supervisor=str(uuid4()),subject_sha256="d"*64)
        instance=o.Monitor({},s)
        job=instance.job=Mock()
        instance.deadline=0
        with patch.object(h.b.qa,"current"),self.assertRaises(PermissionError):
            instance.execute()
        job.close.assert_called_once()
        self.assertTrue(st.verify(self.base)["stopped"])
        with self.assertRaises(PermissionError):
            st.reserve(self.base,0,s.key)

    def test_disconnect_and_timeout(self):
        from types import SimpleNamespace
        spec=SimpleNamespace(key=self.key)
        monitor=h.WriterMonitor(spec)
        with patch.object(h.b.qa,"current"),patch.object(h,"lookup",side_effect=ConnectionError):
            monitor.poll()
        self.assertTrue((h.ROOT/(self.op+".stop")).exists())
        with self.assertRaises(PermissionError):
            monitor.check()
        other=h.WriterMonitor(spec)
        other.last-=16
        with self.assertRaises(PermissionError):
            other.check()

    def test_no_automatic_acceptance(self):
        row=dict(execution=self.op,identity=self.key,wav_sha256="a"*64,
                 processes_after=0,business_accepted=False)
        st.save(h.OWNER/"0.process",row)
        (h.ROOT/"0").mkdir()
        st.save(h.ROOT/"0/final",dict(binding=dict(request=dict(operation=self.op)),
                                       receipt_ref="fixture",wav_sha256="a"*64))
        with self.assertRaises(FileNotFoundError):
            st.accepted(self.base,0)
        self.assertFalse(st.verify(self.base)["business_accepted"])
        final=st.read(h.ROOT/"0/final")
        evidence=dict(issue=st.ISSUE,identity=self.key,execution=self.op,wav_sha256="a"*64,
                      final=h.b.digest(final),receipt_ref="fixture",decision="accepted",
                      receipt_verified=True,artifact_verified=False,
                      receipt_review=str(uuid4()),artifact_review=str(uuid4()),acceptance=str(uuid4()))
        path=self.base/"inputs/0.accepted.json"
        st.save(path,evidence)
        with self.assertRaises(PermissionError):
            st.accepted(self.base,0)
        evidence["artifact_verified"]=True
        path.write_text(json.dumps(evidence))
        self.assertEqual(st.accepted(self.base,0)["execution"],self.op)
        self.assertFalse(h.b.used(None))
        self.assertTrue(h.b.used("2026-12-27T01:02:03+00:00"))

    def test_gate_is_in_work_and_only_one_restricted_sid_matches(self):
        import effective416 as eff
        work=self.base/"work"
        gate=work/"gate.sqlite3"
        root=dict(sid="S-1-4-1-2",allow=True,mask=0x110156,inherited=False,flags=3,propagation=0)
        child=dict(root,inherited=True,flags=0)
        rows={work:[root],gate:[child]}
        restricted={root["sid"],"S-1-4-1-2-3"}
        def check(cwd=work,mask=6,gate_mask=2):
            eff.check_workspace(self.base,cwd,restricted,
                                lambda path,bits: ((mask if path==work else gate_mask)&bits)==bits,
                                rows.__getitem__)
        check()
        restricted.add("S-1-1-0")
        rows[work].insert(0,dict(root,sid="S-1-1-0",allow=False,flags=1,mask=0x40))
        check()
        with patch.dict(rows[work][0],allow=True),self.assertRaises(PermissionError):
            check()
        with patch.dict(child,sid="S-1-1-0"),self.assertRaises(PermissionError):
            check()
        for changed in [dict(inherited=False),dict(sid="S-1-4-4-5"),dict(flags=3),dict(mask=0),dict(allow=False)]:
            with patch.dict(child,changed),self.assertRaises(PermissionError):
                check()
        with self.assertRaises(PermissionError):
            check(self.base/"inputs")
        with self.assertRaises(PermissionError):
            check(mask=4)
        with self.assertRaises(PermissionError):
            check(mask=2)
        with self.assertRaises(PermissionError):
            check(gate_mask=0)
        rows[work].append(dict(root,sid="S-1-4-1-2-3"))
        with self.assertRaises(PermissionError):
            check()

    def test_protected_single_right(self):
        import effective416 as eff
        paths=("program","inputs","owner")
        eff.check_protected(paths,lambda path,bit:False)
        for target in paths:
            for right in (2,4):
                with self.subTest(target=target,right=right),self.assertRaises(PermissionError):
                    eff.check_protected(paths,lambda path,bit:path==target and bit==right)
        with self.assertRaises(OSError):
            eff.check_protected(paths,lambda *_: (_ for _ in ()).throw(OSError("unknown")))

    def test_filtered_writer_access(self):
        import effective416 as eff
        env=dict(MULTICA_TOKEN="fixture",MULTICA_AGENT_ID="fixture",MULTICA_TASK_ID="fixture")
        with patch.dict(os.environ,env,clear=True):
            eff.writer_token(0,3,16)
            eff.writer_token(0,1,None)
            for args in [(1,2,4),(0,3,4),(0,3,20),(0,1,16),(0,3,0)]:
                with self.assertRaises(PermissionError):
                    eff.writer_token(*args)
            with patch.dict(os.environ,MULTICA_TASK_ENV_FILE="fixture"),self.assertRaises(PermissionError):
                eff.writer_token(0,3,16)
        with patch.dict(os.environ,{},clear=True),self.assertRaises(PermissionError):
            eff.writer_token(0,3,16)
        eff.protected_mask(0x1200a9)
        for right in (2,4,16,64,256,65536,262144,524288,0x40000000,0x10000000):
            with self.assertRaises(PermissionError):
                eff.protected_mask(0x1200a9|right)

    def test_command_uses_held_handle(self):
        import ctypes as c
        def respond(handle,kind,buf,size,used):
            self.assertEqual((handle,kind),(73,60))
            data=b"X\0"
            ptr=c.addressof(buf)+16
            c.memmove(ptr,data,len(data))
            c.c_ushort.from_buffer(buf).value=2
            c.c_ushort.from_buffer(buf,2).value=2
            c.c_void_p.from_buffer(buf,c.sizeof(c.c_void_p)).value=ptr
            used._obj.value=18
            return 0
        with patch.object(o.win,"api",return_value=respond):
            self.assertTrue(o.same_command(73,['X']))
            self.assertFalse(o.same_command(73,['Y']))
        for status in (0,-1):
            with patch.object(o.win,"api",return_value=lambda *args:status):
                self.assertFalse(o.same_command(73,['X']))

    def test_local_writer_only(self):
        from types import SimpleNamespace
        import test_inspect416 as matrix
        guard=h.b.guard
        cfg,record,_=matrix.fixture("recording.produce")
        parent,prior,_=matrix.fixture("recording.claim")
        actor=record["data"]["actor"]
        scope={k:actor[k] for k in ("workspace","project","agent","issue")}
        for row in (parent,prior["data"]["origin"]["config"]):
            row.update(scope)
        prior["data"].update(actor=actor,remaining=0)
        claim=guard.operation(parent["action"],parent["subjects"][0],scope["project"])
        for row in (parent,prior["data"]["origin"]["config"]):
            row.update(executions=[claim],candidate=h.b.digest([claim]))
        op=cfg["executions"][0]
        key=dict(execution=op,run=actor["task"],expires=int(h.b.qa.DEADLINE))
        spec=SimpleNamespace(origin=cfg,key=key,review=cfg["review_ref"],claim=parent["subjects"][0],
                             work=self.base/"work/0",binding=dict(request=dict(operation=op)))
        records={cfg["id"]:(cfg,record),parent["id"]:(parent,prior)}
        statuses={cfg["id"]:"eligible",parent["id"]:"writer_returned"}
        receipt=dict(task=actor["task"],scope=parent["id"],decision=parent["id"],action=parent["action"],
                     execution=claim,status="writer_returned",used=True,remaining=0,refs=[parent["review_ref"]["id"]])
        def query(args):
            if len(args)==2:
                return actor
            if len(args)==3:
                return [cfg,parent] if args[2]=="*" else [records[args[2]][0]]
            rule,snap=records[args[2]]
            if len(args)==4:
                self.assertEqual(args[3],"")
                return snap
            if len(args)==5:
                return receipt
            self.assertEqual(args[-1],"route_check")
            return dict(actor=dict(actor,specialist=actor["agent"]),scope=rule["id"],
                        execution=args[3],review=rule["review_ref"]["id"],review_sha=rule["review_ref"]["sha"],
                        status=statuses[rule["id"]],**{k:rule[k] for k in ("candidate","purpose","action")})
        def request(token,payload):
            return matrix.guard.authorize(payload,token)
        with patch.object(h,"S",scope),patch.object(matrix.guard.native,"allowed",return_value=True), \
             patch.object(matrix.guard.native,"query",query),patch.object(guard,"request",request), \
             patch.object(guard,"native_identity",return_value=(actor["task"],"offline")), \
             patch.dict(os.environ,MULTICA_AGENT_ID=actor["agent"]):
            self.assertEqual(h.lookup(spec),"eligible")
            retained=dict(claim=claim,job=str(uuid4()),run=str(uuid4()))
            spec.n=0
            key["job"]=retained["job"]
            with patch.object(h,"DEPLOYMENT","fixture"),patch.object(h.b.qa,"continuation",return_value=retained):
                with self.assertRaises(PermissionError):
                    h.lookup(spec)
                with patch.dict(receipt,task=retained["run"]):
                    self.assertEqual(h.lookup(spec),"eligible")
                    with patch.dict(retained,claim=str(uuid4())),self.assertRaises(PermissionError):
                        h.lookup(spec)
                    with patch.dict(retained,job=str(uuid4())),self.assertRaises(PermissionError):
                        h.lookup(spec)
            for obj,change in [(record["data"],dict(signals=[[1,str(uuid4()),[spec.review["id"]]]])),
                               (record["data"],dict(remaining=0)),(actor,dict(membership_generation="changed")),
                               (prior["data"],dict(intact=False)),(receipt,dict(used=False)),
                               (receipt,dict(refs=[])),(receipt,dict(task=str(uuid4()))),(statuses,{cfg["id"]:"pending"})]:
                with patch.dict(obj,change),self.assertRaises(PermissionError):
                    h.lookup(spec)
            for change in [dict(reasons=[]),dict(result="pending"),dict(reasons=["diagnostic_only","other"]),
                           dict(ticket=str(uuid4())),dict(source_revision=2),dict(signals=True),
                           dict(scope=parent["id"]),dict(version="bad")]:
                def altered(token,payload):
                    reply=request(token,payload)
                    if payload["mode"]=="inspect":
                        reply.update(change)
                    return reply
                with patch.object(guard,"request",altered),self.assertRaises(PermissionError):
                    h.lookup(spec)
            spec.work.mkdir()
            st.save(spec.work/"prepare",spec.binding)
            statuses[cfg["id"]]="pending"
            self.assertEqual(h.lookup(spec),"pending")
            st.save(spec.work/"consume",spec.binding)
            statuses[cfg["id"]]="committed"
            record["data"]["remaining"]=0
            self.assertEqual(h.lookup(spec),"committed")
            with patch.dict(record["data"]["proof"],valid=False),self.assertRaises(PermissionError):
                h.lookup(spec)
            with patch.object(spec,"versions",{}),self.assertRaises(PermissionError):
                h.lookup(spec)
            with patch.dict(record["data"],intact=False):
                self.assertEqual(h.lookup(spec,True),"committed")
            statuses[cfg["id"]]="writer_returned"
            self.assertEqual(h.lookup(spec),"writer_returned")
            self.assertFalse((spec.work/"launch").exists())

    def test_worker_exit_with_helpers(self):
        from unittest.mock import Mock
        observer = Mock()
        observer.terminal.return_value = {"total_processes":4}
        observer.kernel.sample.return_value = (7,0,0,4)
        self.assertEqual(o.checked_exit(observer,1,2,7),{"total_processes":4})
        for sample in [(7,0,1,4),(8,0,0,4),(7,1,0,4),(7,0,0,3),(7,0,0,1)]:
            observer.kernel.sample.return_value = sample
            with self.subTest(sample=sample),self.assertRaises(PermissionError):
                o.checked_exit(observer,1,2,7)

    def test_helper_limits(self):
        win = o.win
        writes = []
        def kernel(name,*types):
            if name=="CreateJobObjectW":
                return lambda *_:1
            if name=="SetInformationJobObject":
                def write(handle,kind,data,size):
                    writes.append(data._obj)
                    return True
                return write
            self.assertEqual(name,"QueryInformationJobObject")
            def read(handle,kind,data,size,length):
                win.c.memmove(data,win.R(writes[-1]),size)
                length._obj.value=size
                return True
            return read
        with patch.object(win,"kernel",kernel):
            job = win.PrivateJob(4096)
            job.allow_helpers()
        self.assertEqual([(i.flags,i.active,i.process_mem,i.job_mem) for i in writes],
                         [(0x2308,2,4096,4096),(0x2300,0,4096,4096)])

    def test_observer_command_path(self):
        installed=(CLIENT.parent/"monitor.py").read_text()
        self.assertIn("need(same_command(handle,cmd))",installed)
        self.assertNotIn("Get-CimInstance",installed)

    def test_rebuild_from_files(self):
        (self.base/"inputs/content.json").write_bytes(INPUT.read_bytes())
        b = h.b
        for name in ("QA-AUDIO-01.json","QA-AUDIO-01-acceptance-v1.json"):
            (self.base/"inputs"/("plan.json" if "acceptance" in name else "script.json")).write_bytes((INPUT.parent/name).read_bytes())
        cfg = dict(supervisor=str(uuid4()))
        grant = str(uuid4())
        directory = self.base/"inputs"/self.op
        directory.mkdir()
        slot = dict(turn_id="QA101",voice_version="Vivian",character_id="QA-A",
                    text_sha256=b.qa.ITEMS[0]["text_sha256"],contract_sha256=b.digest("fixture"))
        (directory/"contract").write_bytes(b.guard.canonical("fixture"))
        m = dict(scope="qa-only",script_sha256=b.qa.SCRIPT,episode_id=b.S["purpose"],
                 script_version="v1",slots=[slot])
        (directory/"manifest.json").write_bytes(b.guard.canonical(m))
        st.save(directory/"license.json",dict(issue=st.ISSUE,model=h.S["model"],preset="Vivian",
                local_only=True,fee=0,permitted=True,sha256=slot["contract_sha256"],expires=int(b.qa.DEADLINE)))
        subject = dict(workspace_id=b.S["workspace"],project_id=b.S["project"],issue_id=st.ISSUE,
                       grant_id=grant,resource="QA101")
        st.save(directory/"claim.json",subject)
        a = str(uuid4())
        scope = "native_"+a.replace("-","")
        st.save(directory/"origin.json",dict(**{k:b.S[k] for k in ("workspace","project","agent","issue")},
                action="recording.produce",purpose=b.S["purpose"], reviewer=b.S["reviewer"],
                independent=True,auto_bound=True,adapter="external_effect",id=scope,decision_id=scope,
                authorization_source=a,candidate=b.digest([self.op]),executions=[self.op],
                subjects=[subject],max_uses=1,valid_until="2027-01-02T14:10:00Z"))
        st.save(directory/"review.json",dict(reviewer=b.S["reviewer"],issue=st.ISSUE,decision="passed",
                subject_sha256=b.digest(subject),revision=1))
        req = dict(schema="fanren.audio-request/v1",action="first",operation=self.op,
                   turns=[dict(slot,variant="v1",prior_sha256=None)],script_sha256=b.qa.SCRIPT,
                   acceptance_sha256=b.qa.PLAN,manifest_sha256=b.digest(m))
        _,unit = b.material(dict(request=req,scope=b.S,action="recording.produce",direction="自然提议"))
        st.save(directory/"ticket.json",dict(slot=0,manifest_sha256=b.digest(m),issue=st.ISSUE,
                agent=b.S["agent"],supervisor=cfg["supervisor"],grant=grant,params_sha256=b.digest(unit),
                run=str(uuid4()),job=str(uuid4()),expires=int(b.qa.DEADLINE)))
        s = h.load(self.op,cfg)
        self.assertEqual(s.binding["request"],req)
        with self.assertRaises(PermissionError):
            h.lookup(s)
        (directory/"contract").write_bytes(b"changed")
        with self.assertRaises(PermissionError):
            h.load(self.op,cfg)


if __name__=="__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
