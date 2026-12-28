"""In-process Windows Job monitor for the installed audio tool. No service account."""
from contextlib import closing
from hashlib import sha256
import os
import subprocess
import threading
import time

import host416 as h
import state416 as st
import trusted_take as win
from state416 import need, read, save
from host416 import HOME, ROOT, OWNER, b


def checked_exit(observer,job,worker,pid):
    # Helpers can exit before the worker. Reconcile both samples of the same Job.
    actual,code,active,total = observer.kernel.sample(job,worker)
    try:
        need((actual,code,active)==(pid,0,0) and total>=2)
        result = observer.terminal()
        need(result["total_processes"]==total)
    except Exception as exc:
        # Preserve only kernel counters. No PID, path, request or exception text.
        exc.exit_sample = dict(same_worker=actual==pid, exit_code=code, active=active, total=total)
        raise
    return result


def same_command(h,argv):
 from ctypes import wintypes as wt
 import ctypes as c
 class U(c.Structure):
  _fields_=[('length',wt.USHORT),('maximum',wt.USHORT),('pointer',c.c_void_p)]
 buf=c.create_string_buffer(65536)
 used=wt.ULONG()
 query=win.api('ntdll','NtQueryInformationProcess',c.c_long,wt.HANDLE,wt.ULONG,c.c_void_p,wt.ULONG,c.POINTER(wt.ULONG))
 code=query(h,60,buf,len(buf),c.byref(used))
 if code != 0:
  return False
 u=U.from_buffer(buf)
 start=c.addressof(buf)
 if not (c.sizeof(U)<=used.value<=len(buf) and u.pointer and start+c.sizeof(U)<=u.pointer<=start+used.value-u.length and 0<u.length<=u.maximum and u.length%2==0):return False
 return c.string_at(u.pointer,u.length).decode('utf-16-le')==subprocess.list2cmdline(argv)

def observe_attempt(spec):
    with closing(st.database(HOME)) as db:
        return db.execute("SELECT operation,binding,wav,receipt FROM attempts WHERE slot=?",
                          (spec.n,)).fetchone()


def check_live(s):
    need(all(s.key.get(k) for k in ("execution","job","run","supervisor","subject_sha256")))
    need(s.key["supervisor"]!=h.S["agent"])
    b.qa.current()
    need(time.time()<s.key["expires"] and not any(p.exists() for p in
         (OWNER/"STOP", ROOT/"STOP", HOME/"inputs"/"REVOKED",ROOT/(s.key["execution"]+".stop"))))


def audit(s):
    result = dict(identity=s.key,retry=False,status="UNKNOWN")
    if (s.owner/"terminal").is_file():
        terminal=read(s.owner/"terminal")
        need(terminal["identity"]==s.key and terminal["processes_after"]==0)
        result["terminal"]=terminal
    st.once(OWNER/(s.key["execution"]+"."+b.digest(result)+".audit"),result)
    return result


def evidence(s,out,pin):
    need(sha256(st.plain(out/"request.json").read_bytes()).hexdigest()==pin)
    run = read(out/"run.json")
    need(run["run_id"]==s.key["run"] and run["request_sha256"]==pin
         and run["mutex"]["released"] is True and run["mutex"]["closed"] is True)
    start,end,wave = [read(out/(name+".json")) for name in ("generate-begin","generate-return","wave")]
    need(all(x["api_action"]==run["api_action"] for x in (start,end,wave))
         and start["phrase_slots"]==[s.unit["source_slot"]]
         and all(type(x) is int and x==1 for x in (start["count"],end["count"],end["waveform_count"]))
         and end["sample_rate"]==b.voice.RATE and wave["readback"]=="exact_pcm"
         and read(s.work/"prepare")==read(s.work/"consume")==s.binding)
    pcm = b.voice.wave_info(st, out/(out.name+".wav"))
    need(all(wave[k]==v for k,v in pcm.items()))
    return dict(run=b.json.dumps(run),wav_sha256=pcm["sha256"])


