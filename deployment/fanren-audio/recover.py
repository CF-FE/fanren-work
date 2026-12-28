"""Read an inactive task in place. No model, credentials, unlock or state repair.

Only an authorized maintainer may run this on a protected, quiescent original.
Obtain the contract and Guard export pins independently of the work directory.
A digest comparison is not authentication or permission to distribute audio.
"""
import argparse
from datetime import datetime
import wave as wav
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys
from uuid import UUID

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import state416 as st
from managed_voice import wave_info


def require(ok, stage):
    if not ok:
        raise ValueError("unverified " + stage)


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def attempt(home, contract, operation):
    path = st.plain(st.dbpath(home))
    require(st.read(home/"anchor") == dict(issue=home.name, contract=contract,
            inode=path.stat().st_ino, root=str(home)), "gate anchor")
    # SQLite immutable is only safe for a cold database. Never recover a hot journal.
    require(not any(path.parent.glob(path.name+"-*")), "cold gate")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        require(db.execute("SELECT issue FROM gate").fetchall() == [(home.name,)], "gate")
        rows = db.execute("SELECT slot,binding,wav,receipt FROM attempts WHERE operation=?",
                          (operation,)).fetchall()
    require(len(rows) == 1, "attempt")
    return rows[0]


def recover(home, *, issue, run, operation, contract_sha256, guard, guard_sha256, wav_sha256=None):
    for value in (issue, run, operation):
        require(str(UUID(value)) == value and UUID(value).int, "identity")
    require(st.plain(home).name == issue and contract_sha256 and guard_sha256, "inputs")
    profile = st.read(home/"contract.json", contract_sha256)
    scope = profile["scope"]
    require(scope["issue"] == issue, "issue")
    rows = [r for r in st.read(guard, guard_sha256) if r["execution"] == operation]
    require(len(rows) == 1 and rows[0]["issue"] == issue and rows[0]["run"] == run, "Guard export")
    row = rows[0]
    n, raw, stored, ref = attempt(home, contract_sha256, operation)
    require(type(n) is int and 0 <= n < len(profile["items"]), "slot")
    item = profile["items"][n]
    turn = item["turn_id"]
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", turn), "turn")
    inputs = home/"inputs"/("ready-"+operation)
    ticket = st.read(inputs/"ticket.json")
    origin = st.read(inputs/"origin.json")
    subject, = origin["subjects"]
    binding = json.loads(raw)
    request = binding["request"]
    selected, = request["turns"]
    require(ticket["issue"] == issue and ticket["slot"] == n and
            ticket["agent"] == scope["agent"] and binding["job"] == ticket["job"] and
            binding["supervisor"] == ticket["supervisor"] and binding["run"] == run and
            binding["scope"] == scope and origin["id"] == row["scope"] and
            origin["executions"] == [operation] and subject["resource"] == turn and
            all(origin[k] == scope[k] for k in ("agent","project","workspace","issue")) and
            binding["action"] == origin["action"] == item["action"] == row["action"] and
            binding["subject_sha256"] == digest(subject) and request["operation"] == operation and
            request["script_sha256"] == profile["script"] and request["acceptance_sha256"] == profile["plan"] and
            request["manifest_sha256"] == ticket["manifest_sha256"] and
            all(selected[k] == item[k] for k in ("turn_id","variant","character_id","text_sha256","voice_version")),
            "original binding")
    work = home/"work"
    slot = work/str(n)
    monitor = work/"monitor"
    require(st.read(slot/"consume") == binding, "consume binding")
    expected = row["scope"]+"/"+operation
    require(row.get("report_run") in (None,run) and ref in (None,expected), "receipt")
    missing = []
    stamps = [row.get(k) for k in ("used_at","committed_at","reported_at")]
    if all(stamps) and row.get("report_run") == run:
        times = [datetime.fromisoformat(v) for v in stamps]
        require(all(t.tzinfo for t in times) and sorted(times) == times, "Guard chronology")
    else:
        missing.append("guard_report")
    if stored is None or ref is None:
        missing.append("client_receipt")

    def optional(path, name):
        if not path.exists():
            missing.append(name)
            return None
        return st.read(path)

    wave = slot/turn/(turn+".wav")
    info = wave_info(st, wave) if wave.exists() else None
    if info is None:
        missing.append("wav")
    meta = optional(slot/turn/"wave.json", "wave_info")
    terminal = optional(monitor/str(n)/"terminal", "terminal")
    final = optional(slot/"final", "final")
    pins = [pin for pin in (stored, wav_sha256) if pin is not None]
    if meta is not None:
        require(meta["purpose"] == scope["purpose"] and meta["readback"] == "exact_pcm" and
                meta["api_action"] == subject["operation_id"], "wave metadata")
        pins.append(meta["sha256"])
    if terminal is not None:
        identity = {k: binding[k] for k in ("run","job","supervisor","subject_sha256","expires")}
        require(terminal["identity"] == dict(identity,execution=operation) and
                terminal["request_sha256"] == digest(binding) and terminal["supervisor_final"] is True and
                terminal["pending"] is False and all(type(terminal[k]) is int and terminal[k] == v
                    for k,v in (("exit",0),("calls",1),("processes_after",0))), "terminal")
        pins.append(terminal["wav_sha256"])
    if final is not None:
        require(final["binding"] == binding and final["receipt_ref"] == expected and
                final["state"] == "writer_returned" and final["used"] is True and
                final["pending"] is False and final["supervisor_final"] is True and
                type(final["calls"]) is int and final["calls"] == 1 and
                type(final["processes_after"]) is int and final["processes_after"] == 0, "final")
        pins.append(final["wav_sha256"])
    if info is not None:
        pins.append(info["sha256"])
    require(all(re.fullmatch("[0-9a-f]{64}", pin) for pin in pins) and len(set(pins)) <= 1, "WAV hash")
    stop = st.stopped(home) or (work/(operation+".stop")).exists()
    unknown = (monitor/(operation+".unknown")).exists()
    return dict(state="evidence_only", issue=issue, operation=operation, run=run, artifact=info,
                guard_reported="guard_report" not in missing, client_receipt=ref,
                independently_pinned=bool(info and wav_sha256), missing=missing,
                stopped=stop, unknown_marker=unknown, unresolved=bool(missing or stop or unknown),
                retry_permitted=False, business_accepted=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home",type=Path)
    for key in ("issue","run","operation","contract-sha256","guard-sha256"):
        parser.add_argument("--"+key,required=True)
    parser.add_argument("--guard",type=Path,required=True)
    parser.add_argument("--wav-sha256",help="independent original artifact digest, when available")
    args = parser.parse_args()
    try:
        print(json.dumps(recover(**vars(args))))
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error,wav.Error,EOFError) as exc:
        parser.exit(1, "readback rejected: "+type(exc).__name__+"\n")
