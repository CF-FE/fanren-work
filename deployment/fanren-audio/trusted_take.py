"""Windows process and Job handles for the audio launcher."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path

def require(ok, reason):
    if not ok:
        raise ValueError(reason)


H=w.HANDLE
D=w.DWORD
P=c.c_void_p
B=w.BOOL
R=c.byref


def api(dll,fn,ret,*args):
    f=getattr(c.WinDLL(dll,use_last_error=True),fn)
    f.restype=ret
    f.argtypes=args
    return f


def kernel(fn,ret,*args):
    return api("kernel32",fn,ret,*args)


def checked(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


class Limits(c.Structure):
    _fields_=[("process_time",c.c_int64),("job_time",c.c_int64),("flags",D),
              ("minimum",c.c_size_t),("maximum",c.c_size_t),("active",D),
              ("affinity",c.c_size_t),("priority",D),("scheduling",D),
              ("io",c.c_uint64*6),("process_mem",c.c_size_t),("job_mem",c.c_size_t),
              ("peak_process",c.c_size_t),("peak_job",c.c_size_t)]


class ProcessEntry(c.Structure):
    _fields_=[("size",D),("usage",D),("pid",D),("heap",c.c_size_t),("module",D),
              ("threads",D),("parent",D),("base_priority",w.LONG),("flags",D),
              ("exe",w.WCHAR*260)]


def parent_of(pid):
    snap=kernel("CreateToolhelp32Snapshot",H,D,D)(2,0)
    require(snap not in (None,H(-1).value),"process snapshot unavailable")
    try:
        item=ProcessEntry()
        item.size=c.sizeof(item)
        more=kernel("Process32FirstW",B,H,P)(snap,R(item))
        while more:
            if item.pid==pid:
                return item.parent
            more=kernel("Process32NextW",B,H,P)(snap,R(item))
        raise ValueError("process absent")
    finally:
        kernel("CloseHandle",B,H)(snap)


def inspect_process(handle):
    pid=checked(kernel("GetProcessId",D,H)(handle))
    session=D()
    checked(kernel("ProcessIdToSessionId",B,D,P)(pid,R(session)))
    image=c.create_unicode_buffer(32768)
    size=D(len(image))
    checked(kernel("QueryFullProcessImageNameW",B,H,D,P,P)(handle,0,image,R(size)))
    times=[c.c_uint64() for _ in range(4)]
    checked(kernel("GetProcessTimes",B,H,P,P,P,P)(handle,*(R(v) for v in times)))
    row=dict(pid=pid,parent=parent_of(pid),session=session.value,created=times[0].value,
             image=str(Path(image.value).resolve(strict=True)))
    return row


class PrivateJob:
    def __init__(self,memory):
        self.job=checked(kernel("CreateJobObjectW",H,P,P)(None,None))
        self.handles=[self.job]
        self.launcher=None
        try:
            self._limits(memory,2)
        except BaseException:
            self.close()
            raise

    def allow_helpers(self):
        # Only after the launcher and its worker have both been identified.
        self._limits(self.limits["total_private"],0)

    def _limits(self,memory,active):
        flags=0x2000|0x100|0x200  # kill on close, per-process and aggregate memory
        expected=Limits(flags=flags|(0x8 if active else 0),active=active,process_mem=memory,job_mem=memory)
        checked(kernel("SetInformationJobObject",B,H,D,P,D)(self.job,9,R(expected),c.sizeof(expected)))
        actual=Limits()
        size=D()
        checked(kernel("QueryInformationJobObject",B,H,D,P,D,P)(self.job,9,R(actual),c.sizeof(actual),R(size)))
        require(size.value==c.sizeof(actual) and actual.flags==expected.flags and (not active or actual.active==active)
                and actual.process_mem==actual.job_mem==memory,"Job limits not installed")
        self.limits=dict(process_private=actual.process_mem,total_private=actual.job_mem,active=active)

    def open(self,pid):
        require(type(pid) is int and 0<pid<2**32,"invalid PID")
        handle=checked(kernel("OpenProcess",H,D,B,D)(0x101000,False,pid))
        self.handles.append(handle)
        return handle

    def assign(self,handle):
        require(not self.launcher,"launcher already assigned")
        checked(kernel("AssignProcessToJobObject",B,H,H)(self.job,handle))
        self.launcher=handle

    def close(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            for handle in self.handles:
                stack.callback(self._close,handle)
            self.handles.clear()

    @staticmethod
    def _close(handle):
        checked(kernel("CloseHandle",B,H)(handle))
