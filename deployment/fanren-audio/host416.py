"""Managed audio reader and controlled Win launcher, no credential delegation."""
import json
import os
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import time
import threading

import qa416 as b
import state416 as st

if b.SELECTION:
    st.bind(b.HERE.parent)
HOME = st.HOME or b.HERE.parent/"unbound"
ROOT = HOME/"work"
OWNER = ROOT/"monitor"
S = b.S
need = st.need
DEPLOYMENT = None  # pin of operator-managed installation manifest


def installation(role):
    need(os.name == "nt" and DEPLOYMENT and b.HERE == st.BASE/"program")
    cfg = st.read(st.BASE/"release.json",DEPLOYMENT)
    b.checked(b.HERE/"effective416.py",b.qa.digest(cfg["pins"]["effective416.py"]))
    principals=st.read(st.BASE/"principals.json",b.qa.digest(cfg["pins"]["principals.json"]))
    need(role=="writer" and set(principals)=={"writer"})
    need(cfg["workspace"]==S["workspace"] and cfg["project"]==S["project"] and cfg["supervisor"] not in (S["agent"],S["reviewer"]))
    b.qa.identifier(cfg["supervisor"])
    for name in ("cert.pem","endpoint.json","guard_writer.py","managed_voice.py","job_observer.py",
                 "qa_contract.py","state416.py","trusted_take.py","acl416.ps1","runtime_local.py","quant_factory.py"):
        b.checked(b.HERE/name,b.qa.digest(cfg["pins"][name]))
    need(Path(cfg["launcher"])==b.INT4)
    for name in ("interpreter","launcher","bridge_python"):
        b.checked(Path(cfg[name]),b.qa.digest(cfg["pins"][name]))
    if role=="writer" and sys.argv[1:]==["_worker"] and Path(sys.argv[0]).resolve()==b.HERE/"qa416.py":
        # The parent already verified the DACL. Check the actual worker token.
        import effective416
        effective416.writer(st.BASE, HOME)
    else:
        st.acl(role)
    st.verify(HOME)
    return cfg


