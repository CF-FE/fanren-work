"""Read-only command line for planning, measuring or checking a dialogue batch."""

import argparse
import json
from pathlib import Path
import sys

# Allow the same sibling module to be found with the host's isolated Python (-I).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_pace import eligible_slots, measure_wav
from audio_pace_policy import apply_policy, load_policy, plan_direction, with_listening_requirement


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    measure = commands.add_parser("measure", help="measure one version of a WAV")
    measure.add_argument("--standard", type=Path, required=True)
    measure.add_argument("--policy", type=Path, help="current project pace policy for a fresh measurement")
    measure.add_argument("--wav", type=Path, required=True)
    measure.add_argument("--units", type=int, required=True, help="unit count in the frozen text")
    measure.add_argument("--verified-units", type=int, help="independently established count for this WAV")
    plan = commands.add_parser("plan", help="draft pacing for a new or previously measured turn")
    plan.add_argument("--standard", type=Path, required=True)
    plan.add_argument("--policy", type=Path, required=True)
    plan.add_argument("--units", type=int, required=True)
    plan.add_argument("--intent", required=True)
    plan.add_argument("--wav", type=Path)
    plan.add_argument("--sha256")
    plan.add_argument("--retain-ms", type=int, default=200)
    replay = commands.add_parser("eligible", help="intersect pace evidence with native ready slots")
    replay.add_argument("--snapshot", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "plan":
            result = plan_direction(read_object(args.standard), load_policy(args.policy), args.units,
                                    args.intent, wav=args.wav, sha256=args.sha256, retain_ms=args.retain_ms)
        elif args.command == "measure":
            standard = read_object(args.standard)
            policy = load_policy(args.policy) if args.policy else None
            if policy is not None:
                standard = apply_policy(standard, policy)
            result = measure_wav(args.wav, standard=standard,
                                 frozen_units=args.units, verified_units=args.verified_units)
            if policy is not None:
                result = with_listening_requirement(result, policy)
        else:
            snapshot = read_object(args.snapshot)
            for field in ("plan", "ready_ids"):
                if not isinstance(snapshot.get(field), list):
                    raise ValueError(f"{field} must be a JSON array")
            for field in ("standard", "first_by_group", "receipts"):
                if not isinstance(snapshot.get(field), dict):
                    raise ValueError(f"{field} must be a JSON object")
            representatives = snapshot.get("representatives", {})
            if not isinstance(representatives, dict):
                raise ValueError("representatives must be a JSON object")
            releases = snapshot.get("representative_releases", {})
            if not isinstance(releases, dict):
                raise ValueError("representative_releases must be a JSON object")
            result = eligible_slots(snapshot["plan"], snapshot["ready_ids"], snapshot["first_by_group"],
                                    snapshot["receipts"], representatives=representatives,
                                    standard=snapshot["standard"], representative_releases=releases)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
