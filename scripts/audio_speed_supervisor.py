"""Route a reserved speed slot through the pinned Fanren Windows Job supervisor."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace

from audio_exact_policy import load_spec
from audio_speed_bridge import ENTRY, ERRORS, allow_execution, need, pinned
from audio_speed_slots import SITE_KEYS, SpeedSlots, action_key, check_window, slot_request

SERIAL_SHA = "645b032d80abc1d4109b69b6ca9a0ef43aea5cb4ad7d5df687a905162656a939"
NONCE = "FANREN_AUDIO_SPEED_NONCE"
BUDGET = "FANREN_AUDIO_SPEED_BUDGET"


def private_voice_reference(unit):
    generation = json.dumps(unit["generation"], sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return f'{unit["identity_note"]}/{unit["preset"]}/{unit["language"]}/seed={unit["seed"]}/{generation}'


class Supervisor:
    def __init__(self, policy, site):
        workspace = Path(policy["workspace_root"])
        need(workspace.is_absolute() and workspace.is_dir(), "missing bound Windows workspace")
        self.policy, self.site, self.workspace = policy, {k: site[k] for k in SITE_KEYS}, workspace.resolve()
        self.root = self.workspace / "audio-speed-state"
        need(self.root.resolve() == self.root, "the new speed checkpoint must not redirect into an existing ledger")
        db = self.root / "slots.sqlite"
        need(db.resolve() == db, "the speed slot checkpoint must not redirect into an existing ledger")
        self.slots = SpeedSlots(db)
        self.parent = self.root / site["registration_id"] / f'r{site["target_revision"]}'
        self.directory = self.parent / site["slot_id"]
        need(self.directory.resolve() == self.directory, "the exact speed slot directory must not be redirected")

    def profile(self, held=None):
        binding = self.policy["episodes"].get(self.site["issue_id"])
        need(isinstance(binding, dict), "no pinned episode supervisor binding for this native Issue")
        entry = (self.workspace / binding["continuation"]).resolve()
        need(entry.is_relative_to(self.workspace), "episode supervisor is outside the pinned project workspace")
        episode = pinned(entry, binding["sha256"])
        need(episode.SCOPE["issue_id"] == self.site["issue_id"], "installed episode tool belongs to another Issue")
        return episode, episode.engine.load_cast(held)

    def job_context(self, profile, record):
        episode, ctx = profile
        ticket, slot = record["ticket"], self.site["slot_id"]
        scope = ticket["scope"]
        request = slot_request(ticket, self.site["registration_id"], slot)
        need(all(record[k] == v for k, v in request.items()), "reserved text, voice or adjustment no longer matches the ticket")
        turn = scope["segment_id"]
        need(isinstance(turn, str) and re.fullmatch(r"P[0-9]{3,}", turn), "expected an original P turn")
        turn = turn[1:]
        original, row = ctx.units[turn], ctx.rows[turn]
        episode_id = episode.SCOPE["episode"]
        kind = ticket.get("ticket_kind", "speed_renewal")
        need(kind in ("speed_renewal", "private_retake"), "unknown supervised audio authority type")
        if kind == "private_retake":
            need(scope["segments"] == [scope["line_text"]] and request["adjustment"] == scope.get("retake_instruction"),
                 "private retake differs from the original slot and fixed instruction")
            voice = private_voice_reference(original)
        else:
            voice = f'{original["identity_note"]}/{original["preset"]}/{original["seed"]}'
        need(voice == request["voice_reference"] and episode.engine.selection(ctx, turn)["character_id"] == original["identity_note"]
             and (scope["episode_id"], scope["transcript_revision"], scope["transcript_sha256"], scope["line_text"]) ==
             (episode_id, episode.SCOPE["text_version"], episode.SCOPE["source_sha256"], original["spoken_text"])
             and ticket["unit_id"] == f"{episode_id}:P{turn}", "ticket does not match the local frozen text or original cast")
        keys, parts = [], []
        cursor = 0
        for text in scope["segments"]:
            end = cursor + len(text)
            need(cursor < end and text == original["spoken_text"][cursor:end], "ticket segment differs from the local frozen turn")
            source = episode.engine.source_slot(turn, row, cursor, end)
            keys.append(source["id"])
            parts.append(dict(source_slot=source, spoken_text=text))
            cursor = end
        need(keys == ticket["slot_ids"] and cursor == len(original["spoken_text"]), "ticket does not preserve the original slot boundaries")
        phrase = parts[request["segment"]]
        adjustment = request["adjustment"]
        need(isinstance(adjustment, str) and adjustment.strip(), "missing the frozen speed adjustment")
        unit = {**original, **phrase, "phrases": [phrase], "text_utf8_bytes": len(phrase["spoken_text"].encode("utf-8")),
                "instruct": adjustment}
        job_ctx = SimpleNamespace(**{**vars(ctx), "units": {slot: unit}})
        serial = pinned(self.workspace / "clou99-0904/tools/dialogue_continuation.py", SERIAL_SHA)
        base = serial.base
        base.__file__, base.HERE, base.EPISODE, base.OUTPUT_ROOT = str(ENTRY), ENTRY.parent, episode.EPISODE, self.parent
        base.ISSUE, base.EPISODE_ID, base.TEXT_VERSION = self.site["issue_id"], episode_id, episode.SCOPE["text_version"]
        base.FIRST_PIECES_SHA, base.TRIGGER = episode.FIRST_SHA, record["execution"]["comment_id"]
        base.NONCE_ENV, base.BUDGET_ENV, base.PROPOSAL = NONCE, BUDGET, {}
        base.action_for = lambda _run, _slot: record["action_key"]
        binding = dict(record["execution"], grant_id=record["grant_id"], artifact_version=ticket["artifact_version"],
                       window=ticket["window"], action_key=record["action_key"], registration_revision=ticket["registration_revision"])
        base.request_binding = lambda c, key, folder: {
            **base.provenance(c), **c.units[key], "schema": "fanren.speed-supervised-slot.v1", "dispatch": binding,
            "versions": c.versions, "character_id": original["identity_note"],
            "purpose": "private_approved_retake" if kind == "private_retake" else "same_role_speed_renewal",
            "method": "generate_custom_voice", "max_generation_calls": 1,
            "output": str(folder / (key + ".wav")),
        }
        serial.GATED, serial.load = (), lambda: job_ctx
        return job_ctx, serial

    def check(self):
        record = self.slots.lookup_execution(self.site)
        result = dict(self.site, action_key=action_key(self.site), status="unclaimed")
        if record is None:
            if self.directory.exists():
                return dict(result, status="reconcile", reason="slot directory exists without its original claim")
            return result
        result.update(status="reconcile", run_id=record["execution"]["run_id"], job_id=record.get("job_id"))
        try:
            ctx, serial = self.job_context(self.profile(), record)
            slot = self.site["slot_id"]
            item, hold = serial.read_slot(ctx, slot, self.directory)
            if hold:
                return dict(result, original_job=hold)
            terminal, digest = ctx.core.read_object(ctx.controls, self.directory / "run.json")
            job = terminal["job"]
            need(job["command"] == self.command(ctx) and job["label"] == "qwen" and job["finished_utc"]
                 and item["run_id"] == result["run_id"] and item["api_action"] == result["action_key"],
                 "terminal does not belong to the original supervised action")
            return dict(result, status="complete", job_id=result["action_key"], pid=job["pid"],
                        terminal_sha256=digest, request_sha256=item["request_sha256"], wav_sha256=item["sha256"],
                        wav_path=item["path"])
        except ERRORS as exc:
            return dict(result, reason=str(exc))

    def command(self, ctx):
        site = self.site
        return [str(ctx.runtime.PYTHON), "-I", "-B", "-X", f"pycache_prefix={ctx.core.RUNTIME / 'python-cache'}",
                str(ENTRY), "win", "_worker", site["issue_id"], site["registration_id"], str(site["target_revision"]), site["slot_id"]]

    def submit(self, execution, read_live_ticket):
        observed = self.check()
        if observed["status"] != "unclaimed":
            return observed
        issue = self.site["issue_id"]
        need(self.policy.get("enable_execution") is True
             or issue in (self.policy.get("private_approval") or {}).get("execution_issues", ())
             or (self.policy.get("private_approval", {}).get("exact_policy_file")
                 and load_spec(self.policy["private_approval"]["exact_policy_file"])["issue_id"] == issue),
             "new audio execution tickets are closed on this host")
        with ExitStack() as held:
            profile = self.profile(held)
            controls, core = profile[1].controls, profile[1].core
            token = controls.token_session()
            lock = controls.Mutex(token)
            try:
                observed = self.check()
                if observed["status"] != "unclaimed":
                    return observed
                ticket = read_live_ticket()
                allow_execution(self.policy, issue, ticket)
                claim = {**slot_request(ticket, self.site["registration_id"], self.site["slot_id"]),
                         "execution": execution, "ticket": ticket, "action_key": action_key(self.site)}
                ctx, serial = self.job_context(profile, claim)
                nvml = controls.NVML(core.NVML)
                try:
                    resources = core.resources(controls, nvml)
                    check_window(ticket["window"], execution["run_id"])
                    self.root.mkdir(exist_ok=True)
                    controls.plain(self.root)
                    slots = SpeedSlots(self.slots.checkpoint, lambda _: ticket)
                    claim = slots.claim(self.site["registration_id"], self.site["slot_id"], execution=execution)
                    if claim["status"] != "claimed":
                        return self.check()
                    self.parent.mkdir(parents=True, exist_ok=True)
                    controls.plain(self.parent)
                    original = controls.supervise

                    def supervise(_argv, *args):
                        check_window(ticket["window"], execution["run_id"])
                        return original(self.command(ctx), *args)

                    controls.supervise = supervise
                    directory, terminal = serial.base.launch(ctx, self.site["slot_id"], execution["run_id"],
                                                            token["Windows_session_id"], nvml, resources)
                finally:
                    nvml.close()
            finally:
                mutex = lock.close()
            core.write_new(directory / "run.json", {**terminal, "mutex": mutex})
        result = self.check()
        if result["status"] == "complete":
            slots.record_job(claim, claim["action_key"])
        return result

    def worker(self):
        need(os.environ.get(NONCE), "worker requires the original supervised parent")
        record = self.slots.lookup_execution(self.site)
        need(record is not None and record.get("job_id") is None, "no outstanding exact native claim for this worker")
        allow_execution(self.policy, self.site["issue_id"], record["ticket"])
        _, serial = self.job_context(self.profile(), record)
        original = serial.generate_once

        def generate_once(*args):
            allow_execution(self.policy, self.site["issue_id"], record["ticket"])
            check_window(record["ticket"]["window"], record["execution"]["run_id"])
            from audio_speed_slots import guarded_generation
            return guarded_generation(record, original, args)

        serial.generate_once = generate_once
        check_window(record["ticket"]["window"], record["execution"]["run_id"])
        serial.worker(self.site["slot_id"])
