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


def requires_audio_authorization(snapshot):
    from audio_rework import BUDGET, SCENE as AUDIO_SCENE
    return snapshot["scene"] == AUDIO_SCENE and any(key in snapshot["facts"] for key in (*BUDGET, "speed_adjustments"))



def ordinary_audio_history(rules, snapshot):
    from audio_rework import SCENE as audio_scene, project_history_enabled, with_project_history
    from decision_service.project_rules import Site, stable_id

    if snapshot["scene"] != audio_scene:
        return None
    site = Site.model_validate(snapshot)
    if not project_history_enabled(rules, site):
        return None
    with rules.transaction() as conn:
        identifier = stable_id("registration", site.identity())
        return with_project_history(conn, identifier, site.model_dump(), snapshot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--pilot-config", type=Path)
    subcommands = parser.add_subparsers(dest="command", required=True)
    register = subcommands.add_parser("register")
    register.add_argument("--recall-only", action="store_true")
    register.add_argument("--cursor")
    register.add_argument("--outcome-source", help="Selected registration UUID and observation revision, separated by :")
    register.add_argument("--require-outcome", action="store_true")
    subcommands.add_parser("record").add_argument("registration_id")
    subcommands.add_parser("flush").add_argument("--registration-id")
    subcommands.add_parser("audio-approval-check")
    subcommands.add_parser("audio-speed-ticket").add_argument("registration_id")
    preview = subcommands.add_parser("preview")
    preview.add_argument("--draft-ref", required=True)
    subcommands.add_parser("pilot-recall").add_argument("--cursor")
    subcommands.add_parser("pilot-register")
    for name in PILOT_COMMANDS[2:]:
        subcommands.add_parser(name).add_argument("registration_id")
    args = parser.parse_args()
    pilot_requested = args.command in PILOT_COMMANDS
    online = not args.offline and args.pilot_config is not None
    if pilot_requested or args.command in ("audio-speed-ticket", "audio-approval-check") or (online and args.command in ("register", "record", "flush")):
        if not online:
            parser.error("the outcome pilot requires the enabled online host binding")
        from cover_outcome import Pilot, project_client
        import httpx
        import sqlite3
        try:
            binding, pilot = [json.loads(path.read_text(encoding="utf-8")) for path in (args.config, args.pilot_config)]
            value = {} if args.command in ("pilot-flush", "flush", "audio-speed-ticket") else json.load(sys.stdin)
            if args.command in ("pilot-recall", "pilot-register"):
                project_snapshot(value["snapshot"])
            with project_client() as client:
                tool = Pilot(binding, args.checkpoint, pilot, client, read_only=args.command in ("audio-speed-ticket", "audio-approval-check"))
                if args.command == "audio-speed-ticket":
                    output = {"audio_speed_ticket": tool.speed_ticket(args.registration_id)}
                elif args.command == "audio-approval-check":
                    project_snapshot(value["snapshot"])
                    output = tool.audio_approval_check(value)
                    print(json.dumps(output, ensure_ascii=False))
                    return 2 if output["status"] == "blocked" else 0
                elif args.command == "pilot-recall":
                    output = tool.recall(value, args.cursor)
                elif args.command == "pilot-register":
                    output = tool.register(value)
                elif args.command == "pilot-flush":
                    output = {"delivery": tool.flush(args.registration_id)}
                elif args.command == "register":
                    snapshot = project_snapshot(value)
                    source = None
                    if args.outcome_source is not None:
                        key, revision = args.outcome_source.rsplit(":", 1)
                        source = {"project_id": snapshot["project_id"], "registration_id": key, "revision": int(revision)}
                    business = tool.business_input(snapshot, source)
                    if args.recall_only and business is not None:
                        output = tool.recall(business, args.cursor)
                    elif args.recall_only or ((source is not None or args.require_outcome) and business is None):
                        raise ValueError("a valid new original preparation is required for outcome recall")
                    elif business is None:
                        if requires_audio_authorization(snapshot):
                            raise ValueError("scoped audio authorization requires its original preparation and online target")
                        staged = ordinary_audio_history(tool.rules, snapshot)
                        if staged is None:
                            return original(args, snapshot)
                        output = tool.rules.register(staged)
                        delivery = tool.rules.flush(client, retry_feedback=True)
                        if output["registration_id"] is not None:
                            output = tool.rules.inspect(output["registration_id"])
                        print(json.dumps({**output, "delivery": delivery}, ensure_ascii=False))
                        return 2 if delivery["pending"] else 0
                    else:
                        result = tool.register(business)
                        output = {**result["registration"], "direct_outcome": result["target_receipt"]}
                        if "audio_authorization" in result:
                            output["audio_authorization"] = result["audio_authorization"]
                elif args.command in ("record", "flush"):
                    if args.command == "flush":
                        output = tool.rules.flush(client, retry_feedback=True)
                        rc = 2 if output["pending"] else 0
                    else:
                        tool.check_audio_application(args.registration_id, value)
                        rc, raw_output = original(args, value, capture=True)
                        try:
                            output = json.loads(raw_output)
                        except ValueError:
                            output = None
                        if not isinstance(output, dict):
                            sys.stdout.write(raw_output)
                            return rc
                    if rc == 0:
                        try:
                            output["direct_outcome"] = tool.recover_outcomes(args.registration_id)
                        except (KeyError, ValueError, OSError, sqlite3.Error, subprocess.SubprocessError, httpx.HTTPError) as error:
                            output["direct_outcome"] = {"status": "pending",
                                "reason": type(error).__name__ if isinstance(error, httpx.HTTPError) else str(error)}
                    print(json.dumps(output, ensure_ascii=False))
                    return rc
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
        value = {} if args.command == "flush" else json.load(sys.stdin)
        if args.command in ("register", "preview"):
            if not isinstance(value, dict):
                raise ValueError("snapshot must be a JSON object")
            if args.command == "register" and (args.recall_only or args.outcome_source is not None or args.require_outcome):
                raise ValueError("outcome recall requires the enabled online host binding")
            value = project_snapshot(value)
            if args.command == "register" and requires_audio_authorization(value):
                raise ValueError("scoped audio authorization requires an online host binding")
            if args.command == "register":
                from audio_rework import SCENE as audio_scene
                if value["scene"] == audio_scene:
                    from decision_service.project_rules import ProjectRules

                    rules = ProjectRules(json.loads(args.config.read_text(encoding="utf-8")), args.checkpoint)
                    value = ordinary_audio_history(rules, value) or value
    except ValueError as error:
        parser.error(str(error))
    return original(args, value)


def original(args, value, *, capture=False):
    command = [sys.executable, "-m", "decision_service.project_rules", "--config", str(args.config),
               "--checkpoint", str(args.checkpoint)]
    if args.offline:
        command.append("--offline")
    command.append(args.command)
    if args.command == "preview":
        command.extend(("--draft-ref", args.draft_ref))
    if args.command == "record":
        command.append(args.registration_id)
    result = subprocess.run(command, input=json.dumps(value, ensure_ascii=False), text=True,
                            check=False, stdout=subprocess.PIPE if capture else None)
    if capture:
        return result.returncode, result.stdout
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
