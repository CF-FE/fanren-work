"""Windows-only drills with a venv launcher, a synthetic child and a private Job.

Run python -IB test_job_drill.py -v from a disposable working directory.
No model, GPU, Guard, business data, live job or production configuration.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

if sys.platform == "win32":
    import _winapi as api
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import trusted_take as win
    from supervisor.job_observer import JobObserver


@unittest.skipUnless(sys.platform == "win32", "requires Windows Job objects")
class WindowsJobDrill(unittest.TestCase):
    def launch(self, code):
        scratch = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        job = win.PrivateJob(512 << 20)
        cmd = [sys.executable, "-IBS", "-c", code]
        # No worker code executes before admission. Never inherit parent handles.
        try:
            process, thread, pid, _ = api.CreateProcess(
                cmd[0], subprocess.list2cmdline(cmd), None, None, False,
                0x00000004, {"SystemRoot": os.environ["SystemRoot"]},
                str(self.scratch), subprocess.STARTUPINFO())
        except BaseException:
            job.close()
            raise
        self.addCleanup(api.CloseHandle, process)
        self.addCleanup(api.CloseHandle, thread)
        self.addCleanup(job.close)
        try:
            job.assign(process)
        except BaseException:
            api.TerminateProcess(process, 1)
            raise
        self.job, self.process, self.thread = job, process, thread
        self.observer = JobObserver({}, job.job, process, pid, None)
        self.assertEqual(api.WaitForSingleObject(process, 0), api.WAIT_TIMEOUT)

    def resume(self):
        self.assertEqual(win.kernel("ResumeThread", win.D, win.H)(self.thread), 1)

    def check_exit(self, handle):
        self.assertEqual(api.WaitForSingleObject(handle, 8000), api.WAIT_OBJECT_0)
        return api.GetExitCodeProcess(handle)

    def test_success(self):
        self.launch("pass")
        self.resume()
        self.assertEqual(self.check_exit(self.process), 0)
        result = self.observer.terminal()
        self.assertEqual(result["own_job_active_processes_after"], 0)
        self.assertGreaterEqual(result["total_processes"], 2)

    def test_nonzero_rejected(self):
        self.launch("raise SystemExit(7)")
        self.resume()
        self.assertEqual(self.check_exit(self.process), 7)
        with self.assertRaises(ValueError):
            self.observer.terminal()
        self.assertEqual(self.observer.kernel.sample(self.job.job, self.process)[1:3], (7, 0))

    def test_interrupt_before_resume(self):
        self.launch("open('unexpected', 'xb').close()")
        self.job.close()
        self.check_exit(self.process)
        self.assertFalse((self.scratch / "unexpected").exists())

    def test_timeout_drains_launcher_and_worker(self):
        self.launch("import os,time; open(str(os.getpid()),'xb').close(); time.sleep(30)")
        self.resume()
        deadline = time.monotonic() + 8
        while not list(self.scratch.iterdir()):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        marker, = self.scratch.iterdir()
        pid = int(marker.name)
        # Keep both original process handles across the last Job handle's close.
        worker = api.OpenProcess(0x101000, False, pid)
        self.addCleanup(api.CloseHandle, worker)
        self.assertEqual(self.observer.kernel.sample(self.job.job, worker), (pid, None, 2, 2))
        self.job.allow_helpers()

        def cutoff():
            self.assertEqual(api.WaitForSingleObject(self.process, 250), api.WAIT_TIMEOUT)
            self.job.close()

        # The caller waits without polling. The timeout must run independently.
        with ThreadPoolExecutor(max_workers=1) as pool:
            timer = pool.submit(cutoff)
            self.check_exit(self.process)
            timer.result()
            self.check_exit(worker)


if __name__ == "__main__":
    unittest.main()
