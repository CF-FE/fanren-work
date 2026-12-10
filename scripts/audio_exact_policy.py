"""Exact private-retake policy. One native ops-authored note is the mutable switch."""
import argparse
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess

POLICY_NAME = "audio-exact-policy.json"
EPISODE_NAME = "audio-episode-policy.json"


def native(spec, *args, body=None):
    token = os.environ.get("MULTICA_TOKEN", "")
    if not token.startswith("mat_"):
        raise ValueError("an authenticated native agent Run is required")
    cmd = [spec["cli"], "--server-url", spec["server"], "--workspace-id", spec["workspace_id"], *args, "--output", "json"]
    # Pin the client and server. The caller supplies only their own task token.
    proc = subprocess.run(cmd, input=body, env={**{k: os.environ[k] for k in ("HOME", "USERPROFILE", "SystemRoot", "TEMP", "TMP") if k in os.environ},
                          "MULTICA_TOKEN": token, "LANG": "en_US.UTF-8"}, encoding="utf-8", capture_output=True, timeout=20)
    if proc.returncode:
        raise ValueError("native operation failed: " + " ".join(args[:3]) + " (" + str(proc.returncode) + ")")
    return json.loads(proc.stdout)


def load_spec(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def content(spec, state):
    if "continuation" in spec:
        values = (state, spec["issue_id"], spec["continuation"], spec["sha256"])
        return "/note\n\nAUDIO-OPS-EPISODE/1 " + " ".join(values)
    return "/note\n\nAUDIO-OPS-POLICY/1 " + " ".join((state, spec["approval_request_id"], spec["slot_id"],
                                                   spec["artifact_version"], str(spec["limit"])))


def state(spec):
    team = native(spec, "squad", "get", spec["squad_id"])
    if spec.get("membership", "leader") == "member":
        member_ids = [row["member_id"] for row in team.get("member_preview", [])
                      if row.get("member_type") == "agent" and row.get("role") == "member"]
        appointed = spec["operator"] in member_ids
    else:
        appointed = team.get("leader_id") == spec["operator"]
    if not appointed or team.get("id") != spec["squad_id"] or team.get("archived_at") or team.get("workspace_id") != spec["workspace_id"]:
        raise ValueError("current ops appointment differs")
    rows = native(spec, "issue", "comment", "list", spec["issue_id"], "--thread", spec["control"], "--full")
    row, = (r for r in rows if r["id"] == spec["control"])
    if (row.get("deleted_at") or row["type"] != "comment" or row["issue_id"] != spec["issue_id"]
            or row["parent_id"] != spec["parent"] or row["author_type"] != "agent"
            or row["author_id"] != spec["operator"] or not row.get("source_task_id")):
        raise ValueError("original policy control has changed")
    if row["revision"] == 1:
        if row["source_task_id"] != spec["origin_run"]:
            raise ValueError("wrong policy creation Run")
    else:
        runs = native(spec, "issue", "runs", spec["issue_id"])
        if not any(r["id"] == row["source_task_id"] and r["issue_id"] == spec["issue_id"]
                   and r["workspace_id"] == spec["workspace_id"] and r["agent_id"] == spec["operator"] for r in runs):
            raise ValueError("wrong policy editing Run")
    for value in ("revoked", "published"):
        if row["content"].replace("\r\n", "\n") == content(spec, value):
            return value, row["revision"]
    raise ValueError("invalid policy control body")


def matches(spec, request, published):
    keys = ("workspace_id", "project_id", "issue_id", "approval_request_id", "slot_id", "artifact_version")
    return (published == "published" and type(request.get("limit")) is int and request["limit"] == 1
            and type(spec.get("limit")) is int and spec["limit"] == 1
            and all(request.get(key) == spec[key] for key in keys))


NATIVE_WHOLE_RETAKE_COORDINATES = frozenset((
    "workspace_id", "project_id", "issue_id", "prior_registration_id", "approval_ref", "artifact_version", "slot_id",
))
NATIVE_WHOLE_RETAKE_FIELDS = NATIVE_WHOLE_RETAKE_COORDINATES | {"limit"}


def permits_native_whole_retake(config, request):
    """Match the one protected whole-turn allowance, without coercion or defaults."""
    return (isinstance(config, dict) and isinstance(request, dict)
            and config.keys() == request.keys() == NATIVE_WHOLE_RETAKE_FIELDS
            and type(config["limit"]) is type(request["limit"]) is int and config["limit"] == request["limit"] == 1
            and all(type(config[key]) is type(request[key]) is str and config[key].strip()
                    and config[key] == request[key] for key in NATIVE_WHOLE_RETAKE_COORDINATES))


def ledger_key(spec, service=False):
    secret = (Path(spec["key_file"]).read_text(encoding="ascii").strip() if service
              else os.environ.get("FANREN_P005_OPS_KEY", ""))
    key = bytes.fromhex(secret)
    if len(key) != 32 or not hmac.compare_digest(hashlib.sha256(key).hexdigest(), spec["key_sha256"]):
        raise ValueError("missing dedicated Windows ops capability")
    return key


def signed_line(spec, value, revision, key):
    facts = [spec[k] for k in ("workspace_id", "project_id", "issue_id", "operator", "control")]
    if "continuation" in spec:
        facts.extend(("episode", spec["continuation"], spec["sha256"]))
    else:
        facts.extend(spec[k] for k in ("approval_request_id", "slot_id", "artifact_version", "limit"))
    payload = json.dumps([facts, value, revision], separators=(",", ":")).encode("ascii")
    tag = hmac.new(key, payload, hashlib.sha256).hexdigest()
    return f"{revision} {value} {tag}\n".encode("ascii")


def local_state(spec, key):
    current = ("revoked", 0)
    with Path(spec["ledger"]).open("rb") as stream:
        for line in stream:
            fields = line.split()
            if len(fields) != 3 or not fields[0].isdigit() or len(fields[0]) > 12:
                raise ValueError("invalid local policy audit")
            revision, value = int(fields[0]), fields[1].decode("ascii")
            if value not in ("revoked", "published") or not hmac.compare_digest(line, signed_line(spec, value, revision, key)):
                raise ValueError("unverified local policy audit")
            if revision > current[1]:
                current = (value, revision)
            elif revision == current[1] and value != current[0]:
                raise ValueError("conflicting policy revision")
    return current


def sync_local(spec, value, revision):
    # Win brokerless journal: the role has FILE_APPEND_DATA only. The parent,
    # existing bytes, service verification key and Python sources are admin-owned.
    from ctypes import wintypes
    key = ledger_key(spec)
    current = local_state(spec, key)
    if current == (value, revision):
        return
    if revision <= current[1]:
        raise ValueError("stale native policy revision")
    data = signed_line(spec, value, revision, key)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(spec["ledger"], 0x4, 1, None, 3, 0x80000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    count = wintypes.DWORD()
    try:
        if not kernel.WriteFile(wintypes.HANDLE(handle), data, len(data), ctypes.byref(count), None) or count.value != len(data):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))
    if local_state(spec, key) != (value, revision):
        raise ValueError("local policy update not confirmed")


