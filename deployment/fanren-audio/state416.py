"""Permanent managed audio storage. No reset, alternate Windows location or schema repair."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid

BASE = Path("C:/ProgramData/FanrenAudioLocal")
ISSUE = HOME = CONTRACT = LIMIT = None


def bind(base):
    global ISSUE,HOME,CONTRACT,LIMIT
    if os.name=="nt":
        need(base==BASE)
    selection = read(base/"active.json")
    issue = selection["issue"]
    need(str(uuid.UUID(issue))==issue)
    home = base/"tasks"/issue
    contract = read(home/"contract.json",selection["contract"])
    need(contract["scope"]["issue"]==issue)
    ISSUE, HOME, CONTRACT, LIMIT = issue,home,selection["contract"],len(contract["items"])
    need(0<LIMIT==contract["scope"]["max_total"])

HERE = Path(__file__).resolve().parent


def need(ok):
    if not ok:
        raise PermissionError("416 protected state unavailable")


def plain(path):
    need(path.is_absolute() and path.resolve(strict=True) == path)
    info = path.stat()
    need(not getattr(info, "st_file_attributes", 0) & 1024)
    if path.is_file():
        need(info.st_nlink == 1)
    return path


def read(path, pin=None):
    raw = plain(path).read_bytes()
    if pin is not None:
        need(sha256(raw).hexdigest() == pin)
    return json.loads(raw)


def save(path, value):
    # Win rename never replaces an existing destination. Readers must not
    # mistake a partially written cross-process permit for a settled message.
    target = path.with_name(uuid.uuid4().hex+".tmp") if os.name=="nt" else path
    with target.open("xb") as f:
        f.write(json.dumps(value, sort_keys=True).encode())
        f.flush()
        os.fsync(f.fileno())
    if target != path:
        target.rename(path)


def acl(role):
    need(os.name == "nt")
    script = plain(BASE/"program"/"acl416.ps1")
    need(script.read_bytes()==(HERE/"acl416.ps1").read_bytes())
    if role=="writer":
        from effective416 import writer
        writer(BASE,HOME)
    subprocess.run([r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                    "-NoProfile","-NonInteractive","-File",str(script),role],
                   check=True,timeout=12,stdout=subprocess.DEVNULL,
                   env={"SystemRoot":r"C:\Windows","WINDIR":r"C:\Windows",
                        "PSModulePath":r"C:\Windows\System32\WindowsPowerShell\v1.0\Modules"})


def location(home):
    plain(home)
    if os.name == "nt":
        need(home == HOME and read(BASE/"active.json")["issue"]==ISSUE)
    else:
        # Unix is confined to a private sandbox and cannot activate.
        private = Path(os.environ["TMPDIR"]).resolve()
        need(home.name == ISSUE and (home.parent == private or
             (home == HOME and home.parent.name=="tasks" and private in home.parents)))
        need(home.stat().st_uid == os.getuid() and home.stat().st_mode & 0o077 == 0)


def dbpath(home):
    return home/"work"/"gate.sqlite3"


def database(home, write=False):
    location(home)
    path = plain(dbpath(home))
    anchor = read(home/"anchor")
    need(anchor == dict(issue=ISSUE, contract=CONTRACT, inode=path.stat().st_ino, root=str(home)))
    return sqlite3.connect(path.as_uri()+("?mode=rw" if write else "?mode=ro"),uri=True,timeout=20)


def initialize(home):
    location(home)
    if os.name == "nt":
        acl("init")
    # The permanent parent and the once marker are never writer-owned.
    save(home/"once",dict(issue=ISSUE))
    for part in ("work","owner","inputs"):
        base = home/part
        if os.name != "nt":
            base.mkdir(mode=0o700,exist_ok=part=="inputs")
        need(not any(plain(base).iterdir()) or part=="inputs")
    (home/"work/monitor").mkdir(mode=0o777 if os.name=="nt" else 0o700)
    path = dbpath(home)
    path.touch(mode=0o600,exist_ok=False)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as db:
        need(type(LIMIT) is int and LIMIT>0)
        db.executescript(f"""
        PRAGMA synchronous=FULL;
        BEGIN IMMEDIATE;
        CREATE TABLE gate(issue TEXT PRIMARY KEY);
        CREATE TABLE attempts(slot INTEGER PRIMARY KEY CHECK(slot>=0 AND slot<{LIMIT}),
          operation TEXT NOT NULL UNIQUE,binding TEXT NOT NULL,wav TEXT,receipt TEXT);
        CREATE TRIGGER retain BEFORE DELETE ON attempts BEGIN SELECT RAISE(ABORT,'retained'); END;
        CREATE TRIGGER immutable BEFORE UPDATE ON attempts
          WHEN old.operation != new.operation OR old.slot != new.slot OR old.wav IS NOT NULL
          OR (json_extract(old.binding,'$.job') IS NOT NULL AND old.binding != new.binding)
          OR json_extract(new.binding,'$.request') IS NOT json_extract(old.binding,'$.request')
          BEGIN SELECT RAISE(ABORT,'immutable'); END;
        """)
        db.execute("INSERT INTO gate VALUES(?)",(ISSUE,))
        db.commit()
    save(home/"anchor",dict(issue=ISSUE,contract=CONTRACT,inode=path.stat().st_ino,root=str(home)))
    return verify(home)


def stopped(home):
    # Retired monitor locations remain vetoes. A snapshot is never a release.
    for name in ("owner/STOP","work/STOP","work/monitor/STOP","inputs/REVOKED"):
        try:
            (home/name).lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def verify(home):
    need(read(home/"once") == dict(issue=ISSUE))
    with closing(database(home)) as db:
        need(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        need(db.execute("SELECT issue FROM gate").fetchall() == [(ISSUE,)])
        need(db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger' AND name IN ('retain','immutable')").fetchone() == (2,))
        rows = db.execute("SELECT slot,operation,wav,binding,receipt FROM attempts ORDER BY slot").fetchall()
        need([r[0] for r in rows] == list(range(len(rows))) and len(rows)<=LIMIT)
    return dict(issue=ISSUE, attempts=len(rows), used_confirmed=sum(bool(x[2]) for x in rows),
                business_accepted=False, stopped=stopped(home),
                unresolved=any(not complete(home,*row) for row in rows))


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
                             separators=(",",":"),allow_nan=False).encode()).hexdigest()


def result(home,n,op,wav,raw,receipt):
    """Check one original terminal against the Guard result and client row."""
    folder=home/"work"
    need(wav and receipt and not os.path.lexists(folder/(op+".stop"))
         and not os.path.lexists(folder/"monitor"/(op+".unknown")))
    proof=read(folder/"monitor"/str(n)/"terminal")
    final=read(folder/str(n)/"final")
    binding=json.loads(raw)
    key=proof["identity"]
    need(key["execution"]==binding["request"]["operation"]==op and
         all(key[k]==binding[k] for k in ("run","job","supervisor","subject_sha256","expires")))
    for item in (proof,final):
        need(item["supervisor_final"] is True and item["pending"] is False and
             type(item["calls"]) is int and item["calls"]==1 and
             type(item["processes_after"]) is int and item["processes_after"]==0 and
             item["wav_sha256"]==wav)
    need(type(proof["exit"]) is int and proof["exit"]==0 and proof["request_sha256"]==digest(binding))
    need(final["binding"]==binding and final["receipt_ref"]==receipt and
         final["state"]=="writer_returned" and final["used"] is True)
    return dict(identity=key,execution=op,wav_sha256=wav,receipt_ref=receipt,final=digest(final),
                request=binding["request"])


def complete(home,*row):
    try:
        result(home,*row)
        return True
    except (FileNotFoundError,PermissionError,KeyError,ValueError,TypeError):
        return False


def verified_result(home,n):
    with closing(database(home)) as db:
        row=db.execute("SELECT operation,wav,binding,receipt FROM attempts WHERE slot=?",(n,)).fetchone()
    need(row)
    return result(home,n,*row)


def once(path, value):
    try:
        save(path,value)
    except FileExistsError:
        need(read(path)==value)


def seal(home, key):
    # Immediate independent veto precedes waiting for any in-flight exchange.
    once(home/"work/monitor"/"STOP",dict(issue=ISSUE))
    with closing(database(home,True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        path = home/"work"/"STOP"
        if not path.exists():
            save(path,dict(operation=key["execution"],status="UNKNOWN"))
        once(home/"work/monitor"/(key["execution"]+".unknown"),dict(identity=key,status="UNKNOWN"))


def reserve(home,n,key):
    with closing(database(home, True)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        need(not stopped(home))
        need(type(n) is int and 0<=n<LIMIT)
        rows = db.execute("SELECT slot,operation,wav FROM attempts ORDER BY slot").fetchall()
        need([x[0] for x in rows] == list(range(n+1)) and rows[-1][1:] == (key["execution"],None))
        for i,op,wav in rows[:-1]:
            ack = accepted(home,i)
            need(wav and ack["execution"]==op and ack["wav_sha256"]==wav)
        save(home/"work/monitor"/f"{n}.intent",key)


def accepted(home,n,*,evidence=False):
    record=validate_acceptance(home,n,read(home/"inputs"/f"{n}.accepted.json"))
    # A seal may preempt publication while waiting for the ledger lock.
    # Retain the record as evidence, but it cannot release another slot.
    if not evidence:
        need(not stopped(home))
    return record


def validate_acceptance(home,n,record):
    process = verified_result(home,n)
    need(record["issue"]==ISSUE and record["decision"]=="accepted" and
         all(record[k]==v for k,v in process.items() if k!="request"))
    need(record["receipt_verified"] is True and record["artifact_verified"] is True)
    refs = [str(uuid.UUID(record[k])) for k in ("receipt_review","artifact_review","acceptance")]
    need(len(set(refs))==3 and all(uuid.UUID(ref).int for ref in refs))
    return process
