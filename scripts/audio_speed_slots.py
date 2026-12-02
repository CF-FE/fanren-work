"""Durable one-time Windows claims for an already authenticated audio speed ticket."""

import sqlite3
from uuid import UUID


class SpeedSlots:
    def __init__(self, checkpoint, read_authorized_ticket):
        # The existing Win broker supplies this readback after checking its
        # configured owner, workspace, project and live native execution Run.
        # Never construct it by accepting ticket JSON from a caller.
        self.checkpoint = checkpoint
        self.read_authorized_ticket = read_authorized_ticket
        with sqlite3.connect(checkpoint, timeout=10) as conn:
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
        with sqlite3.connect(self.checkpoint, timeout=10) as conn:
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
        with sqlite3.connect(self.checkpoint, timeout=10) as conn:
            result = conn.execute("""UPDATE audio_speed_slot_claims SET job_id=?
                WHERE grant_id=? AND segment=? AND registration_id=? AND (job_id IS NULL OR job_id=?)""",
                (job_id, claim["grant_id"], claim["segment"], claim["registration_id"], job_id))
            if result.rowcount != 1:
                raise ValueError("original job does not match the reserved slot")
