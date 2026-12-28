"""Internal Win service observer. No command, PID lookup, file path or IPC.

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
        # The service supplies its own request, mutex, API trace and WAV check.
        # first_supervision.finish verifies them separately before committing.
        evidence = self.read_evidence(dict(identity))
        job = json.loads(evidence["run"])["job"]
        total = actual.pop("total_processes")
        if any(type(job[k]) is not int or job[k] != v for k,v in actual.items()):
            raise ValueError("service terminal differs from Job")
        if self.terminal()["total_processes"] != total:
            raise ValueError("Job changed during collection")
        return dict(evidence, identity=dict(identity), process_created=True, job_started=True,
                    pending=False, supervisor_final=True, processes_after=0)


class AttendedJob(JobObserver):
    """T001 service-side, bound after admission. Never reopen by PID."""

    def __init__(self, identity, job_handle, process_handle, pid, read_evidence, *,
                 expected, inspect_process, read_stage, send_permit, carry=False):
        super().__init__(identity, job_handle, process_handle, pid, read_evidence)
        if (set(expected) != {"pid","parent","session","created","image","thread"}
                or expected["pid"] != pid or not expected["image"]
                or any(type(expected[k]) is not int or expected[k] <= 0
                       for k in ("parent","created","thread"))
                or type(expected["session"]) is not int or expected["session"] < 0
                or not all(map(callable,(inspect_process,read_stage,send_permit)))):
            raise ValueError("missing service-side child binding")
        self.carry=carry
        self.expected = dict(expected)
        self.inspect_process = inspect_process
        self.read_stage = read_stage
        self.send_permit = send_permit
        self.permitted = False
        self.worker = None

    def _check_child(self):
        if self.kernel.sample(*self.handles) != (self.pid,None,1,1):
            raise ValueError("original Job lost or changed")
        actual = self.inspect_process(self.handles[1])
        if actual != dict(self.expected,threads=1,state="Wait",reason="Suspended"):
            raise ValueError("worker changed or not suspended")

    def verify_suspended(self, identity, stage):
        if self.permitted or identity != self.identity:
            raise ValueError("wrong or released worker")
        self._check_child()
        # read_stage returns the authenticated operator observation, not a
        # worker verdict. Check again after the cross-host observation.
        observation = self.read_stage(dict(identity),stage)
        coords = observation["coords"]
        if (observation["stage"] != stage or any(coords[k] != v for k,v in identity.items()
                                                 if k != "resource")):
            raise ValueError("different scheduler observation")
        from supervisor.t001_gate import check_phase
        check_phase(observation["receipts"],identity["run_id"],stage,carry=self.carry)
        self._check_child()

    def admit_worker(self, identity, actor, client_pid, child_handle, expected_image):
        # The service obtains client_pid from the live pipe, actor from its
        # signed challenge, and expected_image from the fixed runtime.
        if (not self.permitted or self.worker is not None or identity != self.identity
                or actor["task"] != identity["run_id"] or actor["agent"] != identity["owner_id"]
                or actor["issue"] != identity["issue_id"] or type(client_pid) is not int
                or client_pid <= 0 or client_pid == self.pid or not child_handle or not expected_image):
            raise ValueError("unexpected worker connection")
        job,parent = self.handles
        info = self.inspect_process(child_handle)
        if (info["parent"] != self.pid or info["session"] != self.expected["session"]
                or info["pid"] != client_pid or info["image"] != expected_image
                or info["created"] < self.expected["created"]
                or self.kernel.sample(job,parent) != (self.pid,None,2,2)
                or self.kernel.sample(job,child_handle) != (client_pid,None,2,2)):
            raise ValueError("foreign or replaced interpreter")
        self.worker = child_handle,client_pid
        return dict(run_id=identity["run_id"],window_id=identity["window_id"],pid=client_pid)

    def terminal(self):
        actual = super().terminal()
        if self.worker is None or actual["total_processes"] != 2:
            raise ValueError("missing unique interpreter")
        handle,pid = self.worker
        if self.kernel.sample(self.handles[0],handle) != (pid,0,0,2):
            raise ValueError("interpreter did not exit cleanly")
        return actual

    def permit_once(self, identity):
        self.verify_suspended(identity,"launch")
        self.permitted = True
        # Wait for the real exits, not run.json: the caller still owns the
        # GPU mutex until this response and can only publish run.json later.
        terminal = self.send_permit(dict(identity),dict(self.expected))
        if any(terminal["job"][k] != v for k,v in self.terminal().items()):
            raise ValueError("different launcher or interpreter exit")
        return terminal
