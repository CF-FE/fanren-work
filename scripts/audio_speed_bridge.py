"""Mac/Win entry for the original Fanren supervised SSH audio route."""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ENTRY = Path(__file__).resolve()
sys.path.insert(0, str(HERE))  # This entry and its sibling modules are installed together by the host publisher.
from audio_exact_policy import (episode_binding, ledger_key, load_spec, local_state, permits as permits_private_retake,
                                permits_native_whole_retake, state as native_policy_state)
from audio_speed_slots import (SITE_KEYS, action_key, answer_ticket, check_request, check_window,
                               request_ticket, valid_uuid, verify_ticket_reply)

BRIDGE_SHA = "45901b3b7899c106d1848cf9b2056e67c1b7f2f54c369ee13e206f6d311e7ec7"
REQUEST = b"FANREN_AUDIO_SPEED_REQUEST_V1 "
RESPONSE = b"FANREN_AUDIO_SPEED_RESPONSE_V1 "
WINDOW_MARKER = "FANREN-GPU-WINDOW-V1"
RESOURCE = "win-work/GPU0"
ERRORS = (KeyError, ValueError, TypeError, OSError, RuntimeError, AttributeError, IndexError, sqlite3.Error,
          subprocess.SubprocessError)


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, digest):
    data = path.read_bytes()
    need(sha256(data).hexdigest() == digest, "installed supervisor or authority bridge pin changed")
    module = module_from_spec(spec_from_file_location(path.stem, path))
    exec(compile(data, str(path), "exec"), vars(module))
    return module


def transport(path):
    path = Path(path)
    need(path.is_absolute(), "use the installed original authority bridge")
    bridge = pinned(path, BRIDGE_SHA)
    bridge.REQUEST, bridge.RESPONSE = REQUEST, RESPONSE
    return bridge


def timestamp(value):
    dt = datetime.fromisoformat(value)
    need(dt.utcoffset() is not None, "native time requires an explicit timezone")
    return dt


def in_thread(row, rows, thread_id):
    seen = set()
    while row["id"] not in seen and not row.get("deleted_at"):
        if row["id"] == thread_id:
            return True
        seen.add(row["id"])
        row = rows.get(row.get("parent_id"))
        if row is None:
            break
    return False


def immutable(row):
    return (not row.get("deleted_at") and row["revision"] == 1
            and timestamp(row.get("updated_at") or row["created_at"]) == timestamp(row["created_at"]))


def unique_object(pairs):
    item = {}
    for key, value in pairs:
        need(key not in item, "duplicate field in native GPU window record")
        item[key] = value
    return item


def current_window(records, schedule, site, *, now=None):
    now = now if now is not None else datetime.now(timezone.utc)
    rows = {r["id"]: r for r in records if r["issue_id"] == schedule["issue_id"]}
    events = []
    for row in rows.values():
        if (row["author_type"], row["author_id"]) != ("agent", schedule["actor_id"]):
            continue
        content = row["content"].strip()
        if content.startswith(WINDOW_MARKER + "\n"):
            document = content.split("\n", 1)[1]
        else:
            _, sep, document = content.rpartition("\n" + WINDOW_MARKER + "\n")
            if not sep:
                continue
        if not in_thread(row, rows, schedule["thread_id"]):
            continue
        need(immutable(row), "edited schedule event cannot establish a GPU window")
        fields = json.loads(document, object_pairs_hook=unique_object)
        need(isinstance(fields, dict) and fields.get("resource") == RESOURCE, "invalid native GPU window record")
        created = timestamp(row["created_at"])
        need(created <= now and valid_uuid(row["id"]), "invalid native schedule event time or identity")
        events.append((created, row["id"], fields))
    need(events, "no machine-readable GPU0 handoff in the original scheduling thread")
    opened = None
    for created, identifier, event in sorted(events):
        status = event.get("status")
        if status == "open":
            opened = dict(event, window_id=identifier, schedule_created_at=created.isoformat())
        elif status in ("returned", "revoked", "expiry"):
            if opened is not None and event.get("window_id") == opened["window_id"]:
                if status == "expiry":
                    end = timestamp(event.get("expires_at"))
                    if opened.get("expires_at") is not None:
                        end = min(end, timestamp(opened["expires_at"]))
                    opened.update(expires_at=end.isoformat(), expiry_comment_id=identifier)
                else:
                    opened["status"] = status
        else:
            raise ValueError("unknown native GPU scheduling event")
    need(opened is not None and opened["status"] == "open", "the current original GPU window is closed")
    expected = ("issue_id", "registration_id", "target_revision", "run_id")
    need(all(opened.get(k) == site[k] for k in expected) and type(opened["target_revision"]) is int
         and isinstance(opened.get("slot_ids"), list) and site["slot_id"] in opened["slot_ids"],
         "the current GPU0 window belongs to a different native Run, registration or slot")
    check_window(opened, site["run_id"], now=now)
    return {**opened, "schedule_issue_id": schedule["issue_id"], "schedule_thread_id": schedule["thread_id"]}