class Monitor:
    def __init__(self,cfg,s):
        self.cfg,self.s = cfg,s
        self.job = None
        self.deadline = time.monotonic()+60
        self.next_pulse = 0
        self.parent = None


    def check(self):
        check_live(self.s)
        need(time.monotonic()<self.deadline)
        if self.parent:
            need(win.kernel("WaitForSingleObject",win.D,win.H,win.D)(self.parent,0)==258)
        if time.monotonic()>=self.next_pulse:
            st.pulse(OWNER/"live",self.s.key,time.monotonic()+3)
            self.next_pulse = time.monotonic()+1

    def until(self,fn):
        while True:
            self.check()
            value = fn()
            if value:
                return value
            time.sleep(.05)

    def attach(self,stage):
        s = self.s
        cmd = [self.cfg["launcher"],"-I","-B",str(b.HERE/"qa416.py"),"_worker"]
        need(stage["identity"]==s.key and stage["cmd"]==cmd)
        self.job = j = win.PrivateJob(b.voice.PRIVATE_LIMIT)
        self.parent = j.open(stage["parent"])
        parent = win.inspect_process(self.parent)
        handle = j.open(stage["pid"],launcher=True)
        info = win.inspect_process(handle)
        need(info["image"]==cmd[0] and info["created"]==stage["created"]
             and info["parent"]==parent["pid"] and info["session"]==parent["session"]
             and parent["image"]==self.cfg["bridge_python"] and parent["created"]<=info["created"])
        # Check the actual suspended process command while its handle is held.
        need(same_command(handle,cmd))
        # Query the exact primary thread while retaining its process handle.
        th = win.checked(win.kernel("OpenThread",win.H,win.D,win.B,win.D)(0x0840,False,stage["thread"]))
        j.handles.append(th)
        need(win.kernel("GetProcessIdOfThread",win.D,win.H)(th)==info["pid"])
        count = win.D()
        query = win.api("ntdll","NtQueryInformationThread",win.c.c_long,win.H,win.D,win.P,win.D,win.P)
        need(query(th,35,win.R(count),win.c.sizeof(count),None)==0 and count.value==1)
        j.assign(handle)
        out = s.work/s.unit["source_slot"]["id"]
        raw = st.plain(out/"request.json").read_bytes()
        req = b.json.loads(raw)
        need(req["run_id"]==s.key["run"] and req["model_revision"]==h.S["model"]
             and req["method"]=="generate_custom_voice" and req["max_generation_calls"]==1
             and req["issue_id"]==st.ISSUE and req["output"]==str(out/(out.name+".wav"))
             and all(req[k]==v for k,v in s.unit.items()) and read(s.work/"launch")==s.binding)
        self.observer = b.observe(s.key,(j.job,handle),info["pid"],
            lambda key:evidence(s,out,sha256(raw).hexdigest()))
        need(query(th,35,win.R(count),win.c.sizeof(count),None)==0 and count.value==1)
        self.check()
        self.deadline = time.monotonic()+b.voice.WALL_SECONDS
        save(s.owner/"permit",stage)
        child = self.until(lambda:(s.work/"child").exists() and read(s.work/"child"))
        need(child["identity"]==s.key)
        self.worker = j.open(child["pid"])
        actual = win.inspect_process(self.worker)
        need(actual["parent"]==info["pid"] and actual["session"]==info["session"]
             and actual["image"]==self.cfg["interpreter"] and actual["created"]>=info["created"]
             and self.observer.kernel.sample(j.job,self.worker)==(child["pid"],None,2,2))
        self.check()
        j.allow_helpers()
        save(s.owner/"admit",child)
        wait = win.kernel("WaitForSingleObject",win.D,win.H,win.D)
        self.until(lambda:wait(handle,0)==0)
        result = checked_exit(self.observer,j.job,self.worker,child["pid"])
        result.update(command=cmd,label="qwen",time_limit_seconds=b.voice.WALL_SECONDS,
                      requested_private_limit=b.voice.PRIVATE_LIMIT,limit_readback=j.limits,
                      stop_reason=None,observation_failures=[],suspended_before_job_assignment=True)
        save(s.owner/"exit",result)
        self.until(lambda:(out/"run.json").exists())
        proof = self.observer(s.key,"start")
        proof.pop("run")
        proof.update(calls=1,exit=0,request_sha256=b.digest(s.binding))
        self.check()
        save(s.owner/"terminal",proof)
        self.parent = None
        return proof

    def run(self):
        s = self.s
        s.owner.mkdir()
        self.until(lambda:observe_attempt(s))
        st.reserve(HOME,s.n,s.key)
        self.deadline = time.monotonic()+180
        self.until(lambda:(s.work/"suspended").exists())
        proof = self.attach(read(s.work/"suspended"))
        # Keep the heartbeat until the writer stores its original receipt.
        # Only Guard and the reviewer can establish the actual outcome.
        self.deadline = time.monotonic()+60
        row = self.until(lambda:(r:=observe_attempt(s)) and r[2] and r)
        need(row[0]==s.key["execution"] and row[2]==proof["wav_sha256"])
        self.check()
        st.once(OWNER/f"{s.n}.process",dict(identity=s.key,execution=row[0],
                wav_sha256=proof["wav_sha256"],processes_after=0,business_accepted=False))

    def execute(self):
        # Hard stop even if kernel/ACL/IPC calls stall. KILL_ON_JOB_CLOSE holds
        # independently of the writer. A durable intent precludes a new launch.
        def timeout():
            try:
                st.once(OWNER/"STOP",dict(issue=st.ISSUE))
            finally:
                os._exit(75)
        timer = threading.Timer(490,timeout)
        timer.daemon = True
        timer.start()
        try:
            self.check()
            self.run()
        except BaseException:
            try:
                if self.job:
                    self.job.close()
                    self.job = None
            finally:
                st.seal(HOME,self.s.key)
                audit(self.s)
            raise
        finally:
            if self.job:
                self.job.close()

            timer.cancel()



def diagnostic(exc):
    trace = exc.__traceback__
    stages = []
    while trace:
        if trace.tb_frame.f_code.co_filename == __file__:
            stages.append(trace.tb_frame.f_code.co_name+"@"+str(trace.tb_lineno))
        trace = trace.tb_next
    detail = dict(stages=stages[-5:])
    if hasattr(exc, "exit_sample"):
        detail.update(exc.exit_sample)
    if type(getattr(exc, "winerror", None)) is int:
        detail["winerror"] = exc.winerror
    return detail


def run(spec, invoke):
    # One monitor per station invocation. A closed Job terminates all its children.
    instance = Monitor(h.installation("writer"), spec)
    errors = []
    def supervise():
        try:
            instance.execute()
        except BaseException as exc:
            errors.append(exc)
    thread = threading.Thread(target=supervise, name="audio-job")
    thread.start()
    try:
        h.await_monitor(spec)
        result = invoke()
    except BaseException as primary:
        # A client failure requests the stop. The resulting monitor veto must
        # not replace that exception. Keep independent supervisor failures too.
        try:
            st.once(ROOT/(spec.key["execution"]+".stop"),spec.key)
        except BaseException as stop_error:
            primary.stop_error = type(stop_error).__name__
        finally:
            thread.join()
        if errors:
            primary.monitor_error = type(errors[0]).__name__
            primary.monitor_detail = diagnostic(errors[0])
        raise
    thread.join()
    if errors:
        errors[0].monitor_detail = diagnostic(errors[0])
        raise errors[0]
    return result
