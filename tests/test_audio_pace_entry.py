"""A low first piece can only admit its original representative at claim time."""

from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_pace import measure_wav
from audio_pace_entry import guarded_dispatch, narrow

STANDARD = {
    "unit": "units",
    "reference_id": "fixture",
    "reference_units": 10,
    "reference_effective_frames": 1000,
    "reference_sample_rate_hz": 1000,
    "minimum_ratio_bps": 9000,
    "detector": {"kind": "sample_peak", "threshold_pcm16": "184"},
}


def plan_row(sid, group, count):
    return {"slot_id": sid, "group": group, "frozen_units": count, "representative_candidate": True}


def measure(folder, file, frames):
    path = Path(folder) / file
    with wave.open(str(path), "wb") as target:
        target.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
        target.writeframes(b"\xfa\x00" * frames)
    return measure_wav(path, standard=STANDARD, frozen_units=10)


class PaceEntryTest(unittest.TestCase):
    def test_readiness_and_guarded_selected_slot_are_consistent(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = measure(folder, "raw.wav", 1500)
            edited = measure(folder, "edited.wav", 1000)
        state = {
            "plan": [plan_row("medium", "slow", 10), plan_row("later", "slow", 12),
                     plan_row("independent", "independent", 10)],
            "ready_ids": ["medium", "later", "independent"],
            "first_by_group": {"slow": "first"},
            "receipts": {"first": {"raw": raw, "edited": edited, "adopted_sha256": edited["artifact_sha256"]}},
            "standard": STANDARD,
        }

        def snapshot(_ctx, complete, holds):
            self.assertTrue(lock.in_lock)
            excluded = set(complete) | {hold["source_slot"] for hold in holds}
            return {**state, "ready_ids": [sid for sid in state["ready_ids"] if sid not in excluded]}

        event = []
        lock = SimpleNamespace(in_lock=False)
        complete = {}
        native = SimpleNamespace(slot_id=lambda _ctx, turn: turn, reconcile=lambda _ctx: (complete, []))

        def dispatch(ctx, turn, _run_id):
            lock.in_lock = True
            try:
                ledger, holds = native.reconcile(ctx)
                if turn not in ledger and not holds:
                    event.append(turn)
                    ledger[turn] = {"original_run": "fixture"}
                    status = "PRODUCED"
                else:
                    status = "SKIPPED" if turn in ledger else "HOLD"
                return 0, {"state": status, "plan": list(state["ready_ids"])}
            finally:
                lock.in_lock = False

        native.dispatch = dispatch
        entry = guarded_dispatch(native, snapshot, str)
        self.assertEqual(narrow({}, state)["eligible_slot_ids"], ["medium", "independent"])
        _, report = entry(None, "later", "first-run")
        self.assertEqual(report["state"], "HOLD")
        self.assertEqual(report["plan"], ["medium", "independent"])
        self.assertEqual(event, [])
        self.assertEqual(entry(None, "independent", "first-run")[1]["state"], "PRODUCED")
        self.assertEqual(entry(None, "medium", "second-run")[1]["state"], "PRODUCED")
        self.assertEqual(entry(None, "medium", "different-run")[1]["state"], "SKIPPED")
        self.assertEqual(event, ["independent", "medium"])


    def test_representative_acceptance_is_rechecked_inside_native_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = measure(folder, "raw.wav", 1500)
            edited = measure(folder, "edited.wav", 1000)
        edited["count_basis"] = "verified_performance"
        voice = "role/Ryan/960901"
        evidence = {
            "raw": raw, "edited": edited, "adopted_sha256": edited["artifact_sha256"],
            "adopted_version": "r2", "adoption_ref": "original-adoption", "voice_binding": voice,
        }
        review = {"version": "r2", "artifact_sha256": edited["artifact_sha256"], "reference": "original-review",
                  "words": "verified", "voice": "verified", "seams": "verified", "representative": "verified"}
        release = {"slot_id": "anchor", "first_slot_id": "first", "target_slot_ids": ["next"],
                   "version": "r2", "raw_sha256": raw["artifact_sha256"],
                   "artifact_sha256": edited["artifact_sha256"], "adoption_ref": "original-adoption",
                   "authority_ref": "original-group-authorization", "voice_binding": voice, "review": review}
        view = {
            "plan": [dict(plan_row(i, "role", 10), voice_binding=voice) for i in ("anchor", "next", "outside")],
            "ready_ids": ["next", "outside"], "first_by_group": {"role": "first"},
            "receipts": {"anchor": evidence}, "standard": STANDARD, "representative_releases": {"role": release},
        }
        locked = False
        claims = []
        native = SimpleNamespace(slot_id=lambda _ctx, turn: turn, reconcile=lambda _ctx: ({}, []))

        def snapshot(*_):
            self.assertTrue(locked)
            return view

        def dispatch(ctx, turn, _run_id):
            nonlocal locked
            locked = True
            try:
                _complete, holds = native.reconcile(ctx)
                if not holds:
                    claims.append(turn)
                return 0, {"state": "HOLD" if holds else "PRODUCED"}
            finally:
                locked = False

        native.dispatch = dispatch
        eligible = guarded_dispatch(native, snapshot, str)
        self.assertEqual(narrow({}, view)["eligible_slot_ids"], ["next"])
        review["seams"] = "unverified"
        self.assertEqual(eligible(None, "next", "r1")[1]["state"], "HOLD")
        review["seams"] = "verified"
        self.assertEqual(eligible(None, "outside", "r1")[1]["state"], "HOLD")
        self.assertEqual(eligible(None, "next", "r1")[1]["state"], "PRODUCED")
        self.assertEqual(claims, ["next"])


if __name__ == "__main__":
    unittest.main()
