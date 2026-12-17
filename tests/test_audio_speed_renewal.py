from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
from types import SimpleNamespace
import json
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_speed_renewal import SPEED_METHOD, SPEED_UNIT, executed_speed_manifest, qualify
from audio_speed_slots import SpeedSlots, answer_ticket, request_ticket, verify_ticket_reply


class SpeedRenewalTest(unittest.TestCase):
    frozen = dict(reference_id="frozen-R1", reference_characters=1, reference_effective_frames=24000,
                  reference_sample_rate_hz=24000, measurement_unit=SPEED_UNIT, minimum_ratio_bps=9000,
                  slots=[dict(slot_id="T023_000_010", pronounced_han_characters=1),
                         dict(slot_id="T023_010_032", pronounced_han_characters=1)])
    execution_slots = [dict(slot_id="T023_000_010", job_id="job-one", sha256="b" * 64),
                       dict(slot_id="T023_010_032", reused_from="native:prior-slot", sha256="c" * 64)]

    def measurement(self):
        return {
            **{k: v for k, v in self.frozen.items() if k != "slots"},
            "method": SPEED_METHOD,
            "pronounced_han_characters": 2, "sample_rate_hz": 24000, "effective_frames": 80000,
            "artifact_sha256": "a" * 64,
            "segments": [
                {"slot_id": "T023_000_010", "sha256": "b" * 64, "pronounced_han_characters": 1,
                 "sample_rate_hz": 24000, "effective_frames": 48000},
                {"slot_id": "T023_010_032", "sha256": "c" * 64, "pronounced_han_characters": 1,
                 "sample_rate_hz": 24000, "effective_frames": 24000},
            ],
        }

    def test_only_failed_segments_get_one_more_attempt(self):
        details = self.measurement()
        result = qualify("整轮字速至少参考值90%，独立核实原词", "not_met", "fail", details,
                         ["sha256:" + "a" * 64, "sha256:" + "b" * 64, "sha256:" + "c" * 64],
                         ["sha256:" + "a" * 64], ["第一句。", "第二句。"], frozen=self.frozen,
                         execution_slots=self.execution_slots, execution_artifact_sha256="a" * 64)
        self.assertEqual(result["indexes"], [0])
        self.assertEqual(result["artifact_sha256"], "a" * 64)
        self.assertEqual(result["reuse"], {"1": "c" * 64})

    def test_frozen_method_and_single_slot_raw_artifact(self):
        digest = "a" * 64
        slot = dict(slot_id="T006_000_029", pronounced_han_characters=1)
        executed = [dict(slot_id=slot["slot_id"], sha256=digest, job_id="original-006")]
        refs = [f"sha256:{digest}"]
        for method in ("rms-dbfs-minus40-10ms-trim-outer-silence", "dbfs-minus45-trim-outer-silence"):
            frozen = dict(self.frozen, method=method, slots=[slot])
            measurement = dict(self.measurement(), method=method, pronounced_han_characters=1,
                               effective_frames=48000, segments=[
                                   dict(slot, sha256=digest, effective_frames=48000, sample_rate_hz=24000)])
            with self.subTest(method=method):
                def check(review):
                    return qualify("字速不低于参考值90%", "not_met", "fail", review, refs, refs, ["原句。"],
                                   frozen=frozen, execution_slots=executed, execution_artifact_sha256=digest)
                self.assertEqual(check(measurement)["slot_ids"], [slot["slot_id"]])
                with self.assertRaisesRegex(ValueError, "frozen threshold and measurement method"):
                    check(dict(measurement, method=SPEED_METHOD))
                with self.assertRaisesRegex(ValueError, "same measured time"):
                    check(dict(measurement, effective_frames=47000))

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
                    qualify(goal, outcome, defect, measurement, execution, good_refs[:1], ["一。", "二。"],
                            frozen=self.frozen, execution_slots=self.execution_slots, execution_artifact_sha256="a" * 64)

    def test_exact_frame_boundary_and_forged_reference_or_duplicate_slot(self):
        refs = ["sha256:" + ch * 64 for ch in "abc"]
        def checked(data):
            return qualify("整轮字速至少参考值90%", "not_met", "fail", data, refs, refs, ["一。", "二。"],
                           frozen=self.frozen, execution_slots=self.execution_slots, execution_artifact_sha256="a" * 64)
        self.assertEqual(checked(dict(self.measurement(), sample_rate_hz=89999, effective_frames=200000))["indexes"], [0])
        for data in [dict(self.measurement(), artifact_sha256="c" * 64),
                     dict(self.measurement(), sample_rate_hz=90000, effective_frames=200000),
                     dict(self.measurement(), sample_rate_hz=90001, effective_frames=200000),
                     dict(self.measurement(), measurement_unit="words/minute", reference_id="different"),
                     dict(self.measurement(), effective_frames=20000, actual_ratio_bps=8000),
                     dict(self.measurement(), segments=[self.measurement()["segments"][0]] * 2)]:
            with self.assertRaises(ValueError):
                checked(data)

    def test_retained_win_execution_labels_main_and_per_slot_actions_for_historic_reference(self):
        source = str(UUID(int=102))
        run = str(UUID(int=103))
        prior = SimpleNamespace(facts=dict(episode_id="11-06", transcript_revision="v1", segment_id="P023"))
        a, b, c = (char * 64 for char in "abc")
        actions = [f"{run}/11-06/v1/p023-split/{source}/r2/{slot['slot_id']}/generate_custom_voice/1"
                   for slot in self.frozen["slots"]]
        evidence = dict(registration_id=source, registration_revision=2, evidence_refs=[f"sha256:{a}", "package"],
                        api_actions=actions, wav_sha256=[b, c],
                        pace={"P023.wav": dict(sha256=a), "part1.wav": dict(sha256=b), "part2.wav": dict(sha256=c)})
        result = executed_speed_manifest(evidence, run, prior, source, self.frozen, True)
        self.assertEqual(result[0], a)
        self.assertEqual([slot["job_id"] for slot in result[1]], actions)
        self.assertEqual(result[2], [f"sha256:{a}", "package", f"sha256:{b}", f"sha256:{c}"])
        self.assertEqual(executed_speed_manifest(evidence, run, prior, source, self.frozen, False)[:2], (None, None))
        for false in [dict(evidence, api_actions=list(reversed(actions))), dict(evidence, registration_revision=3),
                      dict(evidence, wav_sha256=[c, b]), dict(evidence, evidence_refs=[f"sha256:{c}"])]:
            with self.subTest(false=false), self.assertRaises(ValueError):
                executed_speed_manifest(false, run, prior, source, self.frozen, True)
        with self.assertRaises(ValueError):
            executed_speed_manifest(evidence, str(UUID(int=104)), prior, source, self.frozen, True)

    @staticmethod
    def window(run_id, *, expired=False):
        now = datetime.now(timezone.utc)
        return dict(run_id=run_id, status="open", window_id="original-gpu-window",
                    not_before=(now-timedelta(minutes=2)).isoformat(),
                    expires_at=(now+timedelta(minutes=-1 if expired else 2)).isoformat())

    def test_win_ledger_never_claims_reused_or_unknown_previous_slot_twice(self):
        registration = str(UUID(int=101))
        ticket = dict(registration_id=registration, grant_id=str(UUID(int=100)), indexes=[0],
                      registration_revision=4, target_revision=2,
                      slot_ids=["slot-one", "slot-two"], window=self.window("native-run"),
                      scope=dict(max_generation_per_segment=1, segments=["一。", "二。"], voice_reference="C053"),
                      adjustments={"0": "只改首句句内停连"})
        with TemporaryDirectory() as directory:
            state = Path(directory) / "winslots.sqlite"
            runner = SpeedSlots(state, lambda _: ticket)
            with self.assertRaisesRegex(ValueError, "does not authorize"):
                runner.claim(registration, "slot-two")
            original_window = ticket["window"]
            ticket["window"] = self.window("native-run", expired=True)
            with self.assertRaisesRegex(ValueError, "expired"):
                runner.claim(registration, "slot-one")
            ticket["window"] = original_window
            from unittest.mock import patch
            mock_guard = patch("audio_speed_slots.protected", side_effect=lambda a, t, r, effect: effect())
            self.addCleanup(mock_guard.stop)
            mock_guard.start()
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: runner.claim(registration, "slot-one"), range(2)))
            self.assertEqual(sorted(result["status"] for result in results), ["claimed", "existing"])
            self.assertIsNone(next(x for x in results if x["status"] == "existing")["job_id"])
            runner.record_job(next(x for x in results if x["status"] == "claimed"), "original-win-job")
            self.assertEqual(SpeedSlots(state, lambda _: ticket).claim(registration, "slot-one")["job_id"], "original-win-job")
            self.assertEqual(SpeedSlots(state, lambda _: None).lookup(registration, ticket["grant_id"], 0)["job_id"],
                             "original-win-job")
            with self.assertRaisesRegex(ValueError, "does not match"):
                runner.record_job(results[0], "second-win-job")

    def test_win_ticket_is_read_through_current_original_mac_authority(self):
        expected = {"registration_id": str(UUID(int=123)), "workspace_id": str(UUID(int=1)),
                    "project_id": str(UUID(int=2)), "issue_id": str(UUID(int=3)), "unit_id": "11:P023",
                    "artifact_version": "v3", "run_id": str(UUID(int=4)), "comment_id": str(UUID(int=5))}
        query = request_ticket(expected)
        ticket = {k: v for k, v in expected.items() if k not in ("run_id", "comment_id")}
        allows = []
        window = self.window(expected["run_id"])
        def authorize(value, original):
            allows.append(value)
            self.assertEqual(original, ticket)
            return {"window": window}
        launcher = str(Path(__file__).resolve().with_name("fixture-run"))
        with patch("audio_speed_slots.subprocess.run", return_value=CompletedProcess(
            [], 0, stdout=json.dumps({"audio_speed_ticket": ticket})
        )) as command:
            reply = answer_ticket(query, expected, authorize, launcher)
            self.assertEqual(allows, [expected])
            self.assertEqual(verify_ticket_reply(query, reply), {**ticket, "window": window})
            with self.assertRaisesRegex(ValueError, "unexpected"):
                answer_ticket(dict(query, issue_id="other"), expected, authorize, launcher)
            command.assert_called_once()
            self.assertEqual(command.call_args.args[0], [launcher, "audio-speed-ticket", expected["registration_id"]])
        with self.assertRaisesRegex(ValueError, "not bound"):
            verify_ticket_reply(request_ticket(expected), reply)
