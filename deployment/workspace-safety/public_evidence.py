"""One fixed publisher comparison, no caller URL, proxy, redirect or business writes."""
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
import attachment_scope as scope
from run_scope import Stop, require

PROJECT = "be3d81b3-9bbd-4b58-98f6-6180911cea96"
ISSUE = "01a290b1-99ac-7d23-8792-e895d62f0053"
AGENT = "57fee1c5-429c-4f28-86a6-1194def8b3bd"
UNTIL = datetime(2027, 1, 3, 3, 41, tzinfo=timezone.utc)
REV = "0c0e3051f131929182e2c023b9537f8b1c68adfe"
ROOT = "/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice/raw/" + REV + "/"
PINS = {
    "config.json": (4908, "17a07f527a1c25ea30b4e023a184482a23d3e279d697b1dc81b1bde498d29cf9"),
    "README.md": (57846, "64f65e809b51cc0c35f393fbbfcc2d735c0cb3fdbbc6f3fdc4a5e6ce55e9d088"),
}
SPEAKERS = ("eric", "dylan", "vivian", "ryan", "uncle_fu")


def fetch(name):
    require(name in PINS, "unknown_source")
    length, pin = PINS[name]
    # No default-context key logging, credential store, proxy lookup or automatic redirect.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_default_certs()
    conn = http.client.HTTPSConnection("huggingface.co", timeout=15, context=tls)
    try:
        conn.request("GET", ROOT + name)
        with conn.getresponse() as response:
            require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity"
                    and response.getheader("Content-Length", str(length)) == str(length), "source_response")
            data = response.read(length + 1)
            require(len(data) == length and scope.sha(data) == pin, "source_mismatch")
            return data
    finally:
        conn.close()


def grant(ctx, policy):
    require(datetime.now(timezone.utc) < UNTIL and policy["agent"] == AGENT and
            scope.context(policy, ctx["cwd"], ISSUE) == {k:v for k,v in ctx.items() if k != "temp"},
            "expired_or_foreign")
    trigger, _, spec = scope.delegation(ctx, policy, lambda *args:scope.native(ctx, *args),
                                        PROJECT, "PUBLISHER/1 ")
    require(spec == dict(agent=AGENT, project=PROJECT, issue=ISSUE,
                         items={k:v[1] for k,v in PINS.items()}), "wrong_publisher_grant")
    return trigger, scope.check_child(ctx["cwd"], ctx["temp"])


def audit(ctx, policy):
    trigger, key = grant(ctx, policy)
    config = scope.loads(fetch("config.json"))["talker_config"]["spk_id"]
    require(grant(ctx, policy) == (trigger, key), "changed_grant")
    lines = fetch("README.md").decode("utf8").splitlines()
    require(grant(ctx, policy) == (trigger, key), "changed_grant")
    rows = {}
    for index, line in enumerate(lines[155:161], 156):
        cols = [c.strip().strip("*`").lower() for c in line.strip().strip("|").split("|")]
        if cols[0] in SPEAKERS:
            require(cols[0] not in rows and len(cols) >= 3, "ambiguous_speaker")
            rows[cols[0]] = [index, line]
    require(lines[1].strip() == "license: apache-2.0" and set(rows) == set(SPEAKERS)
            and all(type(config[s]) is int for s in SPEAKERS), "unexpected_schema")
    result = dict(run=ctx["id"], trigger=trigger, temp_sha256=key, worktree=True,
                  revision=REV, verified_bytes_sha256=PINS, license_label=lines[1],
                  spk_id={s:config[s] for s in SPEAKERS}, model_card_rows=rows,
                  decision="review_required", execution_permitted=False)
    raw = json.dumps(result, separators=(",", ":"))
    require(len(raw) <= 2400, "report_too_large")
    return raw


def run():
    require(len(sys.argv) == 1 and os.name=="nt" and sys.flags.isolated and sys.dont_write_bytecode
            and tempfile._os is not os, "require_bound_dsh")
    policy = scope.loads((HERE/"binding.json").read_bytes())
    cwd = Path.cwd()
    ctx = scope.context(policy, cwd, ISSUE)
    tempfile.TMP_MAX = 4
    ctx["temp"] = Path(tempfile.mkdtemp(prefix=".review-", dir=cwd))
    require(scope.plain(ctx["temp"]).resolve(strict=True) == ctx["temp"], "redirected_temp")
    for k in ("TMPDIR", "TEMP", "TMP"):
        os.environ[k] = str(ctx["temp"])
    tempfile.tempdir = None
    return audit(ctx, policy)


if __name__ == "__main__":
    try:
        print(run())
    except (Stop, ValueError, TypeError, KeyError, IndexError, AttributeError, OSError,
            http.client.HTTPException, subprocess.SubprocessError) as exc:
        sys.exit("STOP " + (str(exc) if isinstance(exc, Stop) else type(exc).__name__))
