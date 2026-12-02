"""Durable one-time Windows claims for an already authenticated audio speed ticket."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
from uuid import UUID


TICKET_COORDINATES = ("workspace_id", "project_id", "issue_id", "unit_id", "artifact_version", "registration_id")


def request_ticket(expected):
    """Called by the Win child of the existing strict-SSH authority bridge."""
    return {**expected, "nonce": secrets.token_hex(32)}


def answer_ticket(query, expected, authorize_original_run, launcher):
    """Mac peer: bind the request to a live native Run, then read the live local ticket."""
    nonce = query.get("nonce", "")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce) or query != {**expected, "nonce": nonce}:
        raise ValueError("unexpected speed ticket request on the supervised transport")
    window = authorize_original_run(expected)
    check_window(window, expected["run_id"])
    if not Path(launcher).is_absolute():
        raise ValueError("use the installed trusted project launcher")
    result = subprocess.run([launcher, "audio-speed-ticket", expected["registration_id"]],
                            capture_output=True, encoding="utf-8", timeout=25, check=False)
    if result.returncode:
        raise ValueError("the project launcher could not read the original speed ticket")
    ticket = json.loads(result.stdout).get("audio_speed_ticket")
    reply = {"request": query, "ticket": ticket, "window": window}
    verify_ticket_reply(query, reply)
    return reply


def verify_ticket_reply(query, reply):
    """Win peer: accept a reply on the same latched native authority exchange only."""
    ticket = reply.get("ticket")
    if (reply.get("request") != query or not ticket
            or any(ticket.get(key) != query[key] for key in TICKET_COORDINATES)):
        raise ValueError("speed ticket response is not bound to this request and frozen candidate")
    window = reply.get("window")
    check_window(window, query["run_id"])
    return {**ticket, "window": window}


def check_window(window, run_id):
    if (not isinstance(window, dict) or window.get("run_id") != run_id or window.get("status") != "open"
            or not isinstance(window.get("window_id"), str) or not window["window_id"]):
        raise ValueError("a known open GPU window for this original Run is required")
    try:
        start, end = (datetime.fromisoformat(window[key]) for key in ("not_before", "expires_at"))
        now = datetime.now(timezone.utc)
        if start.tzinfo is not None and end.tzinfo is not None and start <= now < end:
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("the original GPU window has not started or expired")


class SpeedSlots:
    def __init__(self, checkpoint, read_authorized_ticket):
        # The existing Win broker supplies this readback after checking its
        # configured owner, workspace, project and live native execution Run.
        # Never construct it by accepting ticket JSON from a caller.
        self.checkpoint = checkpoint
        self.read_authorized_ticket = read_authorized_ticket
        with closing(sqlite3.connect(checkpoint, timeout=10)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS audio_speed_slot_claims (
                grant_id TEXT NOT NULL, segment INTEGER NOT NULL, registration_id TEXT NOT NULL,
                job_id TEXT, PRIMARY KEY (grant_id, segment)
            )""")

    def claim(self, registration_id, slot_id):
        if not isinstance(slot_id, str) or not slot_id or str(UUID(registration_id)) != registration_id:
            raise ValueError("invalid registration or segment for the supervised audio slot")
        ticket = self.read_authorized_ticket(registration_id)
        if (not ticket or ticket["registration_id"] != registration_id or slot_id not in ticket.get("slot_ids", [])
                or ticket["registration_revision"] < ticket["target_revision"]
                or ticket["scope"]["max_generation_per_segment"] != 1):
            raise ValueError("the confirmed original ticket does not authorize generation for this slot")
        segment = ticket["slot_ids"].index(slot_id)
        if segment not in ticket["indexes"]:
            raise ValueError("the confirmed original ticket does not authorize generation for this slot")
        request = {"registration_id": registration_id, "grant_id": ticket["grant_id"], "segment": segment,
                   "slot_id": slot_id,
                   "text": ticket["scope"]["segments"][segment], "voice_reference": ticket["scope"]["voice_reference"],
                   "adjustment": ticket["adjustments"][str(segment)]}
        with closing(sqlite3.connect(self.checkpoint, timeout=10)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""SELECT registration_id, job_id FROM audio_speed_slot_claims
                WHERE grant_id=? AND segment=?""", (ticket["grant_id"], segment)).fetchone()
            if row is not None:
                if row[0] != registration_id:
                    raise ValueError("this failed artifact slot was already bound to an earlier registration")
                return {**request, "status": "existing", "job_id": row[1]}
            window = ticket.get("window")
            check_window(window, window.get("run_id") if isinstance(window, dict) else None)
            conn.execute("INSERT INTO audio_speed_slot_claims VALUES (?, ?, ?, NULL)",
                         (ticket["grant_id"], segment, registration_id))
        return {**request, "status": "claimed"}

    def lookup(self, registration_id, grant_id, segment):
        with closing(sqlite3.connect(self.checkpoint, timeout=10)) as conn:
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
