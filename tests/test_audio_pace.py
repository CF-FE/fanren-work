from hashlib import sha256
import math
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_pace import basis_points, eligible_slots, measure_wav


def standard(unit, minimum, detector):
    return {
        "unit": unit, "reference_id": "frozen-reference", "reference_units": 10,
        "reference_effective_frames": 1000, "reference_sample_rate_hz": 1000,
        "minimum_ratio_bps": minimum, "detector": detector,
    }


def save_wave(path, samples, sample_rate=1000):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        wav.writeframes(pack(f"<{len(samples)}h", *samples))


class PaceMeasurementTest(unittest.TestCase):
    def test_sample_detector_excludes_outer_frames_only_and_retains_internal_gaps(self):
        spec = standard("dialogue-units", 8750, {"kind": "sample_peak", "threshold_pcm16": 200})
        with TemporaryDirectory() as folder:
            wav = Path(folder) / "dialogue.wav"
            save_wave(wav, [100] * 5 + [600] * 200 + [0] * 300 + [600] * 300 + [100] * 5)
            measured = measure_wav(wav, standard=spec, frozen_units=7)
            verified = measure_wav(wav, standard=spec, frozen_units=7, verified_units=6)
            self.assertEqual(measured["artifact_sha256"], sha256(wav.read_bytes()).hexdigest())
        self.assertEqual((measured["start_frame"], measured["end_frame"], measured["effective_frames"]),
                         (5, 805, 800))
        self.assertEqual(measured["actual_ratio_bps"], 8750)
        self.assertEqual(measured["status"], "meets_minimum")
        self.assertEqual(measured["count_basis"], "text_estimate")
        self.assertEqual(verified["count_basis"], "verified_performance")
        self.assertEqual(verified["actual_ratio_bps"], 7500)
        self.assertEqual(verified["status"], "below_minimum")

    def test_other_scope_supplies_word_units_different_threshold_and_rms_window(self):
        spec = standard("pronounced_english_words", 10400, {
            "kind": "frame_rms", "window_ms": 5, "threshold_pcm16": "327.68",
        })
        spec.update(reference_id="english-course-reference", reference_effective_frames=2000,
                    reference_sample_rate_hz=2000)
        with TemporaryDirectory() as folder:
            wav = Path(folder) / "words.wav"
            save_wave(wav, [325] * 25 + [800] * 100 + [0] * 100 + [800] * 275 + [330] * 3)
            measured = measure_wav(wav, standard=spec, frozen_units=5, verified_units=5)
        self.assertEqual(measured["sample_rate_hz"], 1000)
        self.assertEqual(measured["unit"], "pronounced_english_words")
        self.assertEqual(measured["effective_frames"], 478)
        self.assertEqual(measured["actual_ratio_bps"], 10460)
        self.assertEqual(measured["status"], "meets_minimum")

    def test_unmeasurable_and_exact_comparison(self):
        spec = standard("spoken-events", 9300, {"kind": "sample_peak", "threshold_pcm16": 200})
        with TemporaryDirectory() as folder:
            wav = Path(folder) / "quiet.wav"
            save_wave(wav, [199] * 100)
            measured = measure_wav(wav, standard=spec, frozen_units=1)
        self.assertEqual((measured["effective_frames"], measured["actual_ratio_bps"], measured["status"]),
                         (0, None, "unmeasurable"))
        self.assertEqual(math.floor(basis_points(25, 493680, 24000, 47, 262800, 24000)), 2831)
        self.assertEqual(basis_points(9, 2000, 2000, 10, 1000, 1000), 9000)
        self.assertLess(basis_points(9, 2001, 2000, 10, 1000, 1000), 9000)

    def test_window_peak_uses_absolute_peak_and_retains_window_boundaries(self):
        detector = {"kind": "frame_peak", "window_ms": 10, "threshold_pcm16": "327.68"}
        spec = standard("han_character", 8000, detector)
        with TemporaryDirectory() as folder:
            wav = Path(folder) / "dialogue.wav"
            save_wave(wav, [327] * 10 + [0] * 9 + [-328] + [0] * 10 + [600] * 10 + [0, 0, 350, 0])
            measured = measure_wav(wav, standard=spec, frozen_units=1)
            rms = measure_wav(wav, standard={**spec, "detector": {**detector, "kind": "frame_rms"}},
                              frozen_units=1)
        self.assertEqual((measured["start_frame"], measured["end_frame"], measured["effective_frames"]),
                         (10, 44, 34))
        self.assertEqual((rms["start_frame"], rms["end_frame"], rms["effective_frames"]), (30, 40, 10))
        self.assertEqual(measured["standard"]["detector"], {**detector, "method": "frame_peak"})