def load(op, cfg,*,evidence=False):
    """Build from protected material, never a request argument or caller's receipt."""
    folder = st.plain(HOME/"inputs"/(("ready-" if DEPLOYMENT else "")+b.qa.identifier(op)))
    ticket = st.read(folder/"ticket.json")
    native = st.read(folder/"origin.json")
    review = st.read(folder/"review.json")
    claim = st.read(folder/"claim.json")
    n = ticket["slot"]
    need(type(n) is int and 0 <= n < len(b.qa.ITEMS))
    item = st.read(HOME/"inputs"/"content.json",b.INPUT)["items"][n]["input"]
    script = st.read(HOME/"inputs"/"script.json",b.qa.SCRIPT)
    plan = st.read(HOME/"inputs"/"plan.json",b.qa.PLAN)
    source, = [t for t in script["turns"] if t["id"]==item["turn"]]
    need(script["episode_id"]==b.qa.PROFILE["episode"] and script["script_version"]==b.qa.PROFILE["version"]
         and script["production_authorized"] is False and plan["execution_permitted"] is False
         and source["text"]==item["text"] and source["character_id"]==item["character_id"]
         and all(item[k]==v for k,v in plan["items"][n].items()))
    row = st.read(folder/"license.json")
    contract = folder/"contract"
    manifest = folder/"manifest.json"
    need(row["issue"]==st.ISSUE and row["preset"]==item["preset_candidate"]
         and row["model"]==S["model"] and row["local_only"] is True
         and row["fee"]==0 and row["permitted"] is True)
    b.checked(contract,b.qa.digest(row["sha256"]))
    m = st.read(manifest,b.qa.digest(ticket["manifest_sha256"]))
    need(m["scope"]==b.qa.PROFILE["usage"] and m["script_sha256"]==b.qa.SCRIPT and m["episode_id"]==b.qa.PROFILE["episode"]
         and m["script_version"]==b.qa.PROFILE["version"])
    slot, = [r for r in m["slots"] if r["turn_id"]==item["turn"]]
    need(slot["contract_sha256"]==row["sha256"] and slot["voice_version"]==item["preset_candidate"]
         and slot["character_id"]==item["character_id"] and slot["text_sha256"]==item["text_sha256"])
    prior = None
    j = b.qa.ITEMS[n]["prior"]
    if j is not None:
        prior = st.accepted(HOME,j,evidence=evidence)["wav_sha256"]
        need(slot["sha256"]==prior and slot["stage"]=="adopted")
        b.checked(ROOT/str(j)/item["turn"]/(item["turn"]+".wav"),prior)
    else:
        need(not slot.get("artifact") and not slot.get("sha256"))
    turn = dict(turn_id=item["turn"],character_id=item["character_id"],text_sha256=item["text_sha256"],
                voice_version=item["preset_candidate"],contract_sha256=row["sha256"],
                prior_sha256=prior,variant=item["variant"])
    req = dict(schema="fanren.audio-request/v1",action=item["command"],operation=op,
               turns=[turn],script_sha256=b.qa.SCRIPT,acceptance_sha256=b.qa.PLAN,
               manifest_sha256=ticket["manifest_sha256"])
    binding = dict(scope=S,request=req,action=item["action"],direction=item["direction"])
    _, unit = b.material(binding)
    need(b.digest(unit)==ticket["params_sha256"] and ticket["issue"]==st.ISSUE
         and ticket["agent"]==S["agent"] and ticket["supervisor"]==cfg["supervisor"])
    need(native["action"]==item["action"] and native["purpose"]==S["purpose"]
         and native["reviewer"]==S["reviewer"] and native["independent"] is True
         and native["auto_bound"] is True and native["adapter"]=="external_effect"
         and native["id"]==native["decision_id"]=="native_"+b.qa.identifier(native["authorization_source"]).replace("-","")
         and native["candidate"]==b.digest([op]) and native["executions"]==[op]
         and native["max_uses"]==1 and all(native[k]==S[k] for k in ("issue","workspace","project","agent")))
    subject, = native["subjects"]
    need(subject["resource"]==item["turn"] and subject["grant_id"]==ticket["grant"]
         and claim["resource"]==item["turn"] and claim["grant_id"]==ticket["grant"]
         and all(claim[k+"_id"]==subject[k+"_id"]==S[k] for k in ("workspace","project","issue")))
    need(review["reviewer"]==S["reviewer"] and review["issue"]==st.ISSUE and review["decision"]=="passed"
         and review["subject_sha256"]==b.digest(subject) and review["revision"]==1)
    if DEPLOYMENT:
        ref={k:review[k] for k in ("id","sha","revision")}
        need(native.get("review_ref",ref)==ref)
        native=dict(native,review_ref=ref)
        version=b.digest(dict(voice=unit,model=S["model"],source=b.qa.SCRIPT,
                              freeze=b.qa.PLAN,authority=claim["version"]))
        need(subject==dict(claim,version=version))
    end = datetime.fromisoformat(native["valid_until"])
    need(end.tzinfo is not None and type(ticket["expires"]) is int and type(row["expires"]) is int)
    expires = min(int(end.timestamp()),ticket["expires"],
                  row["expires"],int(b.qa.DEADLINE))
    run = ticket["run"] if not DEPLOYMENT else active_run(ticket,claim,op)
    key = dict(execution=op,run=b.qa.identifier(run),job=b.qa.identifier(ticket["job"]),
               supervisor=cfg["supervisor"],expires=expires,subject_sha256=b.digest(subject))
    expected = dict(binding, **{k:v for k,v in key.items() if k!="execution"})
    spec = Assignment(n,key,expected,native,review,claim,contract,manifest,unit)
    return spec


