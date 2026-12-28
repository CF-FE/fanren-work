"""Synthetic 416 return-path failures only. No native authority or audio operations."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from uuid import uuid4
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2] / "skills/fanren-audio"


def load(name, folder="scripts"):
    spec = importlib.util.spec_from_file_location(name, ROOT/folder/(name+".py"))
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


station = load("station")
fixture = load("test_qa_client", "tests")


class BridgeOutput(unittest.TestCase):
    def test_only_bridge_writes_protocol(self):
        # Exercise real main in separate processes. Never load the installed
        # host, project profile, Guard, model, or credentials.
        script = """
import sys, os, runpy
from types import SimpleNamespace as Obj
sys.modules.update(managed_voice=Obj(Job=object),guard_writer=Obj(),
                   qa_contract=Obj(PROFILE={},SCOPE={},require=lambda ok:None,identifier=str),
                   job_observer=Obj(JobObserver=object))
entry=sys.argv.pop(1)
main=runpy.run_path(entry)["main"]
def handle(host, mode, binding):
    if mode=="_worker":
        os.write(1,b"worker noise")
        print("progress")
        return {}
    return dict(mode=mode)
main.__globals__.update(provider=lambda:Obj(worker_binding=lambda:dict(request=dict(operation="test"))),
                        handle=handle)
