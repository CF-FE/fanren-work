"""Freeze an independently reviewed Fanren cover through the Decision Service adapter."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


SCENE = "cover.internal_review"
PILOT_COMMANDS = ("pilot-recall", "pilot-register", "pilot-observe", "pilot-use", "pilot-flush")


def cover_snapshot(value):
    if value.get("scene") != SCENE:
        raise ValueError("wrong Fanren cover scene")
    if not isinstance(value.get("origin"), dict):
        raise ValueError("the original Multica issue and parent comment are required")
    facts = value.get("facts")
    if not isinstance(facts, dict):
        raise ValueError("facts must contain the verified source and review observations")
    for name in ("source_binding_verified", "same_source_verified", "independent_review_verified",
                 "series_reference_verified", "mandatory_checks_pass"):
        if name in facts and facts[name] is not None and type(facts[name]) is not bool:
            raise ValueError(f"{name} must be a Boolean or absent when unknown")
    if facts.get("sample_px") is not None and type(facts["sample_px"]) is not int:
        raise ValueError("sample_px must be the actual integer export width")
    choices = value.get("choices")
    if not isinstance(choices, list) or any(
        not isinstance(item, dict) or item.get("candidate_id") not in ("adopt", "revise") for item in choices
    ):
        raise ValueError("cover choices must use the existing adopt or revise actions")
    return value


def project_snapshot(value):
    if value.get("scene") == "audio.targeted-rework":
        from audio_rework import snapshot
        return snapshot(value)
    return cover_snapshot(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--pilot-config", type=Path)
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("register")
    preview = subcommands.add_parser("preview")
    preview.add_argument("--draft-ref", required=True)
    subcommands.add_parser("pilot-recall").add_argument("--cursor")
    subcommands.add_parser("pilot-register")
    for name in PILOT_COMMANDS[2:]:
        subcommands.add_parser(name).add_argument("registration_id")
    args = parser.parse_args()
    if args.command in PILOT_COMMANDS:
        if args.offline or args.pilot_config is None:
            parser.error("the outcome pilot requires the enabled online host binding")
        from cover_outcome import Pilot, project_client
        import httpx
        import sqlite3
        try:
            binding, pilot = [json.loads(path.read_text()) for path in (args.config, args.pilot_config)]
            value = {} if args.command == "pilot-flush" else json.load(sys.stdin)
            if args.command in ("pilot-recall", "pilot-register"):
                project_snapshot(value["snapshot"])
            with project_client() as client:
                tool = Pilot(binding, args.checkpoint, pilot, client)
                if args.command == "pilot-recall":
                    output = tool.recall(value, args.cursor)
                elif args.command == "pilot-register":
                    output = tool.register(value)
                elif args.command == "pilot-flush":
                    output = {"delivery": tool.flush(args.registration_id)}
                else:
                    operation = tool.observe if args.command == "pilot-observe" else tool.use
                    output = operation(args.registration_id, value)
            print(json.dumps(output, ensure_ascii=False))
            return 0
        except (KeyError, ValueError, TypeError, OSError, sqlite3.Error, subprocess.SubprocessError, httpx.HTTPError) as error:
            if isinstance(error, httpx.HTTPError):
                parser.error("pilot service connection failed; retry the original checkpoint")
            parser.error(str(error))
    try:
        value = json.load(sys.stdin)
        if not isinstance(value, dict):
            raise ValueError("snapshot must be a JSON object")
        snapshot = project_snapshot(value)
    except ValueError as error:
        parser.error(str(error))
    command = [sys.executable, "-m", "decision_service.project_rules", "--config", str(args.config),
               "--checkpoint", str(args.checkpoint)]
    if args.offline:
        command.append("--offline")
    command.append(args.command)
    if args.command == "preview":
        command.extend(("--draft-ref", args.draft_ref))
    return subprocess.run(command, input=json.dumps(snapshot, ensure_ascii=False), text=True, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