def active_run(ticket,claim,op):
    # Retain the original claim identity across an explicitly approved continuation.
    need("run" not in ticket)
    mark = ROOT/f"{ticket['slot']}.claim"
    run = os.environ.get("MULTICA_TASK_ID")
    if mark.exists():
        item = st.read(mark)
        key = item["identity"]
        need(item["subject"]==claim and key["execution"]==op and key["job"]==ticket["job"])
        need(item["claim"]==b.guard.operation("recording.claim",claim,S["project"]))
        if DEPLOYMENT and (record:=b.qa.continuation(ticket["slot"],op)):
            need(key["run"]==record["run"] and key["job"]==record["job"] and item["claim"]==record["claim"])
            need(run and run not in (key["run"],record["prior_run"]) and os.environ.get("MULTICA_AGENT_ID")==S["agent"])
            if (ROOT/"resume.run").exists():
                need(st.read(ROOT/"resume.run")==run)
            return run
        need(run is None or key["run"]==run)
        return key["run"]
    need(run and os.environ.get("MULTICA_AGENT_ID")==S["agent"])
    return run


class Assignment:
    def __init__(self,n,key,binding,origin,review,claim,contract,manifest,unit):
        self.n,self.key,self.binding,self.origin,self.review = n,key,binding,origin,review
        self.claim,self.contract,self.manifest,self.unit = claim,contract,manifest,unit
        self.work,self.owner = ROOT/str(n),OWNER/str(n)


def veto(spec,token,actor,rule,status):
    # Diagnostic only. No affirmative result or capability is returned.
    spent=status in ("committed","writer_returned")
    need(status in ("eligible","pending") or spent)
    answer=b.guard.request(token,dict(task=actor["task"],scope=rule["id"],mode="inspect"))
    expect=["diagnostic_only"]+(["quota_exhausted"] if spent else [])
    need(answer["mode"]=="inspect" and answer["result"]=="blocked" and answer["reasons"]==expect
         and answer["blocking"]==[] and type(answer["signals"]) is int and answer["signals"]==0
         and answer["ticket"] is None and answer["references"] is None and answer["execution"] is None
         and answer["retryable"] is False and answer["authority"]=="multica"
         and type(answer["remaining"]) is int and answer["remaining"]==int(not spent)
         and type(answer["source_revision"]) is int and answer["source_revision"]>0
         and answer["scope"]==answer["decision"]==rule["id"]==rule["decision_id"]
         and all(answer[k]==rule[k] for k in ("action","purpose","candidate","policy","level"))
         and all(answer["actor"][k]==actor[k] for k in ("workspace","project","issue","agent","task"))
         and answer["actor"]["visibility"]=="workspace")
    b.qa.identifier(answer["actor"]["user"])
    if rule["action"]!="recording.claim":
        need(answer["source_revision"]==rule["answer_revision"])
    version=b.qa.digest(answer["version"])
    versions=vars(spec).setdefault("versions",{})
    stamp=(rule["id"],version,answer["source_revision"],b.digest(rule["review_ref"]))
    need(versions.setdefault(rule["action"],stamp)==stamp)


def route_for(actor,token,rule,op):
    ref=rule["review_ref"]
    need(rule["executions"]==[op] and type(rule["max_uses"]) is int and rule["max_uses"]==1 and rule["candidate"]==b.digest([op])
         and rule["decision_id"]==rule["id"] and rule["id"].startswith("native_")
         and len(rule["id"])==39 and ref["revision"]==1)
    need(all(ch in "0123456789abcdef" for ch in rule["id"][7:]))
    b.qa.identifier(ref["id"])
    b.qa.digest(ref["sha"])
    route=b.guard.request(token,dict(mode="route_check",task=actor["task"],scope=rule["id"],execution=op))
    need(route["execution"]==op and route["scope"]==rule["id"]
         and all(route[k]==rule[k] for k in ("action","candidate","purpose"))
         and all(route["actor"][k]==actor[k] for k in ("workspace","project","issue","agent","task"))
         and route["actor"]["specialist"]==S["agent"] and route["review"]==ref["id"]
         and route["review_sha"]==ref["sha"])
    return route["status"]


