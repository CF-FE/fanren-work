from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
import json
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_speed_renewal import SPEED_METHOD, qualify
from audio_speed_slots import SpeedSlots, answer_ticket, request_ticket, verify_ticket_reply


class SpeedRenewalTest(unittest.TestCase):
    def measurement(self):
        return {
            "method": SPEED_METHOD,
            "minimum_ratio_bps": 9000,
            "actual_ratio_bps": 7000,
            "artifact_sha256": "a" * 64,
            "segments": [
                {"sha256": "b" * 64, "actual_ratio_bps": 5500},
                {"sha256": "c" * 64, "actual_ratio_bps": 9300},
            ],
        }

    def test_only_failed_segments_get_one_more_attempt(self):
        details = self.measurement()
        result = qualify("整轮字速至少参考值90%，独立核实原词", "not_met", "fail", details,
                         ["sha256:" + "a" * 64, "sha256:" + "b" * 64, "sha256:" + "c" * 64],
                         ["sha256:" + "a" * 64], ["第一句。", "第二句。"])
        self.assertEqual(result["indexes"], [0])
        self.assertEqual(result["artifact_sha256"], "a" * 64)
        self.assertEqual(result["reuse"], {"1": "c" * 64})

    def test_failure_must_be_direct_defect_with_frozen_speed_and_matching_asset(self):
        good = self.measurement()
        good_refs = ["sha256:" + ch * 64 for ch in "abc"]
        cases = [
            ("同句同声", "not_met", "fail", good, good_refs),
            ("整轮字速至少参考值90%", "not_met", "pass", good, good_refs),
            ("整轮字速至少参考值90%", "pending", "fail", good, good_refs),
            ("整轮字速至少参考值90%", "not_met", "fail", dict(good, minimum_ratio_bps=9500), good_refs),
            ("整轮字速至少参考值90%", "not_met", "fail", dict(good, actual_ratio_bps=9000), good_refs),
            ("整轮字速至少参考值90%", "not_met", "fail", dict(good, actual_ratio_bps=True), good_refs),
            ("整轮字速至少参考值90%", "not_met", "fail", good, good_refs[:1]),
            ("整轮字速至少参考值90%", "not_met", "fail", None, good_refs),
        ]
        for goal, outcome, defect, measurement, execution in cases:
            with self.subTest(goal=goal, outcome=outcome, defect=defect, measurement=measurement):
                with self.assertRaises(ValueError):
                    qualify(goal, outcome, defect, measurement, execution, good_refs[:1], ["一。", "二。"])

    def test_win_ledger_never_claims_reused_or_unknown_previous_slot_twice(self):
        registration = str(UUID(int=101))
        ticket = dict(registration_id=registration, grant_id=str(UUID(int=100)), indexes=[0],
                      registration_revision=4, target_revision=2,
                      scope=dict(max_generation_per_segment=1, segments=["一。", "二。"], voice_reference="C053"),
                      adjustments={"0": "只改首句句内停连"})
        with TemporaryDirectory() as directory:
            state = Path(directory) / "winslots.sqlite"
            runner = SpeedSlots(state, lambda _: ticket)
            with self.assertRaisesRegex(ValueError, "does not authorize"):
                runner.claim(registration, 1)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: runner.claim(registration, 0), range(2)))
            self.assertEqual(sorted(result["status"] for result in results), ["claimed", "existing"])
            self.assertIsNone(next(x for x in results if x["status"] == "existing")["job_id"])
            runner.record_job(next(x for x in results if x["status"] == "claimed"), "original-win-job")
            self.assertEqual(SpeedSlots(state, lambda _: ticket).claim(registration, 0)["job_id"], "original-win-job")
            with self.assertRaisesRegex(ValueError, "does not match"):
                runner.record_job(results[0], "second-win-job")

    def test_win_ticket_is_read_through_current_original_mac_authority(self):
        expected = {"registration_id": str(UUID(int=123)), "workspace_id": str(UUID(int=1)),
                    "project_id": str(UUID(int=2)), "issue_id": str(UUID(int=3)), "unit_id": "11:P023",
                    "artifact_version": "v3", "run_id": str(UUID(int=4)), "comment_id": str(UUID(int=5))}
        query = request_ticket(expected)
        ticket = {k: v for k, v in expected.items() if k not in ("run_id", "comment_id")}
        allows = []
        with patch("audio_speed_slots.subprocess.run", return_value=CompletedProcess(
            [], 0, stdout=json.dumps({"audio_speed_ticket": ticket})
        )) as command:
            reply = answer_ticket(query, expected, allows.append, "/managed/project/run")
            self.assertEqual(allows, [expected])
            self.assertEqual(verify_ticket_reply(query, reply), ticket)
            with self.assertRaisesRegex(ValueError, "unexpected"):
                answer_ticket(dict(query, issue_id="other"), expected, allows.append, "/managed/project/run")
            command.assert_called_once()
        with self.assertRaisesRegex(ValueError, "not bound"):
            verify_ticket_reply(request_ticket(expected), reply)
