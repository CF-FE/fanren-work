"""Managed audio client. One protected selection per process."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import uuid

# Release-only pair: fixed absolute bridge and digest. No CLI or env override.
RELEASE = None
PROFILE = SCOPE = {}
ITEMS = []
SCRIPT = PLAN = None
DEADLINE = 0
ACTIVE = None


def require(condition):
    if not condition:
        raise PermissionError("unconfirmed")


def digest(value):
    require(isinstance(value,str) and re.fullmatch("[0-9a-f]{64}",value))
    return value


def identifier(value):
    require(str(uuid.UUID(value))==value and uuid.UUID(value).int!=0)
    return value


def protected(path):
    require(path.is_absolute() and path.resolve(strict=True)==path and path.stat().st_nlink==1)
    return path.read_bytes()


def activate(base):
    global ACTIVE, PROFILE, SCOPE, SCRIPT, PLAN, DEADLINE, ITEMS, HOME, BASE, POLICY
    raw = protected(base/"active.json")
    selection = json.loads(raw)
    issue = identifier(selection["issue"])
    home = base/"tasks"/issue
    policy = protected(home/"contract.json")
    pin = hashlib.sha256(policy).hexdigest()
    require(pin==digest(selection["contract"]))
    p = json.loads(policy)
    scope,items = p["scope"],p["items"]
    require(scope["issue"]==issue and type(scope["max_total"]) is int
            and 0<len(items)==scope["max_total"] and type(p["deadline"]) is int
            and scope["engine"]=="CustomVoice" and scope["local_only"] is True and scope["cost"]==0)
    for k in ("workspace","project","agent","reviewer"):
        identifier(scope[k])
    require(len({identifier(p["lead"]),scope["agent"],scope["reviewer"]})==3)
    for i,item in enumerate(items):
        require(all((t["turn_id"],t["variant"])!=(item["turn_id"],item["variant"]) for t in items[:i]))
        require(all(re.fullmatch("[A-Za-z0-9_-]{1,80}",item[k]) for k in ("turn_id","variant")))
        digest(item["text_sha256"])
        j = item["prior"]
        if j is None:
            require(item["command"] in ("first","batch") and item["action"]=="recording.produce"
                    and all(t["turn_id"]!=item["turn_id"] for t in items[:i]))
        else:
            require(type(j) is int and 0<=j<i and item["command"]=="revise"
                    and item["action"]=="recording.rework" and items[j]["variant"]!=item["variant"]
                    and all(items[j][k]==item[k] for k in ("turn_id","text_sha256","character_id","voice_version","seed")))
    PROFILE,SCOPE,ITEMS,DEADLINE = p,scope,items,p["deadline"]
    SCRIPT,PLAN = digest(p["script"]),digest(p["plan"])
    BASE,HOME,POLICY,ACTIVE = base,home,pin,raw
    return selection


def current():
    require(ACTIVE and protected(BASE/"active.json")==ACTIVE and time.time()<DEADLINE
            and hashlib.sha256(protected(HOME/"contract.json")).hexdigest()==POLICY
            and not any((HOME/name).exists() for name in ("inputs/REVOKED","owner/STOP","work/STOP")))


def parse(request):
    row, = request["turns"]
    n, = [i for i,t in enumerate(ITEMS) if (t["turn_id"],t["variant"],t["command"]) ==
          (row["turn_id"],row["variant"],request["action"])]
    item = ITEMS[n]
    expected = {k:item[k] for k in ("turn_id","character_id","text_sha256","voice_version","variant")}
    expected.update(contract_sha256=digest(row["contract_sha256"]),
                    prior_sha256=digest(row["prior_sha256"]) if item["prior"] is not None else None)
    require(request == dict(schema="fanren.audio-request/v1",action=item["command"],
                            operation=identifier(request["operation"]),turns=[expected],
                            script_sha256=SCRIPT,acceptance_sha256=PLAN,
                            manifest_sha256=digest(request["manifest_sha256"])))
    return n


def bridge(mode, binding):
    path, pin = RELEASE[:2]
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


def continuation(n, op):
    if n != 0 or not ACTIVE or not (HOME/"inputs"/"resume.json").is_file():
        return None
    raw = protected(HOME/"inputs"/"resume.json")
    require(hashlib.sha256(raw).hexdigest()=="8d2b85a6e28adaafeae9eb2e384ce8b4e9b6e49eed8ad7acbecfa425ce11ed5d")
    record = json.loads(raw)
    require(record["operation"]==op and hashlib.sha256(protected(HOME/"work"/"0.claim")).hexdigest()==record["claim_sha"])
    return record


def original(raw, record):
    require(hashlib.sha256(raw.encode()).hexdigest()==record["binding"])
    old = json.loads(raw)
    require(old["job"]==record["job"] and old["run"]==record["prior_run"])
    return old


def resumed(raw, record):
    old = original(raw,record)
    work = HOME/"work"
    run = identifier(json.loads(protected(work/"resume.run")))
    require(run not in (record["run"],record["prior_run"])
            and protected(work/"resume.dispatch")==run.encode())
    return dict(old,run=run)


def pending(db, record, binding):
    row, = db.execute("SELECT slot,operation,binding,wav,receipt FROM attempts").fetchall()
    require(row[:2]==(0,record["operation"]) and row[3:]==(None,None))
    old = original(row[2],record)
    require(binding=={k:old[k] for k in ("scope","request","direction","action")})
    return row[2]


def transact(db, request, n, recovery):
    op = request["operation"]
    if recovery:
        row = db.execute("SELECT binding,wav,receipt FROM attempts WHERE operation=?", (op,)).fetchone()
        require(row)
        record = continuation(n,op)
        binding = resumed(row[0],record) if record else json.loads(row[0])
        require(binding["request"] == request and "job" in binding)
        reply = bridge("receipt", binding)
        check_terminal(reply)
        if row[1]:
            require((reply["wav_sha256"], reply["receipt_ref"]) == row[1:])
        return dict(state="evidence_only", operation=op, receipt_ref=reply["receipt_ref"],
                    wav_sha256=reply["wav_sha256"], retry_permitted=False)

    binding = dict(scope=SCOPE, request=request, direction=ITEMS[n]["direction"],
                   action=ITEMS[n]["action"])
    # A committed pending row fences every subsequent operation, even after a crash.
    with db:
        db.execute("BEGIN IMMEDIATE")
        record = continuation(n,op)
        if record:
            raw = pending(db,record,binding)
            work = HOME/"work"
            run = identifier(os.environ["MULTICA_TASK_ID"])
            require(run not in (record["run"],record["prior_run"]) and json.loads(protected(work/"resume.run"))==run)
            # Exclusive, never removed, even on a lost reply.
            with (work/"resume.dispatch").open("xb") as mark:
                mark.write(run.encode())
                mark.flush()
                os.fsync(mark.fileno())
        else:
            rows = db.execute("SELECT slot,binding,wav FROM attempts ORDER BY slot").fetchall()
            require([r[0] for r in rows] == list(range(n)) and all(r[2] for r in rows))
            j = ITEMS[n]["prior"]
            if j is not None:
                old = json.loads(rows[j][1])["request"]["turns"][0]
                new = request["turns"][0]
                require(new["prior_sha256"] == rows[j][2] and
                        new["contract_sha256"] == old["contract_sha256"])
            db.execute("INSERT INTO attempts(slot,operation,binding) VALUES(?,?,?)",
                       (n, op, json.dumps(binding)))
    current()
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
    if record:
        # The original binding remains immutable. Only the admitted Run changes.
        require(binding==resumed(raw,record))
    else:
        with db:
            db.execute("UPDATE attempts SET binding=? WHERE operation=?", (json.dumps(binding), op))
    require(time.time() < binding["expires"])
    current()
    reply = bridge("dispatch", binding)
    current()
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
    selection = activate(Path(RELEASE[0]).parent.parent)
    path = HOME/"work"/"gate.sqlite3"
    anchor = json.loads(protected(HOME/"anchor"))
    require(path.resolve(strict=True)==path and anchor==dict(issue=SCOPE["issue"],root=str(HOME),
            inode=path.stat().st_ino,contract=POLICY))
    raw = sys.stdin.buffer.read(65537)
    require(len(raw)<=65536)
    request = json.loads(raw)
    recovery = bool(sys.argv[1:])
    if not recovery:
        current()
        require(selection["operation"]==request["operation"] and
                type(selection["slot"]) is int and 0<=selection["slot"]<len(ITEMS))
        request["turns"][0]["variant"] = ITEMS[selection["slot"]]["variant"]
        n = parse(request)
        require(n==selection["slot"])
    db = sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)
    try:
        db.execute("PRAGMA synchronous=FULL")
        require(db.execute("SELECT issue FROM gate").fetchall()==[(SCOPE["issue"],)])
        if recovery:
            require(set(request)=={"operation"})
            row = db.execute("SELECT binding FROM attempts WHERE operation=?",(identifier(request["operation"]),)).fetchone()
            require(row)
            saved = json.loads(row[0])["request"]
            require(saved["operation"]==request["operation"])
            request = saved
            n = parse(request)
        return transact(db,request,n,recovery)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (Exception, KeyboardInterrupt) as exc:
        # No stderr, command line, environment, request or exception message crosses the boundary.
        trace = exc.__traceback__
        lines = []
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                lines.append(trace.tb_lineno)
            trace = trace.tb_next
        diagnostic = dict(error=type(exc).__name__, lines=lines[-4:])
        for name in ("sqlite_errorcode", "returncode", "winerror"):
            value = getattr(exc, name, None)
            if type(value) is int:
                diagnostic[name] = value
        print(json.dumps(dict(state="disabled" if RELEASE is None else "STOP UNKNOWN",
                              pending=True, diagnostic=diagnostic)))
        sys.exit(1)
