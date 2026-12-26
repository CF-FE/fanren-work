"""CLOU-416 only. One JSON request per process. No user-selected endpoint."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import datetime

# Independent release pins (absolute Python bridge, SHA256, existing journal).
RELEASE = None
DEADLINE = datetime.fromisoformat("2027-01-02T22:10:00+08:00").timestamp()
SCOPE = dict(workspace="e25be43b-82b6-419d-9085-bb5c5700b1af",
             project="be3d81b3-9bbd-4b58-98f6-6180911cea96",
             issue="01a2b2bc-36e1-7b75-bd2b-3f8e455458dd",
             agent="956acca2-b8a6-4c52-92fa-3718de77abb7",
             reviewer="ebe008e0-c3bf-455a-856c-453dcd34d0bd",
             model="0c0e3051f131929182e2c023b9537f8b1c68adfe",
             purpose="QA-AUDIO-01", language="中文", engine="CustomVoice",
             cost=0, local_only=True, max_total=3)
SCRIPT = "8c0244c3da505f00e9a6b396c837a014d106d9992dc85ca237f4832331e88fb1"
PLAN = "da68406ee4eba8613b5042553ea19eab9db81604040a7ba1d8cc8537ae848e8c"
TEXT = ("212c00f42da45e19cdb8de054e7000a6dc48fa34a7181a66a5c8dc9f7deb1d08",
        "82a8931432e3a97edaf04723019d846146883698786f222cbf005c23d417be87")
ACTIONS = ("first", "batch", "revise")
DIRECTIONS = ("自然提议", "自然接话", "只在“先等一等”后延长停连，其余同版")


def require(condition):
    if not condition:
        raise PermissionError("unconfirmed")


def digest(value):
    require(isinstance(value, str) and len(value) == 64 and bytes.fromhex(value).hex() == value)
    return value


def identifier(value):
    require(str(uuid.UUID(value)) == value and uuid.UUID(value).int != 0)
    return value


def parse(request):
    n = ACTIONS.index(request["action"])
    i = min(n, 1)
    row, = request["turns"]
    expected = dict(turn_id=("QA101", "QA102")[i], character_id=("QA-A", "QA-B")[i],
                    text_sha256=TEXT[i], voice_version=("Vivian", "Ryan")[i],
                    variant="v2" if n == 2 else "v1",
                    contract_sha256=digest(row["contract_sha256"]),
                    prior_sha256=digest(row["prior_sha256"]) if n == 2 else None)
    require(request == dict(schema="fanren.audio-request/v1", action=ACTIONS[n],
                            operation=identifier(request["operation"]), turns=[expected],
                            script_sha256=SCRIPT, acceptance_sha256=PLAN,
                            manifest_sha256=digest(request["manifest_sha256"])))
    return n


def bridge(mode, binding):
    path, pin, _ = RELEASE
    program = Path(path)
    require(program.is_absolute() and program.resolve(strict=True) == program)
    require(hashlib.sha256(program.read_bytes()).hexdigest() == digest(pin))
    wire = json.dumps(dict(mode=mode, binding=binding)).encode()
    result = subprocess.run([sys.executable, "-B", "-I", "-S", str(program)],
                            input=wire, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=1500 if mode == "dispatch" else 15, check=True)
    reply = json.loads(result.stdout)
    require(reply["binding"] == binding)
    return reply


def check_terminal(reply):
    require(reply["state"] == "writer_returned" and reply["pending"] is False
            and reply["supervisor_final"] is True and type(reply["processes_after"]) is int
            and reply["processes_after"] == 0 and reply["used"] is True
            and type(reply["calls"]) is int and reply["calls"] == 1
            and isinstance(reply["receipt_ref"], str) and reply["receipt_ref"].strip())
    digest(reply["wav_sha256"])


def transact(db, request, n, recovery):
    op = request["operation"]
    if recovery:
        row = db.execute("SELECT binding,wav,receipt FROM attempts WHERE operation=?", (op,)).fetchone()
        require(row)
        binding = json.loads(row[0])
        require(binding["request"] == request and "job" in binding)
        reply = bridge("receipt", binding)
        check_terminal(reply)
        if row[1]:
            require((reply["wav_sha256"], reply["receipt_ref"]) == row[1:])
        return dict(state="evidence_only", operation=op, receipt_ref=reply["receipt_ref"],
                    wav_sha256=reply["wav_sha256"], retry_permitted=False)

    binding = dict(scope=SCOPE, request=request, direction=DIRECTIONS[n],
                   action="recording.rework" if n == 2 else "recording.produce")
    # A committed pending row fences every subsequent operation, even after a crash.
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT slot,binding,wav FROM attempts ORDER BY slot").fetchall()
        require([r[0] for r in rows] == list(range(n)) and all(r[2] for r in rows))
        if n == 2:
            old = json.loads(rows[1][1])["request"]["turns"][0]
            new = request["turns"][0]
            require(new["prior_sha256"] == rows[1][2] and
                    new["contract_sha256"] == old["contract_sha256"])
        db.execute("INSERT INTO attempts(slot,operation,binding) VALUES(?,?,?)",
                   (n, op, json.dumps(binding)))
    require(time.time() < DEADLINE)
    pre = bridge("preflight", binding)
    require(pre["authorized"] is True and pre["supervised"] is True and pre["licensed"] is True
            and pre["independent_pass"] is True and pre["active"] is True
            and pre["pending"] is False and pre["execution"] == op
            and type(pre["remaining"]) is int and pre["remaining"] == 1
            and type(pre["expires"]) is int and time.time() < pre["expires"] <= DEADLINE)
    binding.update(run=identifier(pre["run"]), job=identifier(pre["job"]),
                   supervisor=identifier(pre["supervisor"]), subject_sha256=digest(pre["subject_sha256"]),
                   expires=pre["expires"])
    require(binding["supervisor"] != SCOPE["agent"])
    with db:
        db.execute("UPDATE attempts SET binding=? WHERE operation=?", (json.dumps(binding), op))
    require(time.time() < binding["expires"])
    reply = bridge("dispatch", binding)
    check_terminal(reply)
    require(time.time() < binding["expires"])
    with db:
        db.execute("UPDATE attempts SET wav=?,receipt=? WHERE operation=?",
                   (reply["wav_sha256"], reply["receipt_ref"], op))
    return dict(request=request, state="returned", pending=False, receipt_ref=reply["receipt_ref"])


def main():
    if RELEASE is None:
        raise PermissionError("disabled")
    require(sys.argv[1:] in ([], ["--receipt"]))
    raw = sys.stdin.buffer.read(65537)
    require(len(raw) <= 65536)
    request = json.loads(raw)
    n = parse(request)
    path = Path(RELEASE[2])
    require(path.is_absolute() and path.resolve(strict=True) == path)
    db = sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)
    try:
        db.execute("PRAGMA synchronous=FULL")
        return transact(db, request, n, bool(sys.argv[1:]))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (Exception, KeyboardInterrupt):
        print(json.dumps(dict(state="disabled" if RELEASE is None else "STOP UNKNOWN", pending=True)))
        sys.exit(1)
