"""Run a profiled Fanren cast entry with pace evidence and native-ledger protection."""

import argparse
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
from pathlib import Path
import re
import sys
from contextlib import redirect_stdout
from tempfile import TemporaryDirectory
from uuid import UUID
from wave import Error as WaveError
from zipfile import BadZipFile, ZipFile

# The authorized Windows launch uses Python isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_pace import measure_wav
from audio_pace_entry import guarded_dispatch, narrow
from audio_pace_policy import apply_policy, load_policy, with_listening_requirement


def load_json(path):
    return json.loads(path.read_bytes())


def pinned_entry(profile, name):
    binding = profile[name]
    path = Path(binding["path"]).resolve()
    content = path.read_bytes()
    if sha256(content).hexdigest() != binding["sha256"]:
        raise ValueError("native casting entry changed; check its original release")
    spec = spec_from_file_location("fanren_native_cast", path)
    module = module_from_spec(spec)
    exec(compile(content, str(path), "exec"), vars(module))
    scope = profile["scope"]
    if not {"issue_id", "text_version", "reading_list_sha256"} <= scope.keys():
        raise ValueError("profile must pin the issue, text version, and native reading list")
    if any(module.SCOPE.get(key) != value for key, value in scope.items()):
        raise ValueError("casting entry belongs to another frozen production scope")
    return module


def slot_id(unit):
    return unit["source_slot"]["id"]


def frozen_units(unit):
    return len(re.findall(r"[\u4e00-\u9fff]", unit["spoken_text"]))


