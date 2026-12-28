"""In-process Windows Job observer. No command, PID lookup, file path or IPC.

Construct after assigning the suspended child to a fresh private Job, before
resume. The fixed launcher must retain both handles and exclusive assignment
authority through collection. Never reconstruct lost handles from worker logs.
"""
import ctypes as c
from ctypes import wintypes as w
import json


class _Accounting(c.Structure):
    _fields_ = [("times", c.c_int64 * 4), ("faults", w.DWORD), ("total", w.DWORD),
                ("active", w.DWORD), ("terminated", w.DWORD)]


class _Kernel:
    def __init__(self):
        self.api = c.WinDLL("kernel32", use_last_error=True)
        h, d = w.HANDLE, w.DWORD
        self.api.GetProcessId.argtypes = [h]
        self.api.GetProcessId.restype = d
        self.api.IsProcessInJob.argtypes = [h, h, c.POINTER(w.BOOL)]
        self.api.WaitForSingleObject.argtypes = [h, d]
        self.api.WaitForSingleObject.restype = d
        self.api.GetExitCodeProcess.argtypes = [h, c.POINTER(d)]
        self.api.QueryInformationJobObject.argtypes = [
            h, c.c_int, c.POINTER(_Accounting), d, c.POINTER(d)]

    def sample(self, job, process):
        if not job or not process:
            raise ValueError("missing private handles")
        pid = self.api.GetProcessId(process)
        member, info, size = w.BOOL(), _Accounting(), w.DWORD()
        if (not pid or not self.api.IsProcessInJob(process, job, c.byref(member))
                or not self.api.QueryInformationJobObject(
                    job, 1, c.byref(info), c.sizeof(info), c.byref(size))):
            raise c.WinError(c.get_last_error())
        if not member.value or size.value != c.sizeof(info) or info.total < 1:
            raise ValueError("unexpected Job membership or accounting")
        wait = self.api.WaitForSingleObject(process, 0)
        if wait == 258:  # WAIT_TIMEOUT
            return pid, None, info.active, info.total
        if wait != 0:
            raise c.WinError(c.get_last_error())
        code = w.DWORD()
        if not self.api.GetExitCodeProcess(process, c.byref(code)):
            raise c.WinError(c.get_last_error())
        return pid, code.value, info.active, info.total


class JobObserver:
    def __init__(self, identity, job_handle, process_handle, pid, read_evidence):
        self.identity = dict(identity)
        self.handles = job_handle, process_handle
        self.pid = pid
        self.read_evidence = read_evidence
        self.kernel = _Kernel()
        if type(pid) is not int or pid <= 0 or self.kernel.sample(*self.handles) != (pid,None,1,1):
            raise ValueError("missing original live Job")

    def terminal(self):
        # A Windows venv launcher can create a child. Count API calls via
        # independent trace evidence, and require the entire Job to drain.
        pid, code, active, total = self.kernel.sample(*self.handles)
        if (pid,code,active) != (self.pid,0,0) or total < 1:
            raise ValueError("Job unfinished, failed or not empty")
        return dict(pid=self.pid, actual_exit_code=0, own_job_active_processes_after=0,
                    total_processes=total)

    def __call__(self, identity, branch):
        if branch != "start" or identity != self.identity:
            raise ValueError("wrong supervisor coordinates")
        actual = self.terminal()
        # Compare the original Job handles with the evidence from the audio monitor.
        evidence = self.read_evidence(dict(identity))
        job = json.loads(evidence["run"])["job"]
        total = actual.pop("total_processes")
        if any(type(job[k]) is not int or job[k] != v for k,v in actual.items()):
            raise ValueError("service terminal differs from Job")
        if self.terminal()["total_processes"] != total:
            raise ValueError("Job changed during collection")
        return dict(evidence, identity=dict(identity), process_created=True, job_started=True,
                    pending=False, supervisor_final=True, processes_after=0)
