"""Windows venv launcher drill. Run python -IB test_launcher_drill.py -v in scratch.

Only monitor, trusted_take, JobObserver and kernel handles are real. The
admission request, control signals and resource samples are synthetic.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    import _winapi as api
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import trusted_take as win
    from supervisor.job_observer import JobObserver


def need(ok):
    if not ok:
        raise PermissionError("drill check")


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value))
    tmp.rename(path)


# Do not proceed until the launcher admits this exact synthetic child.
CHILD = """
import json, os, sys, time
from pathlib import Path
child = dict(identity=dict(run="drill"), pid=os.getpid())
Path("child.tmp").write_text(json.dumps(child))
Path("child.tmp").rename("child")
deadline = time.monotonic() + 8
while not Path("job/admit").exists():
    if time.monotonic() >= deadline: raise SystemExit(8)
    time.sleep(.01)
if json.loads(Path("job/admit").read_bytes()) != child: raise SystemExit(9)
Path("admitted").touch()
if sys.argv[1] == "revoke": time.sleep(30)
raise SystemExit(7 if sys.argv[1] == "fail" else 0)
"""


class Signals:
    def __init__(self, root, mode):
        self.closed = threading.Event()
        self.revoked = threading.Event()
        self.root, self.mode = root, mode

    def run(self):
        while not self.closed.wait(.01):
            if self.mode == "revoke" and (self.root / "admitted").exists():
                self.revoked.set()
                return

    def check(self):
        if self.revoked.is_set():
            raise PermissionError("synthetic revocation")

    def wait_child(self, poller):
        deadline = time.monotonic() + 8
        while not (self.root / "child").exists():
            poller.check()
            need(time.monotonic() < deadline)
            time.sleep(.01)
        return read(self.root / "child")


@unittest.skipUnless(sys.platform == "win32", "requires Windows and a venv launcher")
class LauncherDrill(unittest.TestCase):
    def exercise(self, mode):
        scratch = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        out = root / "dummy"
        out.mkdir()
        spec = NS(key=dict(run="drill"), owner=root/"job", work=root,
                  unit=dict(source_slot=dict(id="dummy")), binding=dict(test=True))
        spec.owner.mkdir()
        save(root/"launch", spec.binding)
        save(out/"request.json", dict(**spec.unit, run_id="drill", model_revision="mock",
             method="generate_custom_voice", max_generation_calls=1, issue_id="test",
             output=str(out/"dummy.wav")))
        signals = Signals(root, mode)
        host = NS(spec=spec, cfg=dict(interpreter=str(Path(sys._base_executable).resolve())),
                  controls=NS(observe=lambda *a, **kw: {}, resource_stop_reasons=lambda _: []),
                  current=lambda key: need(key == spec.key), live=lambda key: need(key == spec.key),
                  wait_child=signals.wait_child)
        st = NS(ISSUE="test", need=need, read=read, save=save, plain=lambda p:p)
        bridge = NS(json=json, S=dict(model="mock"),
                    observe=lambda key, handles, pid, fn:JobObserver(key, *handles, pid, fn))
        # Load this exact supervisor with no import of a business host or Guard.
        import runpy
        with patch.dict(sys.modules, state416=st, qa416=bridge):
            supervise = runpy.run_path(str(Path(__file__).with_name("monitor.py")))["supervise"]

        # Duplicate process handles during real inspection, never the Job
        # handle. Reopening by PID after shutdown could observe a reused PID.
        held = []
        inspect = win.inspect_process
        def capture(handle):
            row = inspect(handle)
            current = api.GetCurrentProcess()
            copy = api.DuplicateHandle(current, handle, current, 0, False, api.DUPLICATE_SAME_ACCESS)
            held.append(copy)
            self.addCleanup(api.CloseHandle, copy)
            return row

        cmd = [sys.executable, "-IBS", "-c", CHILD, mode]
        def invoke():
            with patch.object(win, "inspect_process", capture), ExitStack() as host.stack:
                try:
                    return supervise(host, signals, cmd, {"SystemRoot":os.environ["SystemRoot"]},
                                     root, out, None, 15, 512 << 20, out/"stop.txt", "drill")
                except PermissionError:
                    # The outer stack (which models mutex cleanup) is still open.
                    if mode == "revoke":
                        self.assertEqual(len(held),2)
                        for handle in held:
                            self.assertEqual(api.WaitForSingleObject(handle,5000),api.WAIT_OBJECT_0)
                    raise
        if mode == "revoke":
            with self.assertRaisesRegex(PermissionError, "synthetic revocation"):
                invoke()
        elif mode == "fail":
            with self.assertRaises(PermissionError) as failure:
                invoke()
            self.assertEqual(failure.exception.exit_sample, dict(
                same_worker=True, exit_code=7, active=0, total=2))
        else:
            result = invoke()
            self.assertEqual(result["actual_exit_code"], 0)
            self.assertEqual(result["own_job_active_processes_after"], 0)
            self.assertEqual(result["total_processes"], 2)
        self.assertTrue((root/"admitted").exists())
        self.assertTrue(signals.closed.is_set())
        self.assertEqual(len(held), 2)
        for handle in held:
            self.assertEqual(api.WaitForSingleObject(handle, 5000), api.WAIT_OBJECT_0)

    def test_launcher(self):
        self.exercise("ok")

    def test_revoke_after_admit(self):
        self.exercise("revoke")

    def test_abnormal_worker_exit(self):
        self.exercise("fail")


if __name__ == "__main__":
    unittest.main()