main()
"""
        entry = Path(__file__).with_name("qa416.py")
        cmd = [sys.executable, "-IB", "-c", script, str(entry)]
        worker = subprocess.run(cmd+["_worker"], check=True, stdout=subprocess.PIPE)
        self.assertEqual(worker.stdout, b"")
        for mode in ("dispatch", "receipt", "preflight"):
            wire = json.dumps(dict(mode=mode,binding=dict(request=dict(operation="test")))).encode()
            parent = subprocess.run(cmd,input=wire,check=True,stdout=subprocess.PIPE)
            self.assertEqual(json.loads(parent.stdout),dict(mode=mode))


class MonitorFailure(unittest.TestCase):
    def setUp(self):
        host = Mock(ROOT=Path("root"), HOME=Path("home"), OWNER=Path("owner"))
        self.state = Mock()
        with patch.dict(sys.modules, host416=host, state416=self.state, trusted_take=Mock()):
            self.monitor = load("monitor")
        self.spec = SimpleNamespace(key={"execution":"synthetic"})

    def test_client_then_stop_veto(self):
        stop = Event()
        def veto():
            self.assertTrue(stop.wait(3))
            raise PermissionError("secondary")
        self.state.once.side_effect = lambda *a:stop.set()
        primary = ValueError("primary")
        with patch.object(self.monitor.Monitor, "execute", side_effect=veto):
            with self.assertRaises(ValueError) as result:
                self.monitor.run(self.spec, Mock(side_effect=primary))
        self.assertIs(result.exception, primary)
        self.assertEqual(primary.monitor_error, "PermissionError")
        self.state.once.assert_called_once()

    def test_exit_rejection_reports_only_kernel_evidence(self):
        def need(ok):
            if not ok:
                raise PermissionError("private details")
        self.state.need.side_effect = need
        for sample in ((7, 0, 1, 3), (8, 0, 0, 3), (7, 1, 0, 3), (7, None, 1, 2)):
            observer = Mock()
            observer.kernel.sample.return_value = sample
            def fail():
                self.monitor.checked_exit(observer,1,2,7)
            with patch.object(self.monitor.Monitor, "execute", side_effect=fail):
                with self.assertRaises(ValueError) as result:
                    self.monitor.run(self.spec, Mock(side_effect=ValueError("client")))
            detail = result.exception.monitor_detail
            self.assertTrue(any(s.startswith("checked_exit@") for s in detail.pop("stages")))
            self.assertEqual(detail, dict(same_worker=sample[0]==7, exit_code=sample[1],
                                          active=sample[2], total=sample[3]))
            observer.terminal.assert_not_called()

    def test_monitor_alone_fails_closed(self):
        with patch.object(self.monitor.Monitor, "execute", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.monitor.run(self.spec, lambda: "client returned")

    def test_stop_failure_preserves_both_errors(self):
        self.state.once.side_effect = OSError("private details")
        with patch.object(self.monitor.Monitor, "execute", return_value=None):
            with self.assertRaises(RuntimeError) as result:
                self.monitor.run(self.spec, Mock(side_effect=RuntimeError()))
        self.assertEqual(result.exception.stop_error, "OSError")


class StationStop(unittest.TestCase):
    def test_reports_original_number_for_both_paths(self):
        op = str(uuid4())
        host = Mock(S={"agent":"mock"})
        host.b.qa.identifier.return_value = op
        host.b.SELECTION = {"operation":op, "slot":0}
        host.st.verify.return_value = {"stopped":False}
        host.b.qa.continuation.return_value = True
        audio = load("audio")
        modules = dict(host416=host, effective416=Mock(), runtime_local=Mock(), audio=audio, claim416=Mock())
        for exc in (PermissionError("private details"), audio.ClientStopped(op,1,{"error":"IntegrityError"})):
            output = io.StringIO()
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            base = Path(temp.name).resolve()
            (base/"skill/scripts").mkdir(parents=True)
            env = SimpleNamespace(name="nt",getenv=lambda *_:None,environ={"MULTICA_TASK_ID":"mock"})
            mock_sys = SimpleNamespace(flags=SimpleNamespace(isolated=1),dont_write_bytecode=True,
                                       path=[],executable=sys.executable)
            with (patch.object(sys,"argv",["station","produce"]), patch.dict(sys.modules,modules),
                  patch.multiple(station,os=env,sys=mock_sys,ROOT=base,HERE=base/"skill/scripts"),
                  patch.object(station,"produce",side_effect=exc), redirect_stdout(output)):
                self.assertEqual(station.main(),1)
            report = json.loads(output.getvalue())
            self.assertEqual(report["operation"],op)
            self.assertFalse(report["retry_permitted"])
            self.assertNotIn("private details",output.getvalue())


class ClientFailure(unittest.TestCase):
    def setUp(self):
        self.case = fixture.Integration()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.bind_fixture()

    def test_after_dispatch_before_commit(self):
        c = self.case
        with sqlite3.connect(c.db) as db:
            db.execute("CREATE TRIGGER fail_write BEFORE UPDATE OF wav ON attempts "
                       "BEGIN SELECT RAISE(ABORT, 'private details'); END")
        with self.assertRaises(c.skill.ClientStopped) as result:
            c.send(0)
        diagnostic = result.exception.client
        self.assertEqual(diagnostic["error"], "IntegrityError")
        self.assertTrue(diagnostic["lines"])
        self.assertNotIn("private details", json.dumps(diagnostic))
        with sqlite3.connect(c.db) as db:
            self.assertEqual(db.execute("SELECT wav,receipt FROM attempts").fetchall(), [(None,None)])
        with self.assertRaises(ValueError):
            c.send(0)
        self.assertEqual(c.calls(), ["preflight recording.produce", "dispatch recording.produce"])
        output = io.StringIO()
        with patch.object(sys,"argv",["station","produce"]), patch.object(
                station,"execute",side_effect=result.exception), redirect_stdout(output):
            self.assertEqual(station.main(),1)
        row = json.loads(output.getvalue())
        self.assertEqual(row["client"],diagnostic)
        self.assertFalse(row["retry_permitted"])
        self.assertEqual(row["state"],"stopped")

    def test_parent_timeout_and_launch_error(self):
        c = self.case
        for error in (subprocess.TimeoutExpired("private details", 5), FileNotFoundError("private details")):
            with patch.object(c.skill.subprocess,"run",side_effect=error) as call:
                with self.assertRaises(c.skill.ClientStopped) as result:
                    c.skill.invoke_client({"operation":str(uuid4())})
                call.assert_called_once()
                self.assertEqual(result.exception.client, {"exit":None, "error":type(error).__name__})
                self.assertNotIn("private details",str(result.exception))

    def test_lost_bridge_reply(self):
        c = self.case
        c.flag.write_text("lost")
        with self.assertRaises(c.skill.ClientStopped) as result:
            c.send(0)
        self.assertEqual(result.exception.client["returncode"],3)
        self.assertEqual(result.exception.client["error"],"CalledProcessError")
        self.assertEqual(len(c.calls()),2)
