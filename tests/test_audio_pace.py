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

    def authorized_representative(self, *, source_status="below_minimum"):
        voice = "C139/Ryan/960901"
        for row in self.plan:
            row["voice_binding"] = voice
        item = self.receipt(source_status)
        item.update(adopted_version="repair-v2", adoption_ref="native-adoption", voice_binding=voice)
        release = {
            "slot_id": "representative", "first_slot_id": "approved-first", "target_slot_ids": ["long"],
            "version": "repair-v2", "raw_sha256": item["raw"]["artifact_sha256"],
            "artifact_sha256": item["adopted_sha256"], "adoption_ref": "native-adoption",
            "authority_ref": "native-group-authorization", "voice_binding": voice,
            "review": {
                "version": "repair-v2", "artifact_sha256": item["adopted_sha256"],
                "reference": "review-of-adopted-wave", "words": "verified", "voice": "verified",
                "seams": "verified", "representative": "verified",
            },
        }
        receipts = {"approved-first": self.receipt(), "representative": item}
        return receipts, release

    def test_adopted_edit_releases_only_authorized_native_ready_slots(self):
        receipts, release = self.authorized_representative()
        releases = {"speaker-a": release}
        for ready, expected in [(self.ready, ["long", "parallel"]), (["parallel"], ["parallel"])]:
            result = self.check(receipts, ready=ready, representative_releases=releases)
            self.assertEqual(result["eligible_slot_ids"], expected)
            self.assertEqual(result["groups"]["speaker-a"]["status"], "edited_representative_pass")
            self.assertEqual(result["groups"]["speaker-a"]["first_slot_id"], "approved-first")

    def test_explicit_representative_does_not_fall_back_to_passed_first(self):
        cases = [
            (None, None, "authorization"),
            ("release", {"target_slot_ids": ["long", "parallel"]}, "authorized targets"),
            ("release", {"target_slot_ids": ["long", "long"]}, "authorized targets"),
            ("release", {"slot_id": "parallel"}, "original group"),
            ("release", {"first_slot_id": "other-first"}, "original group"),
            ("release", {"voice_binding": "C139/Ryan/960903"}, "voice binding"),
            ("release", {"authority_ref": ""}, "authorization"),
            ("release", {"raw_sha256": "0" * 64}, "original WAV"),
            ("release", {"artifact_sha256": None}, "WAV digests"),
            ("receipt", {"adopted_version": "raw-v1"}, "adopted version"),
            ("receipt", {"adoption_ref": "different-receipt"}, "adopted version"),
            ("receipt", {"adopted_sha256": None}, "adopted version"),
            ("review", {"version": "raw-v1"}, "review is not bound"),
            ("review", {"artifact_sha256": "c" * 64}, "review is not bound"),
            ("review", {"words": "unverified"}, "verified count"),
            ("review", {"seams": "unverified"}, "verified count"),
            ("review", {"representative": "unverified"}, "verified count"),
            ("edited", {"count_basis": "text_estimate"}, "verified count"),
            ("edited", {"actual_ratio_bps": 9900}, "verified count"),
        ]
        for target, update, reason in cases:
            with self.subTest(target=target, update=update):
                receipts, release = self.authorized_representative()
                item = receipts["representative"]
                if target is None:
                    release = None
                else:
                    {"release": release, "receipt": item, "review": release["review"],
                     "edited": item["edited"]}[target].update(update)
                result = self.check(receipts, representative_releases={"speaker-a": release})
                self.assertEqual(result["eligible_slot_ids"], ["parallel"])
                self.assertEqual(result["groups"]["speaker-a"]["status"], "awaiting_representative_evidence")
                self.assertIn(reason, result["groups"]["speaker-a"]["reason"])

    def test_original_representative_can_be_explicitly_designated_after_adoption(self):
        receipts, release = self.authorized_representative(source_status="meets_minimum")
        result = self.check(receipts, representative_releases={"speaker-a": release})
        self.assertEqual(result["eligible_slot_ids"], ["long", "parallel"])
        self.assertEqual(result["groups"]["speaker-a"]["status"], "representative_pass")
        receipts.pop("representative")
        result = self.check(receipts, representative_releases={"speaker-a": release})
        self.assertEqual(result["eligible_slot_ids"], ["parallel"])

    def test_known_defect_and_verified_count_mismatch_still_hold(self):
        for location in ("words", "verified_count"):
            receipts, release = self.authorized_representative()
            if location == "words":
                release["review"]["words"] = "defect"
            else:
                receipts["representative"]["edited"].update(unit_count=8, actual_ratio_bps=10666)
            result = self.check(receipts, representative_releases={"speaker-a": release})
            self.assertEqual(result["eligible_slot_ids"], ["parallel"])
            self.assertEqual(result["groups"]["speaker-a"]["status"], "repair_required")

    def business_reference(self, *, reference_only=False):
        receipts, release = self.authorized_representative(
            source_status="meets_minimum" if reference_only else "below_minimum")
        item = receipts["representative"]
        scope = dict(project_id="project", issue_id="issue", text_version="v2",
                     scene="audio.continuation-contract", owner_id="owner")
        for row in self.plan:
            row["continuation_scope"] = dict(scope)
        release.update(mode="approved_reference", scope=scope, owner_ref="owner-acceptance",
                       authorization_status="approved", maximum_attempts=1,
                       reference_use="reference_only" if reference_only else "adopted")
        release["review"] = dict(version=release["version"], artifact_sha256=release["artifact_sha256"],
                                 reference="approved-listening", overall="accepted")
        selected = item["raw" if reference_only else "edited"]
        selected["count_basis"] = "text_estimate"
        if reference_only:
            item.update(reference_sha256=release["artifact_sha256"], reference_version=release["version"],
                        reference_ref="owner-reference", adopted_sha256="d" * 64, adopted_version="old-v1")
            release["reference_ref"] = "owner-reference"
            del release["adoption_ref"]
        return receipts, release

    def test_explicit_overall_acceptance_permits_adopted_or_reference_only_with_measured_floor(self):
        for reference_only in (False, True):
            with self.subTest(reference_only=reference_only):
                receipts, release = self.business_reference(reference_only=reference_only)
                item = receipts["representative"]
                state = self.check(receipts, representative_releases={"speaker-a": release})
                self.assertEqual(state["groups"]["speaker-a"]["status"], "approved_reference_pass")
                self.assertEqual(state["eligible_slot_ids"], ["long", "parallel"])
                state = self.check(receipts, ready=["short"], representative_releases={"speaker-a": release})
                self.assertEqual(state["eligible_slot_ids"], [])
                if reference_only:
                    self.assertEqual(item["adopted_sha256"], "d" * 64)

    def test_business_reference_requires_original_scope_owner_and_single_attempt(self):
        for delta in (
            {"authorization_status": "withdrawn"}, {"revoked": True}, {"withdrawn": True},
            {"owner_ref": ""}, {"maximum_attempts": 2}, {"maximum_attempts": True},
            {"reference_use": "unbound"}, {"authority_ref": ""}, {"mode": "unknown"},
            {"scope": {"scene": "audio.targeted-rework"}}, {"target_slot_ids": ["long", "short", "long"]},
        ):
            with self.subTest(delta=delta):
                receipts, release = self.business_reference()
                release.update(delta)
                actual = self.check(receipts, representative_releases={"speaker-a": release})
                self.assertEqual(actual["eligible_slot_ids"], ["parallel"])
                self.assertEqual(actual["groups"]["speaker-a"]["status"], "awaiting_representative_evidence")
        receipts, release = self.business_reference()
        self.plan[2]["continuation_scope"]["owner_id"] = "different-owner"
        self.assertEqual(self.check(receipts, representative_releases={"speaker-a": release})["eligible_slot_ids"],
                         ["parallel"])

    def test_overall_acceptance_cannot_erase_known_defect_or_lower_current_pace(self):
        for change in ("known_defect", "low_pace", "old_measurement", "different_reference", "unclear_choice"):
            with self.subTest(change=change):
                receipts, release = self.business_reference(reference_only=True)
                item = receipts["representative"]
                if change == "known_defect":
                    release["review"]["words"] = "defect"
                elif change == "low_pace":
                    item["raw"].update(effective_frames=1200, actual_ratio_bps=7500)
                elif change == "old_measurement":
                    item["raw"]["standard"] = {**self.spec, "minimum_ratio_bps": 8000}
                elif change == "different_reference":
                    item["reference_sha256"] = "f" * 64
                else:
                    release["review"]["overall"] = "pending"
                result = self.check(receipts, representative_releases={"speaker-a": release})
                self.assertEqual(result["eligible_slot_ids"], ["parallel"])
                expected = "repair_required" if change in ("known_defect", "low_pace") else "awaiting_representative_evidence"
                self.assertEqual(result["groups"]["speaker-a"]["status"], expected)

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