class CastPace:
    """Read pace evidence from the established cast book and hash-bound reviews."""

    def __init__(self, profile, native, phase, policy):
        self.profile = profile
        self.native = native
        self.phase = phase
        self.policy = policy
        self.standard = apply_policy(profile["speed_standard"], self.policy)

    def reviewed(self, sid, variant, digest, total):
        path = self.profile.get("review_evidence_file")
        if not path or not Path(path).exists():
            return None, {"status": "unverified", "artifact_sha256": digest}
        source = load_json(Path(path))
        if source["scope"] != self.profile["scope"]:
            raise ValueError("pace review scope differs from frozen cast scope")
        row = source["slots"].get(sid, {}).get(variant)
        if not row or row["artifact_sha256"] != digest:
            return None, {"status": "unverified", "artifact_sha256": digest}
        UUID(row["review_comment_id"])
        UUID(row["reviewer_id"])
        status = row["completeness"]
        spoken_units = row.get("spoken_units")
        if status == "verified" and type(spoken_units) is int and spoken_units == total:
            return spoken_units, {"status": status, "artifact_sha256": digest, "reference": row["review_comment_id"]}
        return None, {"status": "defect" if status in ("defect", "verified") else "unverified",
                      "artifact_sha256": digest, "reference": row["review_comment_id"]}

    def pace(self, unit, item, variant):
        digest = item["sha256"]
        sid, total = slot_id(unit), frozen_units(unit)
        verified, status = self.reviewed(sid, variant, digest, total)
        if "archive" in item:
            with TemporaryDirectory(prefix="fanren-adopted-pace-") as folder:
                path = Path(folder) / "adopted.wav"
                with ZipFile(item["archive"]) as archive:
                    path.write_bytes(archive.read(item["member"]))
                row = measure_wav(path, standard=self.standard, frozen_units=total, verified_units=verified)
        else:
            row = measure_wav(Path(item["path"]), standard=self.standard, frozen_units=total,
                              verified_units=verified)
        if row["artifact_sha256"] != digest:
            raise ValueError(f"{sid} WAV changed after native reconciliation")
        return with_listening_requirement(row, self.policy), status

    def snapshot(self, ctx, complete, holds):
        representative_candidates = set(self.profile.get("representative_candidates", []))
        plan = [{"slot_id": slot_id(unit), "group": unit["identity_note"],
                 "frozen_units": frozen_units(unit),
                 "representative_candidate": slot_id(unit) in representative_candidates}
                for _, unit in sorted(ctx.units.items())]
        if self.phase == "continue" and representative_candidates - {row["slot_id"] for row in plan}:
            raise ValueError("representative candidates must come from the frozen native cast plan")
        occupied = set(complete) | {hold.get("source_slot") for hold in holds}
        ready = [] if None in occupied else [row["slot_id"] for row in plan if row["slot_id"] not in occupied]
        releases, receipts = {}, {}
        units = {slot_id(unit): unit for unit in ctx.units.values()}
        for sid, item in complete.items():
            raw, completeness = self.pace(units[sid], item, "raw")
            receipts[sid] = {"raw": raw, "edited": None, "completeness": completeness}
        if self.phase == "first":
            releases = {row["group"]: row["slot_id"] for row in plan}
        else:
            for proof in ctx.first_proof.values():
                releases[proof["character_id"]] = None
            if {row["group"] for row in plan} != releases.keys():
                raise ValueError("frozen continuation groups differ from native first-piece bindings")
            first_units = {slot_id(unit): unit for unit in ctx.origin.units.values()}
            for sid, proof in ctx.reused_first_pieces.items():
                raw, completeness = self.pace(first_units[sid], proof["raw"], "raw")
                edited, edited_completeness = self.pace(first_units[sid], proof["adopted"], "adopted")
                releases[proof["character_id"]] = sid
                receipts[sid] = {"raw": raw, "edited": edited,
                                 "completeness": completeness, "edited_completeness": edited_completeness,
                                 "adopted_sha256": proof["adopted"]["sha256"]}
        return {"plan": plan, "ready_ids": ready, "receipts": receipts, "first_by_group": releases,
                "standard": self.standard, "representatives": self.profile.get("representatives")}

    def attach(self):
        native = self.native
        inspect = native.inspect

        def inspect_with_pace(ctx, mode, turn=None, run_id=None):
            code, report = inspect(ctx, mode, turn, run_id)
            snapshot = self.snapshot(ctx, report["verified_complete"], report["unresolved"])
            snapshot["ready_ids"] = [slot_id(row) for row in report["plan"]]
            view = narrow(report["verified_complete"], snapshot)
            allowed = set(view["eligible_slot_ids"])
            report["plan"] = [row for row in report["plan"] if slot_id(row) in allowed]
            report["pace_gate"] = {**view, "policy": self.policy, "measurements": snapshot["receipts"]}
            if report["state"] == "READY":
                selected = slot_id(ctx.units[turn]) if turn else None
                if (selected is not None and selected not in allowed) or not report["plan"]:
                    report.update(state="PACE_HOLD", reason="selected cast is awaiting pace release")
                    code = 1
            return code, report

        native.inspect = inspect_with_pace
        native.custom.dispatch = guarded_dispatch(native.custom, self.snapshot, slot_id)

    def execute(self, args):
        self.attach()
        stdout = StringIO()
        with redirect_stdout(stdout):
            code = self.native.main(args)
        report = json.loads(stdout.getvalue())
        # Existing native workers return one terminal receipt. Reconcile the
        # current original ledger after claim and publish the new measured WAV.
        if args[0] == "run" and report["state"] == "PRODUCED":
            try:
                _, observed = self.native.inspect(self.native.load(), "resume")
                report["pace_gate"] = observed["pace_gate"]
                report["plan"] = observed["plan"]
            except (KeyError, OSError, TypeError, ValueError, RuntimeError, WaveError, BadZipFile, EOFError) as exc:
                report["pace_evidence_pending"] = str(exc)
                report["plan"] = []
        return code, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("phase", choices=["first", "continue"])
    parser.add_argument("mode", choices=["check", "resume", "slot", "run"])
    parser.add_argument("args", nargs="*")
    args = parser.parse_args(argv)
    try:
        profile = load_json(args.profile)
        script_dir = Path(__file__).resolve().parent
        source_policy = script_dir.parent / "workflows" / "pace" / "project-policy.json"
        policy = load_policy(source_policy if source_policy.is_file() else script_dir / "project-policy.json")
        native = pinned_entry(profile, args.phase)
        cast = CastPace(profile, native, args.phase, policy)
        code, report = cast.execute([args.mode, *args.args])
        print(json.dumps(report, ensure_ascii=True))
        return code
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, WaveError, BadZipFile, EOFError) as exc:
        print(json.dumps({"state": "PACE_ENTRY_BLOCKED", "reason": str(exc)}, ensure_ascii=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