def confirm_claim(spec,evidence=False):
    # Read only. Job.parent independently repeats the same-Run check on dispatch.
    action = "recording.claim"
    actor,token,rules = b.guard.resolve(action)
    need(actor["task"]==spec.key["run"] and all(actor[k]==S[k] for k in ("workspace","project","issue","agent")))
    op = b.guard.operation(action,spec.claim,S["project"])
    rule, = [r for r in rules if op in r["executions"] and r["action"]==action
             and r["adapter"]=="external_effect" and r["id"].startswith("native_")
             and all(r[k]==S[k] for k in ("workspace","project","issue","agent"))]
    if not evidence:
        status=route_for(actor,token,rule,op)
        need(status=="writer_returned")
        veto(spec,token,actor,rule,status)
    receipt = b.guard.request(token,dict(mode="receipt",scope=rule["id"],execution=op,task=actor["task"]))
    if not evidence:
        need(receipt["refs"]==[rule["review_ref"]["id"]] and receipt["remaining"]==0)
    expected=actor["task"]
    if DEPLOYMENT and (record:=b.qa.continuation(spec.n,spec.key["execution"])):
        need(op==record["claim"] and spec.key["job"]==record["job"] and expected!=record["run"])
        expected=record["run"]
    need(receipt["task"]==expected and receipt["scope"]==rule["id"]
         and receipt["decision"]==rule["decision_id"] and receipt["action"]==action
         and receipt["execution"]==op and receipt["status"]=="writer_returned" and b.used(receipt["used"]))

    return b.guard.__dict__,actor


def continue_pending(record):
    cfg=installation("writer")
    spec=load(record["operation"],cfg)
    need(spec.n==0 and spec.key["job"]==record["job"] and not spec.work.exists())
    need(not any((ROOT/name).exists() for name in ("resume.run","resume.dispatch",record["operation"]+".stop")))
    need(not any(OWNER.iterdir()))
    with st.closing(st.database(HOME)) as db:
        raw = b.qa.pending(db,record,{k:spec.binding[k] for k in ("scope","request","direction","action")})
        need(spec.binding==dict(b.qa.original(raw,record),run=spec.key["run"]))
    need(lookup(spec)=="eligible")
    return spec


def lookup(spec, evidence=False):
    rule = spec.origin
    try:
        actor,token,rules = b.guard.resolve(rule["action"])
    except (TypeError,ValueError,KeyError) as exc:
        raise PermissionError("native identity unavailable") from exc
    key = spec.key
    need(actor["task"]==key["run"] and all(actor[k]==S[k] for k in ("workspace","project","agent","issue")))
    current, = [r for r in rules if key["execution"] in r["executions"]]
    for k in ("id","action","level","executions","adapter","candidate","policy","decision_id",
              "agent","workspace","project","issue","purpose","max_uses"):
        need(current[k]==rule[k])
    need(current["review_ref"]=={k:spec.review[k] for k in ("id","sha","revision")})
    need(b.guard.operation(rule["action"],rule["subjects"][0],S["project"])==key["execution"])
    need(rule["id"]=="native_"+b.qa.identifier(rule["authorization_source"]).replace("-",""))
    status=route_for(actor,token,current,key["execution"])
    if not evidence:
        need(time.time()<key["expires"] and not (HOME/"inputs"/"REVOKED").exists())
        # Only this live assignment may observe its own transition to spent.
        # A new snapshot must begin eligible, never resume a consumed operation.
        prepared=(spec.work/"prepare").exists()
        consumed=(spec.work/"consume").exists()
        if prepared or consumed:
            need(rule["action"] in getattr(spec,"versions",{}) and prepared
                 and st.read(spec.work/"prepare")==spec.binding)
        if consumed:
            need(st.read(spec.work/"consume")==spec.binding and status in ("committed","writer_returned"))
        else:
            need(status==("pending" if prepared else "eligible"))
        veto(spec,token,actor,rule,status)
        confirm_claim(spec)
        need(time.time()<key["expires"])
    return status


