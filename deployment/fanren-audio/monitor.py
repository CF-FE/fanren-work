"""In-process Windows Job monitor for the installed audio tool. No service account."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import os
import subprocess
import threading
import time

import state416 as st
import trusted_take as win
from state416 import need, read, save
import qa416 as b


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


@contextmanager
def execution(host):
    # The bridge owns both the original handles and the terminal. A client
    # disconnect cannot keep this context waiting for a database write.
    spec = host.spec
    host.live(spec.key)
    spec.owner.mkdir()
    st.reserve(host.root.parent, spec.n, spec.key)
    with ExitStack() as stack:
        host.stack = stack
        yield
        proof = host.observer(spec.key, "start")
        proof.pop("run")
        proof.update(calls=1, exit=0, request_sha256=b.digest(spec.binding))
        host.live(spec.key)
        save(spec.owner/"terminal", proof)


def hard_stop():
    # Never wait for disk or Guard here. Process exit closes the sole Job
    # handle. The committed attempt and intent remain fenced.
    os._exit(75)


def supervise(host, *args):
    try:
        return launch(host, *args)
    except BaseException:
        # Revoke the Job before unwinding the GPU mutex or library cleanup.
        host.stack.close()
        raise


def launch(host, poller, cmd, env, cwd, out, nvml, wall, limit, stop, label):
    import _winapi
    s, stack = host.spec, host.stack
    raw = st.plain(out/"request.json").read_bytes()
    req = b.json.loads(raw)
    need(req["run_id"]==s.key["run"] and req["model_revision"]==b.S["model"]
         and req["method"]=="generate_custom_voice" and req["max_generation_calls"]==1
         and req["issue_id"]==st.ISSUE and req["output"]==str(out/(out.name+".wav"))
         and all(req[k]==v for k,v in s.unit.items()) and read(s.work/"launch")==s.binding)
    job = win.PrivateJob(limit)
    stack.callback(job.close)
    # Create exactly this command, retain the returned handles and assign
    # before resume. No PID-based launcher reopen or file permit exchange.
    process, thread, pid, _ = _winapi.CreateProcess(
        cmd[0], subprocess.list2cmdline(cmd), None, None, False, 4,
        env, str(cwd), subprocess.STARTUPINFO())
    stack.callback(_winapi.CloseHandle, process)
    stack.callback(_winapi.CloseHandle, thread)
    try:
        job.assign(process)
    except BaseException:
        _winapi.TerminateProcess(process, 1)
        raise
    info = win.inspect_process(process)
    need(info["pid"]==pid and info["parent"]==os.getpid() and info["image"]==cmd[0])
    host.observer = b.observe(s.key, (job.job,process), pid,
                              lambda key:evidence(s,out,sha256(raw).hexdigest()))
    host.current(s.key)
    timer = threading.Timer(wall, hard_stop)
    timer.daemon = True
    timer.start()
    stack.callback(timer.cancel)
    poll = threading.Thread(target=poller.run,daemon=True,name="guard-revocation")
    poll.start()
    stack.callback(poller.closed.set)
    need(win.kernel("ResumeThread",win.D,win.H)(thread)==1)
    child = host.wait_child(poller)
    need(child["identity"]==s.key)
    worker = job.open(child["pid"])
    actual = win.inspect_process(worker)
    need(actual["parent"]==pid and actual["session"]==info["session"]
         and actual["image"]==host.cfg["interpreter"] and actual["created"]>=info["created"]
         and host.observer.kernel.sample(job.job,worker)==(child["pid"],None,2,2))
    host.live(s.key)
    poller.check()
    job.allow_helpers()
    save(s.owner/"admit",child)
    count = 0
    while True:
        start = time.monotonic()
        host.live(s.key)
        poller.check()
        sample = host.controls.observe(nvml,watch_dirs=(out,))
        count += 1
        need(not host.controls.resource_stop_reasons(sample) and not stop.exists())
        done = _winapi.WaitForSingleObject(process,80)
        need(time.monotonic()-start<.25)
        if done == 0:
            break
        need(done == 258)
    result = checked_exit(host.observer,job.job,worker,child["pid"])
    timer.cancel()
    poller.closed.set()
    poll.join(15)
    need(not poll.is_alive())
    poller.check()
    return dict(result,command=cmd,label=label,time_limit_seconds=wall,samples=count,
                requested_private_limit=limit,limit_readback=job.limits,
                stop_reason=None,observation_failures=[],suspended_before_job_assignment=True)