def marker(site, window_id):
    need(valid_uuid(window_id), "the dispatch must bind the original GPU handoff comment")
    return (f'FANREN-AUDIO-SPEED-V1 {site["registration_id"]} r{site["target_revision"]} '
            f'{site["slot_id"]} {site["run_id"]} {window_id}')


def native(cli, workspace, *args):
    result = subprocess.run([cli, "--workspace-id", workspace, *args, "--output", "json"], stdin=subprocess.DEVNULL,
                            capture_output=True, encoding="utf-8", timeout=20)
    need(result.returncode == 0, "native Issue, Run or scheduling read failed")
    return json.loads(result.stdout)


def bind_owner(bridge, policy, site, note, run, window_id):
    bridge.ISSUE, bridge.OWNER = site["issue_id"], policy["owner_id"]
    bridge.authorize(note, run, site["comment_id"], site["run_id"], marker(site, window_id))
    need(immutable(note), "dispatch must be the original unedited owner comment")


def project_issue(cli, site, identifier):
    item = native(cli, site["workspace_id"], "issue", "get", identifier)
    need((item["id"], item["workspace_id"], item["project_id"]) == (identifier, site["workspace_id"], site["project_id"]),
         "native Issue is outside the project binding")


def check_execution_site(policy, site):
    native_retake = policy.get("audio_native_whole_retake")
    private = policy.get("private_approval") or {}
    issue = site["issue_id"]
    need(policy.get("enable_execution") is True
         or issue in private.get("execution_issues", ())
         or (permits_native_whole_retake(native_retake, native_retake)
             and all(native_retake[key] == site[key] for key in ("workspace_id", "project_id", "issue_id", "slot_id")))
         or (private.get("exact_policy_file") and load_spec(private["exact_policy_file"])["issue_id"] == issue),
         "new audio execution tickets are closed on this host")


def allow_execution(policy, issue, ticket):
    kind = ticket.get("ticket_kind", "speed_renewal")
    need(kind in ("speed_renewal", "private_retake", "native_whole_retake"), "unknown supervised audio authority type")
    if kind == "private_retake":
        scoped = policy.get("private_approval") or {}
        slots = ticket.get("slot_ids", [])
        request = dict(workspace_id=ticket.get("workspace_id"), project_id=ticket.get("project_id"),
                       issue_id=issue, approval_request_id=ticket.get("approval_request_id"),
                       slot_id=slots[0] if len(slots) == 1 else None, artifact_version=ticket.get("artifact_version"),
                       limit=ticket.get("scope", {}).get("max_generation_per_segment"),
                       win_policy_revision=ticket.get("win_policy_revision"))
        need(permits_private_retake(scoped, request)
             and ticket["unit_id"] not in scoped.get("protected_units", {}).get(issue, ()),
             "private retake execution is closed for this original work unit")
        episode_path = scoped.get("episode_policy_file")
        if episode_path:
            spec = load_spec(episode_path)
            if issue == spec["issue_id"]:
                need((ticket.get("workspace_id"), ticket.get("project_id")) == (spec["workspace_id"], spec["project_id"])
                     and policy["episodes"].get(issue) == episode_binding(spec),
                     "protected episode manifest differs from the installed binding")
                confirmed = local_state(spec, ledger_key(spec, service=True))
                need(confirmed[0] == "published" and type(ticket.get("win_episode_revision")) is int
                     and ticket["win_episode_revision"] == confirmed[1],
                     "Win supervisor episode binding is inactive or stale")
    elif kind == "native_whole_retake":
        slots, indexes, scope = (ticket.get(key) for key in ("slot_ids", "indexes", "scope"))
        need(isinstance(slots, list) and len(slots) == 1 and isinstance(indexes, list) and len(indexes) == 1
             and type(indexes[0]) is int and indexes[0] == 0 and isinstance(scope, dict),
             "native whole retake requires one original slot at index zero")
        source, text = ticket.get("approval_ref"), scope.get("line_text")
        request = dict(workspace_id=ticket.get("workspace_id"), project_id=ticket.get("project_id"),
                       issue_id=ticket.get("issue_id"), prior_registration_id=ticket.get("prior_registration_id"),
                       approval_ref=source, slot_id=slots[0], artifact_version=ticket.get("artifact_version"),
                       limit=scope.get("max_generation_per_segment"))
        need(request["issue_id"] == issue and permits_native_whole_retake(policy.get("audio_native_whole_retake"), request)
             and scope.get("action_authorization_ref") == source,
             "native whole retake does not match the protected source and slot")
        need(isinstance(text, str) and text.strip() and scope.get("segments") == [text]
             and ticket.get("adjustments") == {"0": None}
             and "retake_instruction" not in scope and "speed_adjustments" not in scope,
             "native whole retake must preserve the complete original text without instruction overrides")
    else:
        need(policy.get("enable_execution") is True, "new speed execution tickets are closed on this host")


