import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_rework import CHECKS, SCENE, scope, snapshot, verify


class AudioRework(unittest.TestCase):
    def setUp(self):
        self.facts = {"episode_id": "11-06", "segment_id": "P023", "transcript_revision": "v4",
                      "line_text": "冻结原词", "voice_reference": "C053", "defect_ref": "fixture:diagnosis",
                      "action_authorization_ref": "fixture:authorization", "scope_verified": True,
                      "defect_confirmed": True, "action_authorized": True,
                      "required_checks": ["target_defect"], "preservation_checks": ["voice"]}
        self.execution = {"audio_scope": scope(self.facts)}
        self.verification = {"audio_scope": scope(self.facts),
                             "checks": dict.fromkeys(CHECKS, "pass"), "outcome": "met"}

    def test_locked_episode_and_segment(self):
        body = {"scene": SCENE, "unit_id": "11-06:P023", "origin": {}, "facts": self.facts,
                "choices": [{"candidate_id": "retake-segment"}]}
        self.assertIs(snapshot(body), body)
        with self.assertRaisesRegex(ValueError, "stable episode"):
            snapshot({**body, "unit_id": "11-06:P013"})
        with self.assertRaisesRegex(ValueError, "limited"):
            snapshot({**body, "choices": [{"candidate_id": "retake-episode"}]})

    def test_keep_native_scope_across_rerecorded_versions(self):
        verify(self.facts, dict(self.facts), self.execution, self.verification)
        for field in ("segment_id", "voice_reference", "line_text", "action_authorization_ref"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "same frozen segment"):
                verify(self.facts, {**self.facts, field: "P013" if field == "segment_id" else "changed"},
                       self.execution, self.verification)

    def test_passing_technical_metrics_are_not_independent_listening(self):
        self.verification["checks"]["voice"] = "pending"
        with self.assertRaisesRegex(ValueError, "insufficient independent listening"):
            verify(self.facts, self.facts, self.execution, self.verification)
        self.verification["outcome"] = "pending"
        verify(self.facts, self.facts, self.execution, self.verification)

    def test_negative_requires_an_observed_failure(self):
        self.verification["outcome"] = "not_met"
        with self.assertRaisesRegex(ValueError, "insufficient independent listening"):
            verify(self.facts, self.facts, self.execution, self.verification)
        self.verification["checks"]["target_defect"] = "fail"
        verify(self.facts, self.facts, self.execution, self.verification)

    def test_checks_outside_the_frozen_target_cannot_overrule_it(self):
        self.verification["checks"].update(seams="pending", technical="fail")
        verify(self.facts, self.facts, self.execution, self.verification)
        self.verification["outcome"] = "not_met"
        with self.assertRaisesRegex(ValueError, "insufficient independent listening"):
            verify(self.facts, self.facts, self.execution, self.verification)
        self.verification["checks"]["voice"] = "fail"
        verify(self.facts, self.facts, self.execution, self.verification)