def permits(config, request):
    path = config.get("exact_policy_file")
    if path:
        spec = load_spec(path)
        if request["issue_id"] == spec["issue_id"]:
            # Always mask an older broad grant for the enrolled issue, even after revocation.
            if not matches(spec, request, "published"):
                return False
            if "key_file" in spec:
                value, revision = local_state(spec, ledger_key(spec, service=True))
                if request.get("win_policy_revision") != revision:
                    return False
            else:
                value, _ = state(spec)
            return matches(spec, request, value)
    return request["issue_id"] in config.get("execution_issues", ())


def episode_binding(spec):
    workspace = Path(spec["workspace_root"]).resolve(strict=True)
    entry = (workspace / spec["continuation"]).resolve(strict=True)
    if not entry.is_relative_to(workspace) or hashlib.sha256(entry.read_bytes()).hexdigest() != spec["sha256"]:
        raise ValueError("pinned episode continuation differs from the staged binding")
    return {key: spec[key] for key in ("continuation", "sha256")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "publish", "revoke", "check"))
    parser.add_argument("--episode", action="store_true", help="use the staged single-episode binding")
    parser.add_argument("--slot")
    parser.add_argument("--version")
    args = parser.parse_args()
    if args.episode and args.operation == "check":
        parser.error("episode bindings use status; check verifies exact tickets")
    config_path = Path(__file__).resolve().with_name(EPISODE_NAME if args.episode else POLICY_NAME)
    spec = load_spec(config_path)
    binding = episode_binding(spec) if args.episode else None
    episode_key = ledger_key(spec) if args.episode else None
    value, revision = state(spec)
    if args.operation in ("publish", "revoke"):
        if os.environ.get("MULTICA_AGENT_ID") != spec["operator"]:
            raise ValueError("only the appointed ops role can change this policy")
        runs = native(spec, "issue", "runs", spec["issue_id"], "--active")
        if not any(r["id"] == os.environ.get("MULTICA_TASK_ID") and r["agent_id"] == spec["operator"]
                   and r["issue_id"] == spec["issue_id"] and r["status"] == "running" for r in runs):
            raise ValueError("an active original-card ops Run is required")
        wanted = {"publish": "published", "revoke": "revoked"}[args.operation]
        if value != wanted:
            native(spec, "issue", "comment", "update", spec["control"], "--expected-revision", str(revision),
                   "--content-stdin", body=content(spec, wanted))
        value, revision = state(spec)
        if value != wanted:
            raise ValueError("policy transition not confirmed")
        if "ledger" in spec:
            sync_local(spec, value, revision)
    report = {"state": value, "revision": revision, "control": spec["control"]}
    if args.operation == "check":
        if args.slot is None or args.version is None:
            parser.error("check requires --slot and --version")
        request = dict(spec, slot_id=args.slot, artifact_version=args.version)
        if "ledger" in spec:
            confirmed = local_state(spec, ledger_key(spec))
            report["host_revision"] = confirmed[1]
            report["policy_permits"] = confirmed == (value, revision) and matches(spec, request, confirmed[0])
        else:
            report["policy_permits"] = permits({"exact_policy_file": str(config_path)}, request)
    if args.episode:
        confirmed = local_state(spec, episode_key)
        report.update(binding=binding, host_state=confirmed[0], host_revision=confirmed[1],
                      active=confirmed == ("published", revision) and value == "published")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
