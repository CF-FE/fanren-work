import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave


ENTRY = Path(__file__).resolve().parents[1] / "scripts" / "dialogue_pace.py"


class DialoguePaceCliTest(unittest.TestCase):
    def test_external_workspace_supplies_its_own_rate_unit_and_threshold(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            standard = dict(unit="syllables/s", reference_id="course/intro",
                            reference_units=5, reference_effective_frames=8000,
                            reference_sample_rate_hz=8000, minimum_ratio_bps=10500,
                            detector=dict(kind="sample_peak", threshold_pcm16=50))
            (root / "standard.json").write_text(json.dumps(standard), encoding="utf-8")
            with wave.open(str(root / "voice.wav"), "wb") as output:
                output.setparams((1, 2, 8000, 0, "NONE", "PCM"))
                output.writeframes(b"\x00\x04" * 8000)
            before = set(root.iterdir())
            cmd = [sys.executable, "-I", "-B", str(ENTRY), "measure", "--standard", "standard.json",
                   "--wav", "voice.wav", "--units", "5"]
            result = json.loads(subprocess.check_output(cmd, cwd=root))
            self.assertEqual((result["unit"], result["actual_ratio_bps"], result["status"]),
                             ("syllables/s", 10000, "below_minimum"))
            self.assertEqual(result["count_basis"], "text_estimate")
            self.assertEqual(before, set(root.iterdir()))
            snapshot = dict(standard=standard, plan=[dict(slot_id="a", group="line", frozen_units=5)],
                            ready_ids=["a"], first_by_group={"line": "a"}, receipts={})
            (root / "snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
            cmd = [sys.executable, "-I", "-B", str(ENTRY), "eligible", "--snapshot", "snapshot.json"]
            self.assertEqual(json.loads(subprocess.check_output(cmd, cwd=root))["eligible_slot_ids"], ["a"])
            del snapshot["standard"]
            (root / "snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
            refused = subprocess.run(cmd, cwd=root, capture_output=True)
            self.assertEqual(refused.returncode, 2)
            self.assertIn(b"standard", refused.stderr)