def answer_live(bridge, policy, site, query):
    check_request(query, site)
    cli, run_id, owner = bridge.task_identity()
    need((run_id, owner) == (site["run_id"], policy["owner_id"]), "use the original live project-owner Run")
    workspace, project = (site[k] for k in ("workspace_id", "project_id"))
    current = native(cli, workspace, "project", "get", project)
    need((current["id"], current["workspace_id"], current["lead_type"], current["lead_id"]) ==
         (project, workspace, "agent", owner), "this Run is not owned by the current project lead")
    project_issue(cli, site, site["issue_id"])

    def authorize(_, ticket):
        allow_execution(policy, site["issue_id"], ticket)
        win_spec_path = (policy.get("private_approval") or {}).get("win_policy_file")
        if win_spec_path and ticket.get("ticket_kind") == "private_retake":
            win_spec = load_spec(win_spec_path)
            if site["issue_id"] == win_spec["issue_id"]:
                value, revision = native_policy_state(win_spec)
                need(value == "published", "Windows ops binding is revoked")
                ticket["win_policy_revision"] = revision
        episode_path = (policy.get("private_approval") or {}).get("win_episode_policy_file")
        if episode_path and ticket.get("ticket_kind") == "private_retake":
            spec = load_spec(episode_path)
            if site["issue_id"] == spec["issue_id"]:
                value, revision = native_policy_state(spec)
                need(value == "published", "Win supervisor episode binding is revoked")
                ticket["win_episode_revision"] = revision
        return live_proof(bridge, policy, site, cli, ticket)

    return answer_ticket(query, site, authorize, policy["launcher"])


def live_proof(bridge, policy, site, cli, ticket):
    workspace, owner = site["workspace_id"], policy["owner_id"]
    thread = ticket.get("thread_id")
    need(valid_uuid(thread) and ticket.get("producer_id") == owner, "ticket has no original producer or frozen thread")
    comments = native(cli, workspace, "issue", "comment", "list", site["issue_id"], "--thread", thread, "--full")
    rows = {r["id"]: r for r in comments if r["issue_id"] == site["issue_id"]}
    note = rows.get(site["comment_id"])
    need(note is not None and in_thread(note, rows, thread), "dispatch is outside the frozen original thread")
    schedule = policy["schedule"]
    need(all(valid_uuid(schedule[k]) for k in ("issue_id", "thread_id", "actor_id")), "invalid native schedule binding")
    project_issue(cli, site, schedule["issue_id"])
    windows = native(cli, workspace, "issue", "comment", "list", schedule["issue_id"], "--thread", schedule["thread_id"], "--full")
    runs = native(cli, workspace, "issue", "runs", site["issue_id"], "--active")
    run = next((item for item in runs if item["id"] == site["run_id"]), None)
    window = current_window(windows, schedule, site)
    bind_owner(bridge, policy, site, note, run, window["window_id"])
    return dict(window=window,
                comment={k: note.get(k) for k in (*bridge.NOTE_FIELDS, "created_at", "updated_at")},
                run={k: run[k] for k in bridge.RUN_FIELDS})


def win_exchange(bridge, site):
    query = request_ticket(site)
    sys.stdout.buffer.write(bridge.frame(REQUEST, query))
    sys.stdout.buffer.flush()
    return query, bridge.read_response()


def windows_command(policy, args):
    py, entry = (PureWindowsPath(policy[k]) for k in ("win_python", "win_entry"))
    need(py.is_absolute() and entry.is_absolute(), "use the existing host-pinned Win Python and bridge entry")
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"
    script = ("$ErrorActionPreference = 'Stop'\n$ProgressPreference = 'SilentlyContinue'\n"
              f"Set-Location -LiteralPath {quote(entry.parent)}\n"
              f"& {quote(py)} -I -B -X utf8 {quote(entry)} {' '.join(map(quote, args))}\nexit $LASTEXITCODE\n")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(script.encode("utf-16le")).decode("ascii")]


