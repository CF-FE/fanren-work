"""Synthetic fixtures only. Never invoke authorized playback."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROGRAM = Path(__file__).resolve().parents[1] / "scripts/playback.py"


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        mp3 = root / "tone.mp3"
        self.srt = root / "tone.srt"
        self.out = root / "log.json"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-ar", "24000", str(mp3)],
            check=True,
        )
        self.srt.write_text("1\n00:00:00,000 --> 00:00:00,900\nTest\n", encoding="utf-8")
        self.args = [
            str(mp3),
            str(self.srt),
            "--mp3-sha256",
            hashlib.sha256(mp3.read_bytes()).hexdigest(),
            "--srt-sha256",
            hashlib.sha256(self.srt.read_bytes()).hexdigest(),
        ]

    def call(self, action, *extra, ok=True):
        r = subprocess.run(
            [sys.executable, str(PROGRAM), action, *self.args, *extra], capture_output=True, text=True
        )
        self.assertEqual(r.returncode == 0, ok, r.stderr)
        if ok:
            return json.loads(r.stdout)
        return r.stderr

    def test_offline(self):
        result = self.call("preflight")
        self.assertFalse(result["played"])
        self.assertEqual(result["windows_ms"], [[0, 900]])
        self.args[-1] = "0" * 64
        self.call("preflight", ok=False)

    def test_no_authorization(self):
        self.call("play", "--receipt", str(self.out), ok=False)
        self.assertFalse(self.out.exists())

    def test_receipt(self):
        log = self.call("preflight")["events"]

        def add(kind, **fields):
            log.append(dict(kind=kind, mono_ns=log[-1]["mono_ns"] + 15000000, **fields))

        for extra, cause in [([], "incomplete playback receipt: expected one endpoint"),
                             ([dict(kind="error", error="test failure")], "playback failed: test failure")]:
            self.out.write_text(json.dumps(log + extra))
            self.assertIn(cause, self.call("inspect", "--receipt", str(self.out), ok=False))

        add("endpoint", id="fixture", state=1, volume=0.2, mute=0, pid=1)
        add("sessions_before", sessions=[])
        for _ in range(20):
            add("background", peak=0)

        def api(name):
            add("api", name="waveOut" + name, rc=0)

        api("Open")
        add("waveOutGetID", rc=0, device_id=0)
        api("PrepareHeader")
        api("Write")
        for pos in range(0, 24001, 360):
            add("sample", position=pos, position_type=2, flags=0, peak=0.05, rc=0)
            if pos == 9000:
                add("sessions_during", sessions=[dict(pid=1, state=1)])
        add("sample", position=24000, position_type=2, flags=1, peak=0, rc=0)
        for _ in range(60):
            add("after", peak=0)
        add("sessions_after", sessions=[])
        api("UnprepareHeader")
        api("Close")
        add("end", completed=True)
        self.out.write_text(json.dumps(log))
        self.assertTrue(self.call("inspect", "--receipt", str(self.out))["checks"]["position"])
        sparse = [r for r in log if r["kind"] != "sample" or r["position"] in (0, 24000)]
        self.out.write_text(json.dumps(sparse))
        self.call("inspect", "--receipt", str(self.out), ok=False)
        log[-2]["rc"] = 1
        self.out.write_text(json.dumps(log))
        self.call("inspect", "--receipt", str(self.out), ok=False)


if __name__ == "__main__":
    unittest.main()
