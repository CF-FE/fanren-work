import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave


ENTRY = Path(__file__).resolve().parents[1] / "scripts" / "dialogue_pace.py"
POLICY = ENTRY.parents[1] / "workflows" / "pace" / "project-policy.json"


class DialoguePaceCliTest(unittest.TestCase):
    def test_current_policy_rechecks_a_legacy_standard_without_changing_it(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            standard = dict(unit="han_character", reference_id="frozen-reference",
                            reference_units=4, reference_effective_frames=8100,
                            reference_sample_rate_hz=8000, minimum_ratio_bps=9000,
                            detector=dict(kind="sample_peak", threshold_pcm16=184))
            frozen = root / "standard.json"
            frozen.write_text(json.dumps(standard), encoding="utf-8")
            audio = root / "voice.wav"
            command = [sys.executable, "-I", "-B", str(ENTRY), "measure", "--standard", str(frozen),
                       "--wav", str(audio), "--units", "4"]
            for frames, expected in ((10700, "meets_minimum"), (10800, "meets_minimum"),
                                     (10801, "below_minimum")):
                with self.subTest(frames=frames), wave.open(str(audio), "wb") as output:
                    output.setparams((1, 2, 8000, 0, "NONE", "PCM"))
                    output.writeframes(b"\x00\x04" * frames)
                result = json.loads(subprocess.check_output([*command, "--policy", str(POLICY)]))
                self.assertEqual(result["standard"], {**standard, "minimum_ratio_bps": 7500,
                                                       "detector": {"kind": "sample_peak", "method": "sample_peak",
                                                                    "threshold_pcm16": "184"}})
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["adjacent_listening_required"], expected == "meets_minimum")
                original = json.loads(subprocess.check_output(command))
                self.assertEqual((original["status"], original["standard"]["minimum_ratio_bps"]),
                                 ("below_minimum", 9000))
                self.assertEqual(original["artifact_sha256"], result["artifact_sha256"])
            self.assertEqual(json.loads(frozen.read_text()), standard)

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


    def test_configured_release_with_missing_review_holds_native_ready_slot(self):
        standard = dict(unit="han_character", reference_id="frozen-reference",
                        reference_units=10, reference_effective_frames=1000,
                        reference_sample_rate_hz=1000, minimum_ratio_bps=7500,
                        detector=dict(kind="sample_peak", threshold_pcm16=184))
        voice = "role/Ryan/960901"
        plan = [dict(slot_id=key, group="group", frozen_units=10, representative_candidate=True,
                     voice_binding=voice) for key in ("representative", "later")]
        snapshot = dict(standard=standard, plan=plan, ready_ids=["later"],
                        first_by_group={"group": "old-first"}, receipts={},
                        representative_releases={"group": None})
        with TemporaryDirectory() as folder:
            path = Path(folder) / "snapshot.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            result = json.loads(subprocess.check_output(
                [sys.executable, "-I", "-B", str(ENTRY), "eligible", "--snapshot", str(path)]))
        self.assertEqual(result["eligible_slot_ids"], [])
        self.assertEqual(result["groups"]["group"]["status"], "awaiting_representative_evidence")
        self.assertIn("authorization", result["groups"]["group"]["reason"])