class PaceReleaseTest(unittest.TestCase):
    def setUp(self):
        self.spec = standard("units", 9250, {"kind": "sample_peak", "threshold_pcm16": 175})
        self.spec["detector"].update(method="sample_peak", threshold_pcm16="175")
        self.plan = [
            {"slot_id": "short", "group": "speaker-a", "frozen_units": 3, "representative_candidate": True},
            {"slot_id": "representative", "group": "speaker-a", "frozen_units": 9, "representative_candidate": True},
            {"slot_id": "long", "group": "speaker-a", "frozen_units": 15, "representative_candidate": True},
            {"slot_id": "parallel", "group": "speaker-b", "frozen_units": 8, "representative_candidate": True},
        ]
        self.first = {"speaker-a": "approved-first"}
        self.ready = [row["slot_id"] for row in self.plan]

    def receipt(self, status="meets_minimum", words="verified", *, units=9, adopted=True):
        frames = 1_200 if status == "below_minimum" else 800
        raw = {
            "artifact_sha256": "a" * 64, "frozen_units": units, "unit_count": units,
            "count_basis": "verified_performance", "standard": self.spec, "unit": self.spec["unit"],
            "effective_frames": frames, "sample_rate_hz": 1_000,
            "actual_ratio_bps": int(basis_points(units, frames, 1_000, 10, 1_000, 1_000)),
        }
        edited = {**raw, "artifact_sha256": "b" * 64, "effective_frames": 750,
                  "actual_ratio_bps": int(basis_points(units, 750, 1_000, 10, 1_000, 1_000))}
        adopted_sha256 = edited["artifact_sha256"] if status == "below_minimum" else raw["artifact_sha256"]
        return {"raw": raw, "edited": edited, "adopted_sha256": adopted_sha256 if adopted else None,
                "completeness": {"status": words, "artifact_sha256": raw["artifact_sha256"],
                                 "reference": "review-of-exact-wave"}}

    def check(self, receipts, ready=None, **kwargs):
        return eligible_slots(self.plan, self.ready if ready is None else ready,
                              self.first, receipts, standard=self.spec, **kwargs)

    def test_normal_first_releases_remaining_native_ready_slots(self):
        result = self.check({"approved-first": self.receipt()}, ready=["short", "parallel"])
        self.assertEqual(result["eligible_slot_ids"], ["short", "parallel"])
        self.assertEqual(result["groups"]["speaker-a"]["status"], "raw_first_pass")

    def test_edited_success_does_not_release_untested_raw_pace(self):
        result = self.check({"approved-first": self.receipt("below_minimum")})
        self.assertEqual(result["eligible_slot_ids"], ["representative", "parallel"])
        self.assertEqual(result["groups"]["speaker-a"]["representative_slot_id"], "representative")
        resumed = self.check({"approved-first": self.receipt("below_minimum")}, ready=["short", "long", "parallel"])
        self.assertEqual(resumed["eligible_slot_ids"], ["parallel"])
        self.assertEqual(resumed["groups"]["speaker-a"]["representative_slot_id"], "representative")

    def test_repeat_failure_or_unverified_words_keep_only_independent_work_ready(self):
        for speed, words, expected in [
            ("below_minimum", "verified", "repair_required"),
            ("meets_minimum", "defect", "repair_required"),
            ("meets_minimum", "unverified", "awaiting_review"),
        ]:
            with self.subTest(speed=speed, words=words):
                result = self.check({"approved-first": self.receipt("below_minimum"),
                                     "representative": self.receipt(speed, words)})
                self.assertEqual(result["eligible_slot_ids"], ["parallel"])
                self.assertEqual(result["groups"]["speaker-a"]["status"], expected)

    def test_confirmed_representative_releases_rest_once(self):
        result = self.check({"approved-first": self.receipt("below_minimum"), "representative": self.receipt()})
        self.assertEqual(result["eligible_slot_ids"], ["short", "long", "parallel"])
        self.assertEqual(result["groups"]["speaker-a"]["status"], "representative_pass")

    def test_first_awaits_adoption_and_original_evidence(self):
        self.assertEqual(self.check({})["eligible_slot_ids"], ["parallel"])
        first = self.receipt("below_minimum", adopted=False)
        self.assertEqual(self.check({"approved-first": first})["eligible_slot_ids"], ["parallel"])
        first = self.receipt("below_minimum")
        first["edited_completeness"] = {"status": "defect", "artifact_sha256": "b" * 64,
                                        "reference": "confirmed-edit-defect"}
        self.assertEqual(self.check({"approved-first": first})["eligible_slot_ids"], ["parallel"])
        first = self.receipt(words="unverified")
        self.assertEqual(self.check({"approved-first": first})["eligible_slot_ids"], ["parallel"])
        self.plan.insert(0, {"slot_id": "approved-first", "group": "speaker-a", "frozen_units": 9})
        self.assertEqual(self.check({}, ready=self.ready + ["approved-first"])["eligible_slot_ids"],
                         ["approved-first", "parallel"])

    def test_explicit_representative_must_belong_to_original_group(self):
        first = {"approved-first": self.receipt("below_minimum")}
        result = self.check(first, representatives={"speaker-a": "long"})
        self.assertEqual(result["eligible_slot_ids"], ["long", "parallel"])
        with self.assertRaisesRegex(ValueError, "original planned group"):
            self.check(first, representatives={"speaker-a": "parallel"})

    def test_fragment_cannot_pass_as_pacing_representative(self):
        self.plan[1]["representative_candidate"] = False
        self.plan[0]["representative_candidate"] = False
        first = {"approved-first": self.receipt("below_minimum")}
        self.assertEqual(self.check(first)["eligible_slot_ids"], ["long", "parallel"])
        with self.assertRaisesRegex(ValueError, "marked whole line"):
            self.check(first, representatives={"speaker-a": "representative"})
        self.plan[2]["representative_candidate"] = False
        self.assertEqual(self.check(first)["groups"]["speaker-a"]["status"], "representative_unavailable")

    def test_wrong_method_hash_and_measurement_cannot_release(self):
        for changes, review_changes in [
            ({"standard": {**self.spec, "reference_id": "wrong-version"}}, {}),
            ({"actual_ratio_bps": 99999}, {}),
            ({}, {"artifact_sha256": "c" * 64}),
        ]:
            with self.subTest(measurement=changes, review=review_changes):
                representative = self.receipt()
                representative["raw"].update(changes)
                representative["completeness"].update(review_changes)
                result = self.check({"approved-first": self.receipt("below_minimum"),
                                     "representative": representative})
                self.assertEqual(result["eligible_slot_ids"], ["parallel"])
        result = self.check({"approved-first": self.receipt("below_minimum"),
                             "representative": self.receipt(units=10)})
        self.assertEqual(result["eligible_slot_ids"], ["parallel"])
        representative = self.receipt()
        representative["raw"].update(unit_count=7, effective_frames=600, actual_ratio_bps=11666)
        result = self.check({"approved-first": self.receipt("below_minimum"),
                             "representative": representative})
        self.assertEqual(result["groups"]["speaker-a"]["status"], "repair_required")


if __name__ == "__main__":
    unittest.main()