def wait(path, check, seconds=20):
    until = time.monotonic()+seconds
    while not path.exists():
        check()
        need(time.monotonic()<until)
        time.sleep(.05)
    return st.read(path)


def await_monitor(spec):
    deadline=time.monotonic()+25
    while time.monotonic()<deadline:
        b.qa.current()
        if (OWNER/"live").exists() and st.read(OWNER/"live")["identity"]==spec.key:
            st.alive(OWNER/"live",spec.key)
            return
        time.sleep(.1)
    raise TimeoutError("watch not available")


class WriterMonitor:
    def __init__(self,spec):
        self.spec=spec
        self.closed=threading.Event()
        self.last=time.monotonic()
        self.failed=False

    def poll(self):
        try:
            b.qa.current()
            with b.exclusive(ROOT):
                lookup(self.spec)
            self.last=time.monotonic()
        except Exception:
            self.failed=True
            st.once(ROOT/(self.spec.key["execution"]+".stop"),self.spec.key)

    def run(self):
        while not self.closed.wait(1):
            self.poll()
            if self.failed:
                return

    def check(self):
        need(not self.failed and time.monotonic()-self.last<15)


class Host:
    root = ROOT

    def __init__(self,cfg):
        self.cfg = cfg

    def snapshot(self,op,evidence):
        s = self.spec = load(op,self.cfg,evidence=evidence)
        k = s.key
        if not evidence:
            b.qa.current()
            need(b.SELECTION["operation"]==op and b.SELECTION["slot"]==s.n)
        lookup(s,evidence)
        if evidence:
            confirm_claim(s,True)
        if not evidence:
            for i in range(s.n):
                st.accepted(HOME,i)
            if b.qa.continuation(s.n,op):
                need(st.read(ROOT/"resume.run")==k["run"] and (ROOT/"resume.dispatch").read_text()==k["run"])
            await_monitor(s)
            self.live(k)
        t = dict(workspace_id=S["workspace"],project_id=S["project"],issue_id=S["issue"],
                 grant_id=s.claim["grant_id"],run_id=k["run"],job_id=k["job"],execution_permitted=True)
        return dict(**k,issue=S["issue"],ticket=t,claim=s.claim,request=s.binding["request"],
                    approved=True,independent_pass=True,supervised=True,licensed=True,reviewer=S["reviewer"],
                    actor=S["agent"],params=s.unit,contract=s.contract,manifest=s.manifest)

    def live(self,key):
        b.qa.current()
        need(key==self.spec.key and time.time()<key["expires"] and not (OWNER/"STOP").exists()
             and not (ROOT/"STOP").exists() and not (HOME/"inputs"/"REVOKED").exists())
        st.alive(OWNER/"live",key)
        return True

    def current(self,key):
        self.live(key)
        lookup(self.spec)
        return self.live(key)

    def available(self,key):
        return self.live(key) and lookup(self.spec)=="eligible" and not self.spec.work.exists()

    def confirm_parent(self,key):
        need(self.live(key))
        return confirm_claim(self.spec)

    def acknowledged(self,prior):
        ack = st.accepted(HOME,b.qa.parse(prior["binding"]["request"]))
        return ack["final"]==b.digest(prior)

    def arm(self,key,cmd,observer):
        need(cmd==[self.cfg["launcher"],"-I","-B",str(b.HERE/"qa416.py"),"_worker"])
        need(self.current(key) and st.read(self.spec.work/"launch")==self.spec.binding)
        self.cmd = cmd
        return True

    def worker_binding(self):
        key = st.read(OWNER/"live")["identity"]
        s = self.spec = load(key["execution"],self.cfg)
        self.live(key)
        st.save(s.work/"child",dict(pid=os.getpid(),identity=key))
        wait(s.owner/"admit",lambda:self.live(key))
        need(self.admitted(key))
        return s.binding

    def admitted(self,key):
        return self.live(key) and st.read(self.spec.owner/"admit")==dict(identity=key,pid=os.getpid())

    def terminal(self,key):
        need(key==self.spec.key)
        return wait(self.spec.owner/"terminal",lambda:self.live(key))

    def stop_and_reconcile(self,op):
        if op and hasattr(self,"spec"):
            st.once(self.spec.work.parent/(op+".stop"),self.spec.key)
            reconcile(self.spec)

    def supervise(self,cmd,env,cwd,output,dirs,nvml,wall,limit,stop,label):
        import _winapi
        import trusted_take as win
        s = self.spec
        need(cmd==self.cmd and cwd==b.HERE and output==s.work/s.unit["source_slot"]["id"]
             and dirs==[output] and stop==output/"stop.txt" and wall==b.voice.WALL_SECONDS
             and limit==b.voice.PRIVATE_LIMIT and label=="qwen")
        self.current(s.key)
        # Share the existing console. CREATE_NO_WINDOW adds conhost to this private Job.
        st.acl("writer")
        process,thread,pid,tid = _winapi.CreateProcess(cmd[0],subprocess.list2cmdline(cmd),
            None,None,False,0x00000004,env,str(cwd),subprocess.STARTUPINFO())
        resumed = False
        monitor=WriterMonitor(s)
        try:
            poll=threading.Thread(target=monitor.run,daemon=True)
            poll.start()
            stage = dict(identity=s.key,pid=pid,thread=tid,parent=os.getpid(),
                         created=win.inspect_process(process)["created"],cmd=cmd)
            st.save(s.work/"suspended",stage)
            need(wait(s.owner/"permit",lambda:self.live(s.key))==stage)
            self.current(s.key)
            need(win.kernel("ResumeThread",win.D,win.H)(thread)==1)
            resumed = True
            deadline = time.monotonic()+wall
            count = 0
            while True:
                start = time.monotonic()
                self.live(s.key)
                monitor.check()
                sample = self.controls.observe(nvml,watch_dirs=(output,))
                count += 1
                need(not self.controls.resource_stop_reasons(sample) and not stop.exists()
                     and time.monotonic()<deadline)
                done = _winapi.WaitForSingleObject(process,80)
                need(time.monotonic()-start<.25)
                if done==0:
                    break
                need(done==258)
            monitor.closed.set()
            poll.join(15)
            need(not poll.is_alive())
            monitor.check()
            terminal = wait(s.owner/"exit",lambda:self.live(s.key))
            return dict(terminal,samples=count)
        finally:
            monitor.closed.set()
            try:
                if not resumed:
                    _winapi.TerminateProcess(process,1)
            finally:
                _winapi.CloseHandle(thread)
                _winapi.CloseHandle(process)


def reconcile(spec):
    # Original Run and scope only. No prepare, consume, new claim or unlock.
    key = spec.key
    actor,token,rules = b.guard.resolve(spec.origin["action"])
    need(actor["task"]==key["run"] and all(actor[k]==S[k] for k in ("workspace","project","issue","agent")))
    rule, = [r for r in rules if r["executions"]==[key["execution"]] and r["id"]==spec.origin["id"]]
    row = b.guard.request(token,dict(mode="receipt",scope=rule["id"],execution=key["execution"],task=key["run"]))
    need(row["task"]==key["run"] and row["execution"]==key["execution"] and row["scope"]==rule["id"]
         and row["action"]==rule["action"] and row["decision"]==rule["decision_id"])
    record = dict(identity=key,status=row["status"],used=row.get("used"),retry=False)
    st.once(ROOT/(key["execution"]+"."+b.digest(record)+".receipt"),record)
    return record


def connect():
    return Host(installation("writer"))