def relay(bridge, command, expected, read):
    def answer(line, bound, reader):
        query = bridge.parse_frame(line, REQUEST)
        check_request(query, bound)
        return bridge.frame(RESPONSE, reader(query))
    bridge.answer_query = answer
    return bridge.relay(command, expected, reader=read)


def site_args(args, policy):
    site = dict(workspace_id=policy["workspace_id"], project_id=policy["project_id"], issue_id=args.issue,
                registration_id=args.registration, target_revision=args.revision, slot_id=args.slot)
    action_key(site)
    return site


def win_main(args, policy, bridge):
    if args.action == "probe":
        query, reply = win_exchange(bridge, {"mode": "probe"})
        need(reply == {"request": query, "probe": True}, "bad read-only probe reply")
        print(json.dumps({"probe": "ok", "bridge_sha256": BRIDGE_SHA, "ticket_read": False, "gpu": False}))
        return 0
    from audio_speed_supervisor import Supervisor
    site = site_args(args, policy)
    supervisor = Supervisor(policy, site)
    if args.action == "check":
        result = supervisor.check()
    elif args.action == "_worker":
        supervisor.worker()
        return 0
    else:
        need(os.environ.get("SSH_CONNECTION") and not sys.stdin.isatty() and not sys.stdout.isatty(),
             "execution requires the original non-PTY SSH channel")
        need(valid_uuid(args.run) and valid_uuid(args.comment), "expected original Run and dispatch comment UUID")
        expected = dict(site, run_id=args.run, comment_id=args.comment)

        def read():
            query, reply = win_exchange(bridge, expected)
            need(set(reply) == {"request", "ticket", "window", "comment", "run"}, "unexpected authority frame")
            ticket = verify_ticket_reply(query, reply)
            window = ticket["window"]
            bind_owner(bridge, policy, expected, reply["comment"], reply["run"], window["window_id"])
            need(ticket["producer_id"] == policy["owner_id"] and window["resource"] == RESOURCE
                 and (window["issue_id"], window["registration_id"], window["target_revision"]) ==
                 (site["issue_id"], site["registration_id"], site["target_revision"])
                 and site["slot_id"] in window["slot_ids"] and valid_uuid(window["window_id"]),
                 "native producer or scheduling evidence differs from the exact original claim")
            return ticket

        result = supervisor.submit(expected, read)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] not in ("reconcile", "terminal_rejected") else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("peer", choices=("mac", "win"))
    p.add_argument("action", choices=("probe", "check", "run", "_worker"))
    p.add_argument("issue", nargs="?")
    p.add_argument("registration", nargs="?")
    p.add_argument("revision", nargs="?", type=int)
    p.add_argument("slot", nargs="?")
    p.add_argument("comment", nargs="?")
    p.add_argument("--run")
    args = p.parse_args(argv)
    try:
        need(sys.flags.isolated and sys.dont_write_bytecode, "use managed Python with -I -B")
        policy = json.loads((HERE / "audio-speed-bridge.json").read_text(encoding="utf-8"))
        need(args.action == "probe" or all((args.issue, args.registration, args.revision, args.slot)),
             "provide the exact Issue, registration, target revision and native slot")
        bridge = transport(policy["authority_bridge"])
        if args.peer == "win":
            return win_main(args, policy, bridge)
        need(args.action != "_worker" and args.run is None, "Mac does not dispatch a worker or accept a supplied Run ID")
        host = policy["ssh_host"]
        need(isinstance(host, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@:-]*", host), "invalid authorized SSH alias")
        command = ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=15",
                   "-oServerAliveInterval=15", "-oServerAliveCountMax=2", "-oForwardAgent=no", "-oClearAllForwardings=yes", host]
        if args.action == "probe":
            return relay(bridge, [*command, *windows_command(policy, ["win", "probe"])], {"mode": "probe"},
                         lambda query: dict(request=query, probe=True))
        site = site_args(args, policy)
        remote = ["win", args.action, args.issue, args.registration, str(args.revision), args.slot]
        if args.action == "check":
            return subprocess.run([*command, *windows_command(policy, remote)], stdin=subprocess.DEVNULL,
                                  env=bridge.ssh_env(), timeout=45).returncode
        check_execution_site(policy, site)
        _, run, owner = bridge.task_identity()
        need(owner == policy["owner_id"] and valid_uuid(args.comment), "use the original project-owner Run and dispatch comment")
        expected = dict(site, run_id=run, comment_id=args.comment)
        return relay(bridge, [*command, *windows_command(policy, [*remote, args.comment, "--run", run])], expected,
                     lambda query: answer_live(bridge, policy, expected, query))
    except ERRORS as exc:
        print(f"Fanren speed bridge refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
