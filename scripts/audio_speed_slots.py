"""Durable one-time Windows claims for an already authenticated audio speed ticket."""

from contextlib import closing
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
    authorize_original_run(expected)
    if not Path(launcher).is_absolute():
        raise ValueError("use the installed trusted project launcher")
    result = subprocess.run([launcher, "flush", "--registration-id", expected["registration_id"]],
                            capture_output=True, encoding="utf-8", timeout=25, check=False)
    if result.returncode:
        raise ValueError("the project launcher could not read the original speed ticket")
    ticket = json.loads(result.stdout).get("audio_speed_ticket")
    return {"request": query, "ticket": verify_ticket_reply(query, {"request": query, "ticket": ticket})}


def verify_ticket_reply(query, reply):
    """Win peer: accept a reply on the same latched native authority exchange only."""
    ticket = reply.get("ticket")
    if (reply.get("request") != query or not ticket
            or any(ticket.get(key) != query[key] for key in TICKET_COORDINATES)):
        raise ValueError("speed ticket response is not bound to this request and frozen candidate")
    return ticket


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

    def claim(self, registration_id, segment):
        if type(segment) is not int or segment < 0 or str(UUID(registration_id)) != registration_id:
            raise ValueError("invalid registration or segment for the supervised audio slot")
        ticket = self.read_authorized_ticket(registration_id)
        if (not ticket or ticket["registration_id"] != registration_id or segment not in ticket["indexes"]
                or ticket["registration_revision"] < ticket["target_revision"]
                or ticket["scope"]["max_generation_per_segment"] != 1):
            raise ValueError("the confirmed original ticket does not authorize generation for this slot")
        request = {"registration_id": registration_id, "grant_id": ticket["grant_id"], "segment": segment,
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
            conn.execute("INSERT INTO audio_speed_slot_claims VALUES (?, ?, ?, NULL)",
                         (ticket["grant_id"], segment, registration_id))
        return {**request, "status": "claimed"}

    def record_job(self, claim, job_id):
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("record the exact original generation job ID")
        with closing(sqlite3.connect(self.checkpoint, timeout=10)) as conn, conn:
            result = conn.execute("""UPDATE audio_speed_slot_claims SET job_id=?
                WHERE grant_id=? AND segment=? AND registration_id=? AND (job_id IS NULL OR job_id=?)""",
                (job_id, claim["grant_id"], claim["segment"], claim["registration_id"], job_id))
            if result.rowcount != 1:
                raise ValueError("original job does not match the reserved slot")
