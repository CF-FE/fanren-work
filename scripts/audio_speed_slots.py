"""Read the exact speed ticket and persist one-time Windows slot reservations."""

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import secrets
import sqlite3
import subprocess
from uuid import UUID


SITE_KEYS = ("workspace_id", "project_id", "issue_id", "registration_id", "target_revision", "slot_id")
TICKET_COORDINATES = (*SITE_KEYS[:4], "unit_id", "artifact_version")


def request_ticket(expected):
    return {**expected, "nonce": secrets.token_hex(32)}


def check_request(query, expected):
    nonce = query.get("nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce) or query != {**expected, "nonce": nonce}:
        raise ValueError("unexpected speed ticket request on the supervised transport")


def read_ticket(registration_id, launcher):
    if not Path(launcher).is_absolute():
        raise ValueError("use the installed trusted project launcher")
    result = subprocess.run([str(launcher), "audio-speed-ticket", registration_id], stdin=subprocess.DEVNULL,
                            capture_output=True, encoding="utf-8", timeout=25, check=False)
    if result.returncode:
        raise ValueError("the project launcher could not read the original speed ticket")
    return json.loads(result.stdout).get("audio_speed_ticket")


def answer_ticket(query, expected, authorize_original_run, launcher):
    check_request(query, expected)
    ticket = read_ticket(expected["registration_id"], launcher)
    if not isinstance(ticket, dict):
        raise ValueError("no current speed execution ticket for the exact registration")
    proof = authorize_original_run(expected, ticket)
    reply = {**proof, "request": query, "ticket": ticket}
    verify_ticket_reply(query, reply)
    return reply


def verify_ticket_reply(query, reply):
    ticket = reply.get("ticket")
    if (reply.get("request") != query or not isinstance(ticket, dict)
            or any(ticket.get(key) != query[key] for key in TICKET_COORDINATES if key in query)):
        raise ValueError("speed ticket response is not bound to this request and frozen candidate")
    if "target_revision" in query:
        if type(ticket.get("target_revision")) is not int or ticket["target_revision"] != query["target_revision"]:
            raise ValueError("speed ticket does not match the exact target revision")
        slot_request(ticket, query["registration_id"], query["slot_id"])
    window = reply.get("window")
    check_window(window, query["run_id"])
    return {**ticket, "window": window}


def check_window(window, run_id, *, now=None):
    if (not isinstance(window, dict) or window.get("run_id") != run_id or window.get("status") != "open"
            or not isinstance(window.get("window_id"), str) or not window["window_id"]):
        raise ValueError("a known open GPU window for this original Run is required")
    try:
        start, end = (datetime.fromisoformat(window[key]) for key in ("not_before", "expires_at"))
        now = now if now is not None else datetime.now(timezone.utc)
        if start.utcoffset() is not None and end.utcoffset() is not None and start <= now < end:
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("the original GPU window has no explicit lifetime, has not started or expired")


def valid_uuid(value):
    return isinstance(value, str) and UUID(value).int != 0 and str(UUID(value)) == value


def action_key(site):
    revision, slot_id = site["target_revision"], site["slot_id"]
    if (not all(valid_uuid(site[k]) for k in SITE_KEYS[:4]) or type(revision) is not int or revision < 1
            or not isinstance(slot_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", slot_id)):
        raise ValueError("invalid native registration, target or slot")
    return f'{site["registration_id"]}/r{revision}/{slot_id}/generate_custom_voice/1'


def slot_request(ticket, registration_id, slot_id):
    if not isinstance(slot_id, str) or not slot_id or not valid_uuid(registration_id):
        raise ValueError("invalid registration or segment for the supervised audio slot")
    if (not ticket or ticket["registration_id"] != registration_id or not valid_uuid(ticket["grant_id"])
            or type(ticket["target_revision"]) is not int or type(ticket["registration_revision"]) is not int
            or not 1 <= ticket["target_revision"] <= ticket["registration_revision"]):
        raise ValueError("the confirmed original ticket does not authorize generation for this slot")
    slots, indexes, scope = (ticket.get(k) for k in ("slot_ids", "indexes", "scope"))
    if (not isinstance(slots, list) or slots.count(slot_id) != 1 or not isinstance(indexes, list)
            or any(type(i) is not int or not 0 <= i < len(slots) for i in indexes)
            or not isinstance(scope, dict) or type(scope.get("max_generation_per_segment")) is not int
            or scope["max_generation_per_segment"] != 1 or slots.index(slot_id) not in indexes):
        raise ValueError("the confirmed original ticket does not authorize generation for this slot")
    segment = slots.index(slot_id)
    return {"registration_id": registration_id, "grant_id": ticket["grant_id"], "segment": segment,
            "slot_id": slot_id, "text": scope["segments"][segment], "voice_reference": scope["voice_reference"],
            "adjustment": ticket["adjustments"][str(segment)]}


def claim_subject(ticket, request):
    material = {key: request[key] for key in ("text", "voice_reference", "adjustment", "segment")}
    material.update(scope=ticket["scope"], target_revision=ticket["target_revision"],
                    artifact_version=ticket.get("artifact_version"), kind=ticket.get("ticket_kind", "speed_renewal"))
    digest = sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    subject = dict(resource=request["slot_id"], version=digest,
                   operation_id=f'{request["registration_id"]}/r{ticket["target_revision"]}/{request["slot_id"]}',
                   grant_id=request["grant_id"], **{k:ticket[k] for k in SITE_KEYS[:3]})
    return subject


def protected(action, ticket, request, effect):
    adapter = Path(__file__).resolve().with_name("guard_writer.py")
    if not adapter.is_file() or adapter.resolve() != adapter:
        raise PermissionError("missing or redirected audio guard")
    run_protected = runpy.run_path(str(adapter))["run_protected"]
    return run_protected(action, claim_subject(ticket, request), effect)


def guarded_generation(record, generate, args):
    ticket = record["ticket"]
    request = slot_request(ticket, record["registration_id"], record["slot_id"])
    if any(record[k] != v for k, v in request.items()):
        raise PermissionError("reserved audio differs from the guarded generation")
    def produce():
        check_window(ticket["window"], record["execution"]["run_id"])
        return generate(*args)
    return protected("recording.rework", ticket, request, produce)


class SpeedSlots:
    def __init__(self, checkpoint, read_authorized_ticket=None):
        self.checkpoint = Path(checkpoint)
        self.read_authorized_ticket = read_authorized_ticket

    @staticmethod
    def columns(conn):
        return {row[1] for row in conn.execute("PRAGMA table_info(audio_speed_slot_claims)")}

    def readonly(self):
        return closing(sqlite3.connect(self.checkpoint.resolve().as_uri() + "?mode=ro", uri=True, timeout=10))

    def claim(self, registration_id, slot_id, *, execution=None):
        if not self.read_authorized_ticket:
            raise ValueError("no native authority exchange for this slot")
        if execution is not None:
            existing = self.lookup_execution(execution)
            if existing is not None:
                return existing
        ticket = self.read_authorized_ticket(registration_id)
        request = slot_request(ticket, registration_id, slot_id)
        window = ticket.get("window")
        if execution is not None:
            verify_ticket_reply(execution, {"request": execution, "ticket": ticket, "window": window})
            if (registration_id, slot_id) != (execution["registration_id"], execution["slot_id"]):
                raise ValueError("the reservation differs from the original dispatch")
            request.update(execution=execution, action_key=action_key(execution), ticket=ticket)
        with closing(sqlite3.connect(self.checkpoint, timeout=10)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS audio_speed_slot_claims (
                grant_id TEXT NOT NULL, segment INTEGER NOT NULL, registration_id TEXT NOT NULL,
                job_id TEXT, dispatch TEXT, PRIMARY KEY (grant_id, segment)
            )""")
            if "dispatch" not in self.columns(conn):
                conn.execute("ALTER TABLE audio_speed_slot_claims ADD COLUMN dispatch TEXT")
            if execution is not None and (old := self._execution(conn, execution)) is not None:
                return old
            row = conn.execute("""SELECT registration_id, job_id FROM audio_speed_slot_claims
                WHERE grant_id=? AND segment=?""", (request["grant_id"], request["segment"])).fetchone()
            if row is not None:
                if row[0] != registration_id or execution is not None:
                    raise ValueError("this failed artifact slot was already reserved; reconcile the original claim")
                return {**request, "status": "existing", "job_id": row[1]}
            check_window(window, execution["run_id"] if execution is not None else (window or {}).get("run_id"))
            def reserve():
                check_window(window, execution["run_id"] if execution is not None else window["run_id"])
                conn.execute("INSERT INTO audio_speed_slot_claims VALUES (?, ?, ?, NULL, ?)",
                             (request["grant_id"], request["segment"], registration_id,
                              json.dumps(request, ensure_ascii=False) if execution is not None else None))
                conn.commit()  # A lost Guard response must be recoverable by the original slot key.
                return {**request, "status": "claimed"}
            return protected("recording.claim", ticket, request, reserve)

    def _execution(self, conn, site):
        columns = self.columns(conn)
        if not columns:
            return None
        body = "dispatch" if "dispatch" in columns else "NULL"
        result = None
        for document, job_id in conn.execute(f"SELECT {body}, job_id FROM audio_speed_slot_claims WHERE registration_id=?",
                                             (site["registration_id"],)):
            if document is None:
                raise ValueError("the original registration has an unattributed claim; reconcile it without reissuing")
            row = json.loads(document)
            if row["slot_id"] != site["slot_id"]:
                continue
            if (result or row["action_key"] != action_key(site)
                    or any(row["execution"][k] != site[k] for k in SITE_KEYS)):
                raise ValueError("original claim is ambiguous or belongs to another target or scope")
            result = {**row, "status": "existing", "job_id": job_id}
        return result

    def lookup_execution(self, site):
        action_key(site)
        if not self.checkpoint.exists():
            return None
        with self.readonly() as conn:
            return self._execution(conn, site)

    def lookup(self, registration_id, grant_id, segment):
        if not self.checkpoint.exists():
            return None
        with self.readonly() as conn:
            if not self.columns(conn):
                return None
            row = conn.execute("""SELECT job_id FROM audio_speed_slot_claims
                WHERE registration_id=? AND grant_id=? AND segment=?""",
                (registration_id, grant_id, segment)).fetchone()
        return None if row is None else {"status": "existing", "job_id": row[0]}

    def record_job(self, claim, job_id):
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("record the exact original generation job ID")
        with closing(sqlite3.connect(self.checkpoint, timeout=10)) as conn, conn:
            result = conn.execute("""UPDATE audio_speed_slot_claims SET job_id=?
                WHERE grant_id=? AND segment=? AND registration_id=? AND (job_id IS NULL OR job_id=?)""",
                (job_id, claim["grant_id"], claim["segment"], claim["registration_id"], job_id))
            if result.rowcount != 1:
                raise ValueError("original job does not match the reserved slot")
