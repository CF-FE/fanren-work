"""Online direct outcome pilot for the original Fanren cover decision entry."""

import json
import os
import sqlite3
import subprocess
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

import httpx

from decision_service.project_rules import Configuration, ProjectRules, Site, instant, stable_id
from decision_service.storage import canonical
from audio_rework import (
    SCENE as AUDIO_SCENE, budget as audio_budget, project_history_enabled, scope as audio_scope, verify as verify_audio, with_project_history,
)
from audio_exact_policy import permits as permits_private_retake
from audio_exact_policy import permits_native_whole_retake
from audio_authorization import AudioApprovalError, NATIVE_CONFIRMATION_FORMAT, digest as approval_digest, render_approval_scope
from audio_authorization import verify as verify_authorization
from audio_speed_renewal import (
    authorization as speed_authorization, checked_audio_receipts, policy_receipt as speed_policy_receipt,
    retained_review_scope,
)


COVER_SCENE = "cover.internal_review"
MARKER = "FANREN-ADR005"


def uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("expected canonical native UUID")
    return value


def project_client():
    url = httpx.URL(os.environ["DECISION_PROJECT_SERVICE_URL"])
    if (url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment):
        raise ValueError("pilot service URL must be a trusted HTTPS endpoint")
    evaluate_path = f"{url.path.rstrip('/')}/v1/decisions/evaluate"

    def allow_decision_budget(request):
        if request.method == "POST" and request.url.path == evaluate_path:
            # The service shares 45 seconds between recall and inference.
            request.extensions["timeout"]["read"] = 55.0

    return httpx.Client(base_url=url, headers={"Authorization": f"Bearer {os.environ['DECISION_PROJECT_TOKEN']}"},
                        timeout=15, follow_redirects=False, trust_env=False,
                        event_hooks={"request": [allow_decision_budget]})


def response(client, method, path, **kwargs):
    answer = client.request(method, path, **kwargs)
    if answer.status_code != 200:
        raise ValueError(f"pilot service {method} returned HTTP {answer.status_code}")
    result = answer.json()
    if not isinstance(result, dict):
        raise ValueError("invalid pilot service response")
    return result


class NativeThread:
    def __init__(self, pilot, site, *, load_approval=None):
        cli = Path(os.environ["MULTICA_CLI_PATH"])
        if not cli.is_absolute() or not os.environ.get("MULTICA_TOKEN"):
            raise ValueError("the original Multica Run must supply native credentials")
        self.site = site
        self.native = [str(cli), "--workspace-id", pilot["workspace_id"]]
        self.policy = pilot
        self.load_approval = load_approval
        base = [*self.native, "issue"]
        issue = self.query([*base, "get", uuid(site.task_id)])
        if (issue["id"], issue["project_id"], issue["workspace_id"]) != (
            site.task_id, site.project_id, site.workspace_id
        ):
            raise ValueError("native Issue is outside the pilot project")
        self.issue_identifier = issue.get("identifier")
        self.comments = self.read_comments(site.origin.parent_comment_id)

    def read_comments(self, parent_id):
        rows = self.query([*self.native, "issue", "comment", "list", self.site.task_id,
                           "--thread", uuid(parent_id), "--full"])
        if not isinstance(rows, list):
            raise ValueError("invalid native thread response")
        return {row["id"]: row for row in rows if row["issue_id"] == self.site.task_id}

    @staticmethod
    def query(command):
        result = subprocess.run([*command, "--output", "json"], capture_output=True, encoding="utf-8", timeout=20)
        if result.returncode:
            raise ValueError("native Issue or thread read failed under the current Run identity")
        return json.loads(result.stdout)

    @staticmethod
    def document(row):
        content = row["content"].strip()
        if content.startswith("/note\n"):
            content = content[len("/note\n"):].lstrip()
        if content.startswith(MARKER + "\n"):
            return content[len(MARKER) + 1:] or None
        _, separator, document = content.rpartition("\n" + MARKER + "\n")
        return document if separator and document else None

    @classmethod
    def fields(cls, row):
        document = cls.document(row)
        fields = json.loads(document) if document else None
        return fields if isinstance(fields, dict) else None

    def in_scope(self, row):
        parent = self.site.origin.parent_comment_id
        current, visited = row, set()
        while current["id"] != parent:
            if current["id"] in visited or current.get("parent_id") not in self.comments:
                return False
            visited.add(current["id"])
            current = self.comments[current["parent_id"]]
        return True

    def receipt(self, identifier, kind, author):
        row = self.comments.get(uuid(identifier))
        if row is None or row["author_type"] != "agent" or row["author_id"] != uuid(author):
            raise ValueError("native receipt is missing or has a different author")
        created_at = row["created_at"]
        if row["revision"] != 1 or instant(row.get("updated_at") or created_at) != instant(created_at):
            raise ValueError("edited comments cannot establish the original event time")
        if not self.in_scope(row):
            raise ValueError("receipt is outside the frozen original thread")
        fields = self.fields(row)
        if fields is None:
            raise ValueError("missing structured native receipt")
        if fields["kind"] != kind or fields["unit_id"] != self.site.unit_id:
            raise ValueError("native receipt applies to a different action or work unit")
        if "occurred_at" in fields and instant(fields["occurred_at"]) != instant(created_at):
            raise ValueError("a different event time needs an independent native original")
        return fields, created_at

    def matching(self, kind, author):
        found = []
        for row in self.comments.values():
            if row["author_id"] != author or not self.in_scope(row):
                continue
            try:
                fields = self.fields(row)
            except ValueError:
                continue
            if fields and (fields.get("kind"), fields.get("unit_id")) == (kind, self.site.unit_id):
                found.append((row["id"], fields))
        return found

    def reference(self, identifier):
        return f"multica:{self.site.origin.instance_id}:{self.site.task_id}:comment:{uuid(identifier)}"

    def audio_relay_role(self, row):
        actor = row["author_id"]
        if row["author_type"] in ("member", "user") and actor == self.policy.get("audio_g8_member_id"):
            members = self.query([*self.native, "workspace", "member", "list"])
            if any((m["user_id"], m["workspace_id"]) == (actor, self.site.workspace_id) for m in members):
                return "g8"
        if row["author_type"] == "agent" and actor == self.policy["lead_id"]:
            project = self.query([*self.native, "project", "get", self.site.project_id])
            if (project["id"], project["workspace_id"], project["lead_type"], project["lead_id"]) == (
                self.site.project_id, self.site.workspace_id, "agent", actor
            ):
                return "project_lead"
        if row["author_type"] == "agent" and actor == self.policy.get("audio_coordinator_agent_id"):
            agent = self.query([*self.native, "agent", "get", actor])
            if (agent["id"], agent["workspace_id"], agent["system_key"], agent["archived_at"]) == (
                actor, self.site.workspace_id, "mika", None
            ):
                return "workspace_coordinator"
        raise ValueError("native audio relay actor is not currently bound to this project or workspace role")

    def approval_attachment(self, row, attachment_id):
        matches = row.get("attachments") or []
        if len(matches) != 1:
            raise AudioApprovalError("source_incomplete", "native proposal must pin one attachment")
        attachment = matches[0]
        size = attachment.get("size_bytes")
        if (attachment.get("id") != attachment_id or attachment.get("comment_id") != row["id"]
                or attachment.get("issue_id") != self.site.task_id or attachment.get("workspace_id") != self.site.workspace_id
                or attachment.get("uploader_id") != row["author_id"]
                or type(size) is not int or not 0 < size <= 65536):
            raise AudioApprovalError("source_changed", "native proposal attachment does not match the original comment")
        with tempfile.TemporaryDirectory(prefix=".audio-approval-", dir=Path.cwd()) as directory:
            command = [*self.native, "attachment", "download", uuid(attachment_id), "--output-dir", directory]
            try:
                result = subprocess.run(command, capture_output=True, timeout=20)
            except (OSError, subprocess.SubprocessError) as error:
                raise AudioApprovalError("source_unavailable", "native proposal attachment is unavailable; retry the original reference") from error
            if result.returncode:
                raise AudioApprovalError("source_unavailable", "native proposal attachment is unavailable; retry the original reference")
            files = list(Path(directory).iterdir())
            if len(files) != 1 or files[0].is_symlink() or not files[0].is_file() or files[0].stat().st_size != size:
                raise AudioApprovalError("source_changed", "downloaded proposal attachment size differs from the original")
            return files[0].read_bytes().decode("utf-8")

    def check_audio_authorization(self, scope, before, valid_until=None, *, frozen=None, legacy=False):
        proof = verify_authorization(self, scope, self.policy, before, valid_until, frozen=frozen, legacy=legacy,
                                     load_approval=self.load_approval)
        if frozen is not None and proof != frozen:
            raise ValueError("audio authorization origin differs from the frozen proof")
        return proof


class ReadOnlyProjectRules(ProjectRules):
    def __init__(self, config, checkpoint):
        self.config = Configuration.model_validate(config)
        self.checkpoint = Path(checkpoint)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.checkpoint.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            yield conn


class Pilot:
    def __init__(self, config, checkpoint, policy, client, *, read_only=False):
        self.rules = (ReadOnlyProjectRules if read_only else ProjectRules)(config, checkpoint)
        self.policy = policy
        self.client = client
        self.root = f"/v2/projects/{uuid(policy['project_id'])}"
        if read_only:
            return
        with self.rules.transaction() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS fanren_outcome_units (
                id TEXT PRIMARY KEY, prepare TEXT NOT NULL, selected TEXT, snapshot TEXT NOT NULL
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS fanren_outcome_outbox (
                id TEXT NOT NULL REFERENCES fanren_outcome_units(id), operation TEXT NOT NULL,
                revision INTEGER NOT NULL, body TEXT NOT NULL, receipt TEXT,
                PRIMARY KEY (id, operation, revision)
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS fanren_audio_authorization_uses (
                origin_ref TEXT PRIMARY KEY, registration_id TEXT NOT NULL UNIQUE
                    REFERENCES fanren_outcome_units(id)
            )""")

    def thread(self, site):
        def load_approval(request_id):
            try:
                answer = self.client.get(f"{self.root}/approvals/{request_id}")
            except httpx.RequestError as error:
                raise AudioApprovalError("source_unavailable", "private audio approval service is unavailable; retry the same request") from error
            if answer.status_code == 404:
                raise AudioApprovalError("source_not_found", "the private audio approval request was not found under the original project and request ID")
            if answer.status_code in (408, 425, 429) or answer.status_code >= 500:
                raise AudioApprovalError("source_unavailable", "private audio approval service is unavailable; retry the same request")
            if answer.status_code != 200:
                raise ValueError(f"pilot service GET returned HTTP {answer.status_code}")
            result = answer.json()
            if not isinstance(result, dict):
                raise ValueError("invalid private audio approval response")
            data = result.get("approval", result)
            if not isinstance(data, dict):
                raise ValueError("invalid private audio approval receipt")
            return data

        return NativeThread(self.policy, site, load_approval=load_approval)

    def prepare(self, raw):
        site = Site.model_validate(raw["snapshot"])
        allowed = self.policy
        windows = allowed.get("scene_enabled_at") or {COVER_SCENE: allowed.get("enabled_at")}
        enabled_at = windows.get(site.scene)
        if (site.origin is None or site.evidence_ready_at is None
                or site.sample_kind != "natural" or (site.prior_registration_id is not None and site.scene != AUDIO_SCENE)
                or (site.workspace_id, site.project_id, site.origin.instance_id, site.owner_ref) !=
                (allowed["workspace_id"], allowed["project_id"], allowed["instance_id"], f"agent:{allowed['lead_id']}")
                or site.scene not in (COVER_SCENE, AUDIO_SCENE) or enabled_at is None
                or instant(site.observed_at) < instant(enabled_at)):
            raise ValueError("only a fresh natural Fanren registration in an enabled scene can use this pilot")
        thread = self.thread(site)
        comment_id = raw["prepare_comment_id"]
        fields, _ = thread.receipt(comment_id, "prepare", allowed["lead_id"])
        receipt_at = thread.comments[comment_id]["created_at"]
        if (fields["execution_started"] is not False
                or instant(receipt_at) < instant(enabled_at)
                or instant(receipt_at) > instant(site.observed_at)
                or (fields["artifact_version"], fields["goal_scope"], fields["criterion"], fields["acceptance_node"])
                != (site.target_version, site.goal_scope, site.success_criteria, site.acceptance_node)):
            raise ValueError("fresh native pre-execution scope does not match the decision snapshot")
        if site.scene == AUDIO_SCENE and (
            fields.get("audio_scope") != audio_scope(site.facts)
            or site.facts["defect_confirmed"] is not True or site.facts["scope_verified"] is not True
            or site.facts["action_authorized"] is not True
        ):
            raise AudioApprovalError("prepare_scope_mismatch", "the original audio defect and exact pre-execution segment scope must be confirmed")
        authorization = None
        if site.scene == AUDIO_SCENE:
            identifier = stable_id("registration", site.identity())
            with self.rules.transaction() as conn:
                old = conn.execute("SELECT prepare FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone()
            frozen = json.loads(old["prepare"]).get("audio_authorization") if old else None
            if "speed_adjustments" in site.facts:
                if frozen is None:
                    authorization = speed_authorization(self, thread, receipt_at)
                else:
                    if frozen["role"] != "speed_renewal" or frozen["poster"] != speed_policy_receipt(thread, receipt_at):
                        raise ValueError("standing speed approval differs from the frozen original")
                    authorization = frozen
            else:
                authorization = thread.check_audio_authorization(audio_scope(site.facts), receipt_at,
                    frozen=frozen, legacy=old is not None and frozen is None)
        producer, reviewer = uuid(fields["producer_id"]), uuid(fields["reviewer_id"])
        if reviewer in (allowed["lead_id"], producer):
            raise ValueError("independent native reviewer must differ from both lead and producer")
        preparation = {"comment_id": comment_id, "producer_id": producer, "reviewer_id": reviewer,
                       "comment_revision": thread.comments[comment_id]["revision"]}
        if authorization is not None:
            preparation["audio_authorization"] = authorization
        return site, preparation

    def audio_approval_check(self, raw):
        snapshot = raw["snapshot"]
        if snapshot.get("scene") != AUDIO_SCENE or "speed_adjustments" in snapshot["facts"]:
            raise ValueError("audio approval preflight is for one-off audio targeted rework")
        audio_budget(snapshot["facts"])
        try:
            site, prep = self.prepare(raw)
            identifier = stable_id("registration", site.identity())
            with self.rules.transaction() as conn:
                if conn.execute("SELECT 1 FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone():
                    return {"status": "recover_existing", "registration_id": identifier}
                proof = prep["audio_authorization"]
                conflict = self.existing_audio_proof(conn, identifier, site, proof)
                if conflict:
                    return {"status": "recover_existing", "registration_id": conflict}
        except AudioApprovalError as error:
            return {"status": "blocked", "reason_code": error.code, "reason": str(error)}
        return {"status": "verified", "proof_role": proof["role"], "origin_ref": proof["origin"]["ref"],
                "prepare_comment_id": prep["comment_id"], "scope_sha256": approval_digest(render_approval_scope(proof["scope"]))}

    def business_input(self, snapshot, source=None):
        site = Site.model_validate(snapshot)
        identifier = stable_id("registration", site.identity())
        with self.rules.transaction() as conn:
            row = conn.execute("SELECT 1 FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone()
            if row:
                preparation, selected, _ = self.state(conn, identifier)
                return {"snapshot": snapshot, "prepare_comment_id": preparation["comment_id"],
                        "source_reference": selected if source is None else source}
            if conn.execute("SELECT 1 FROM sites WHERE id=?", (identifier,)).fetchone():
                return None
        policy = self.policy
        windows = policy.get("scene_enabled_at") or {COVER_SCENE: policy.get("enabled_at")}
        enabled = windows.get(site.scene)
        if (enabled is None or site.sample_kind != "natural"
                or (site.prior_registration_id is not None and site.scene != AUDIO_SCENE)
                or site.origin is None or instant(site.observed_at) < instant(enabled)
                or (site.workspace_id, site.project_id, site.origin.instance_id, site.owner_ref) != (
                    policy["workspace_id"], policy["project_id"], policy["instance_id"], f"agent:{policy['lead_id']}"
                )):
            return None
        if not os.environ.get("MULTICA_CLI_PATH") or not os.environ.get("MULTICA_TOKEN"):
            return None
        try:
            thread = NativeThread(policy, site)
        except (ValueError, subprocess.SubprocessError, OSError):
            return None
        preparation = [cid for cid, fields in thread.matching("prepare", policy["lead_id"])
                       if fields.get("artifact_version") == site.target_version]
        if len(preparation) > 1:
            raise ValueError("more than one native preparation matches the same new unit and version")
        if not preparation:
            return None
        return {"snapshot": snapshot, "prepare_comment_id": preparation[0], "source_reference": source}

    def has_business_outcome(self, identifier):
        with self.rules.transaction() as conn:
            return conn.execute("SELECT 1 FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone() is not None

    def check_audio_application(self, identifier, record):
        if not isinstance(record, dict) or (record.get("kind"), record.get("effective_candidate_id")) != (
            "application", "retake-segment"
        ):
            return
        with self.rules.transaction() as conn:
            if not conn.execute("SELECT 1 FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone():
                return
            prep, _, snapshot = self.state(conn, identifier)
            proof = prep.get("audio_authorization")
            if proof is None:
                return
            target = conn.execute("""SELECT receipt FROM fanren_outcome_outbox
                WHERE id=? AND operation='target' AND receipt IS NOT NULL""", (identifier,)).fetchone()
        if target is None:
            raise ValueError("audio retake needs its confirmed online target before adoption")
        site = Site.model_validate(snapshot)
        thread = self.thread(site)
        references = record["evidence_refs"]
        matches = [cid for cid, item in thread.matching("adoption", self.policy["lead_id"])
                   if thread.reference(cid) in references and item.get("artifact_version") == site.target_version
                   and item.get("candidate_id") == "retake-segment"]
        if len(matches) != 1:
            raise ValueError("audio retake adoption needs one exact native owner receipt")
        item, occurred = thread.receipt(matches[0], "adoption", self.policy["lead_id"])
        frozen = json.loads(target["receipt"])["target"]
        if ((item.get("registration_id"), item.get("registration_revision")) !=
                (identifier, frozen["registration_revision"])
                or instant(occurred) != instant(record["observed_at"])
                or instant(occurred) < instant(frozen["frozen_at"])):
            raise ValueError("audio adoption does not match the confirmed native target and time")
        if proof["role"] == "speed_renewal":
            current = speed_authorization(self, thread, occurred, allow_newer_review=True)
            if any(current[key] != proof[key] for key in ("authority_key", "poster", "scope", "renewal")):
                raise ValueError("the prior speed failure or eligible segments changed before adoption")
        else:
            thread.check_audio_authorization(audio_scope(site.facts), occurred, frozen=proof)

    def _native_whole_ticket(self, site, proof):
        policy = self.policy.get("audio_native_whole_retake")
        if site.scene != AUDIO_SCENE or not policy or not proof or proof["role"] != "direct":
            return None
        origin, scope = proof["origin"], proof["scope"]
        if (origin.get("format") != NATIVE_CONFIRMATION_FORMAT or "proposal" not in origin or "retake_instruction" in scope
                or origin["ref"] != site.facts["action_authorization_ref"] or scope["segments"] != [scope["line_text"]]):
            return None
        slot = f"T{scope['segment_id'][1:]}_000_{len(scope['line_text']):03d}"
        if origin["proposal"]["slot_ids"] != [slot]:
            return None
        request = dict(workspace_id=site.workspace_id, project_id=site.project_id, issue_id=site.task_id,
                       prior_registration_id=site.prior_registration_id, approval_ref=origin["ref"],
                       artifact_version=site.target_version, slot_id=slot, limit=scope["max_generation_per_segment"])
        if not permits_native_whole_retake(policy, request):
            return None
        return {"ticket_kind": "native_whole_retake", "approval_ref": origin["ref"],
                "prior_registration_id": site.prior_registration_id, "slot_ids": [slot], "indexes": [0],
                "adjustments": {"0": None}}

    def _native_whole_lineage(self, conn, site):
        previous, state = self.rules.load_site(conn, site.prior_registration_id)
        unchanged = ("episode_id", "segment_id", "transcript_revision", "transcript_sha256", "line_text", "voice_reference")
        parts = previous.facts.get("segments", [])
        if (state["route"] != "v2" or previous.identity()[:5] != site.identity()[:5]
                or previous.target_version == site.target_version or previous.sample_kind != site.sample_kind
                or previous.unit_id_source != site.unit_id_source or previous.acceptance_node != site.acceptance_node
                or instant(previous.observed_at) >= instant(site.observed_at) or not isinstance(parts, list)
                or len(parts) < 2 or "".join(parts) != site.facts["line_text"]
                or any(previous.facts.get(key) != site.facts[key] for key in unchanged)):
            raise ValueError("whole-turn successor must link the exact previous split of the same source unit and node")
        return previous

    def _check_native_whole_failure(self, site, previous):
        outcome = self.current(site.prior_registration_id, "/outcome")
        target, decisive = outcome.get("target") or {}, outcome.get("decisive") or {}
        verification = decisive.get("verification") or {}
        if (outcome.get("status") != "not_met" or (target.get("registration_id"), target.get("project_id"),
                target.get("artifact_version")) != (site.prior_registration_id, site.project_id, previous.target_version)
                or verification.get("evidence_ref") != site.facts["defect_ref"]
                or instant(decisive["recorded_at"]) >= instant(site.observed_at)):
            raise ValueError("whole-turn successor needs its current verified predecessor failure")

    def _explicit_speed_lineage(self, conn, site, proof):
        source = site.prior_registration_id
        _, _, business = self.state(conn, source)
        prior = Site.model_validate(business)
        ledger, state = self.rules.load_site(conn, source)
        if (prior.goal_scope, prior.success_criteria) == (ledger.goal_scope, ledger.success_criteria):
            return None  # Ordinary renewals still use the existing same-goal path.
        coords = (*site.identity()[:5], site.acceptance_node, site.sample_kind, site.unit_id_source)
        if (state["route"] != "v2" or any((*record.identity()[:5], record.acceptance_node, record.sample_kind,
                record.unit_id_source) != coords for record in (prior, ledger)) or prior.identity() != ledger.identity()
                or prior.target_version != ledger.target_version or site.target_version == prior.target_version
                or instant(prior.observed_at) >= instant(site.observed_at)
                or (site.goal_scope, site.success_criteria) != (prior.goal_scope, prior.success_criteria)):
            raise AudioApprovalError("scope_mismatch", "speed renewal must preserve the predecessor whole-turn goal and original lineage")
        renewal = proof["renewal"]
        standard = prior.facts["speed_standard"]
        slot = f"T{site.facts['segment_id'][1:]}_000_{len(site.facts['line_text']):03d}"
        if (renewal["source_registration_id"] != source or prior.facts["segments"] != [prior.facts["line_text"]]
                or site.facts["segments"] != [site.facts["line_text"]] or renewal["slot_ids"] != [slot]
                or canonical(renewal["indexes"]) != "[0]" or renewal["reuse"] != {}
                or site.facts["speed_standard"] != standard or renewal["minimum_ratio_bps"] != standard["minimum_ratio_bps"]):
            raise AudioApprovalError("scope_mismatch", "explicit speed renewal must preserve the original whole slot and frozen standard")
        saved = conn.execute("""SELECT body, receipt FROM fanren_outcome_outbox
            WHERE id=? AND operation='target' AND revision=1 AND receipt IS NOT NULL""", (source,)).fetchone()
        if saved is not None:
            body, target = json.loads(saved["body"]), json.loads(saved["receipt"])["target"]
            explicit = body.get("target")
            expected = (source, site.project_id, site.scene, site.sample_kind, prior.target_version, site.acceptance_node,
                        ledger.goal_scope, prior.success_criteria, body["registration_revision"])
            if (explicit and all(target.get(key) == value for key, value in explicit.items())
                    and tuple(target.get(key) for key in ("registration_id", "project_id", "scene_id", "sample_kind",
                        "artifact_version", "node_id", "goal_id", "criterion", "registration_revision")) == expected
                    and explicit["recheck_condition"] == f"{prior.goal_scope}\n{prior.recheck_condition or prior.acceptance_node}"):
                return ledger
        raise AudioApprovalError("source_unverified", "speed renewal requires the predecessor's confirmed explicit whole-turn target")

    @staticmethod
    def _explicit_audio_target(site, previous, preparation):
        proof = preparation["audio_authorization"]
        origin = proof["origin"]
        native_refs = [proof["poster"]["ref"], origin["ref"]]
        if proposal := origin.get("proposal"):
            native_refs.append(proposal["ref"])
        native_refs.append(site.facts["defect_ref"])
        return dict(goal_id=previous.goal_scope, criterion=site.success_criteria,
                    recheck_condition=f"{site.goal_scope}\n{site.recheck_condition or site.acceptance_node}",
                    evidence_refs=list(dict.fromkeys([
                        f"multica:{site.origin.instance_id}:{site.task_id}:comment:{preparation['comment_id']}",
                        *native_refs,
                    ])))

    def speed_ticket(self, identifier):
        identifier = uuid(identifier)
        with self.rules.transaction() as conn:
            row = conn.execute("SELECT prepare, snapshot FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone()
            target = conn.execute("""SELECT body, receipt FROM fanren_outcome_outbox
                WHERE id=? AND operation='target' AND receipt IS NOT NULL""", (identifier,)).fetchone()
            reserved = conn.execute("SELECT origin_ref FROM fanren_audio_authorization_uses WHERE registration_id=?",
                                    (identifier,)).fetchone()
        preparation = json.loads(row["prepare"]) if row else {}
        proof = preparation.get("audio_authorization")
        if not proof or target is None:
            return None
        site = Site.model_validate_json(row["snapshot"])
        private = proof["role"] == "private_approval"
        if private:
            config = self.policy.get("audio_private_approval") or {}
            bound = proof["scope"]
            if (site.unit_id in config.get("protected_units", {}).get(site.task_id, ())
                    or reserved is None or reserved["origin_ref"] != proof["origin"]["ref"]
                    or bound["segments"] != [bound["line_text"]]
                    or type(bound["max_generation_per_segment"]) is not int
                    or bound["max_generation_per_segment"] != 1 or not bound.get("retake_instruction")):
                return None
            slot = f"T{bound['segment_id'][1:]}_000_{len(bound['line_text']):03d}"
            approval_id = proof["origin"]["request_id"]
            request = dict(workspace_id=site.workspace_id, project_id=site.project_id, issue_id=site.task_id,
                           approval_request_id=approval_id, slot_id=slot, artifact_version=site.target_version,
                           limit=bound["max_generation_per_segment"])
            if not permits_private_retake(config, request):
                return None
            grant_id = stable_id("fanren-private-retake-slot", [*site.identity()[:5], site.target_version, slot])
            slots = {"ticket_kind": "private_retake", "approval_request_id": approval_id, "slot_ids": [slot], "indexes": [0],
                     "adjustments": {"0": bound["retake_instruction"]}}
        elif proof["role"] == "speed_renewal" and (policy := self.policy.get("audio_speed_renewal")):
            slots = proof["renewal"]
            grant_id = proof["authority_key"]
            if "execution_ticket_source" in policy:
                selected = policy["execution_ticket_source"]
                authorized = [slots["slot_ids"][index] for index in slots["indexes"]]
                if (not isinstance(selected, dict)
                        or (selected.get("registration_id"), selected.get("artifact_sha256"), selected.get("slot_ids")) != (
                            slots["source_registration_id"], slots["artifact_sha256"], authorized)):
                    return None
        elif slots := self._native_whole_ticket(site, proof):
            if reserved is None or reserved["origin_ref"] != slots["approval_ref"]:
                return None
            grant_id = stable_id("fanren-native-whole-retake", [*site.identity()[:5], slots["approval_ref"], slots["slot_ids"][0]])
        else:
            return None
        applied = self.confirmed_registration(identifier)
        application = applied["application"]
        if not application or application["effective_candidate_id"] != "retake-segment" or applied["first_effective_action"]:
            return None
        self.check_audio_application(identifier, {"kind": "application", **application})
        frozen = json.loads(target["receipt"])["target"]
        current = self.current(identifier, "/outcome")
        fields = ("registration_id", "project_id", "registration_revision", "frozen_at")
        if current["status"] != "pending" or any(current["target"][k] != frozen[k] for k in fields):
            raise ValueError("the exact live target no longer matches this unexecuted speed registration")
        explicit = json.loads(target["body"]).get("target")
        if (slots.get("ticket_kind") == "native_whole_retake" and not explicit) or (
                explicit and (any(current["target"].get(key) != value for key, value in explicit.items())
                              or current["target"].get("artifact_version") != site.target_version)):
            raise ValueError("the original explicit whole-turn target differs from the live target")
        return {"registration_id": identifier, "registration_revision": applied["revision"],
                "target_revision": frozen["registration_revision"],
                "workspace_id": site.workspace_id, "project_id": site.project_id, "issue_id": site.task_id,
                "thread_id": site.origin.parent_comment_id, "producer_id": preparation["producer_id"],
                "unit_id": site.unit_id, "artifact_version": site.target_version, "grant_id": grant_id,
                "scope": audio_scope(site.facts), **slots}

    def recover_outcomes(self, identifier=None):
        if identifier is None:
            with self.rules.transaction() as conn:
                open_units = [row["id"] for row in conn.execute("""
                    SELECT DISTINCT id FROM fanren_outcome_outbox WHERE receipt IS NULL ORDER BY id
                """)]
            return {unit: self.flush(unit) for unit in open_units}
        if not self.has_business_outcome(identifier):
            return {"status": "original"}
        delivered = self.flush(identifier)
        with self.rules.transaction() as conn:
            prep, selected, snapshot = self.state(conn, identifier)
            existing = conn.execute("""SELECT operation, revision, body, receipt FROM fanren_outcome_outbox WHERE id=?""",
                                    (identifier,)).fetchall()
        if not any(row["operation"] == "target" and row["receipt"] is not None for row in existing):
            return {"status": "target_pending", "delivery": delivered}
        thread = NativeThread(self.policy, Site.model_validate(snapshot))
        try:
            application = self.confirmed_registration(identifier)
        except ValueError:
            return {"status": "registration_pending", "delivery": delivered}
        observations = [row for row in existing if row["operation"] == "observe"]
        seen = {json.loads(row["body"])["verification"]["event_id"] for row in observations}
        if application.get("application") is not None and application.get("first_effective_action") is not None:
            for cid, verification in thread.matching("verification", prep["reviewer_id"]):
                if cid in seen:
                    continue
                if prep.get("audio_authorization") and verification.get("audio_scope") != audio_scope(snapshot["facts"]):
                    if not (identifier in self.policy.get("audio_prior_speed_standards", {})
                            and retained_review_scope(thread.site, identifier, verification)):
                        continue
                execution_id = verification["execution_comment_id"]
                execution, _ = thread.receipt(execution_id, "execution", prep["producer_id"])
                revision = max((row["revision"] for row in observations), default=0) + 1
                result = self.observe(identifier, {
                    "application_registration_revision": application["revision"], "revision": revision,
                    "adoption_comment_id": execution["adoption_comment_id"], "execution_comment_id": execution_id,
                    "verification_comment_id": cid,
                })
                delivered.extend(result["delivery"])
                break
        if selected is not None and not any(row["operation"] == "use" for row in existing):
            uses = [(cid, fields) for cid, fields in thread.matching("use", self.policy["lead_id"])
                    if fields.get("source_reference") == selected]
            if len(uses) > 1:
                raise ValueError("more than one native effect declares the same frozen source")
            if uses:
                cid, fields = uses[0]
                use = self.use(identifier, {"registration_revision": fields.get("registration_revision", 1),
                                            "effect_comment_id": cid})
                delivered.extend(use["delivery"])
        observation_received = any(row["receipt"] is not None for row in observations) or any(
            "observation" in receipt for receipt in delivered
        )
        return {"status": "recorded" if observation_received else "awaiting_verification", "delivery": delivered}

    def recall(self, raw, cursor=None):
        site, _ = self.prepare(raw)
        params = {"scene_id": site.scene, "sample_kind": "natural", "limit": 50}
        if cursor is not None:
            params["cursor"] = uuid(cursor)
        page = response(self.client, "GET", self.root + "/decision-outcomes", params=params)
        return {"items": [item for item in page["items"] if item["eligible_for_reuse"]
                          and instant(item["decisive"]["recorded_at"]) < instant(site.observed_at)],
                "next_cursor": page["next_cursor"]}

    def state(self, conn, identifier):
        row = conn.execute("SELECT prepare, selected, snapshot FROM fanren_outcome_units WHERE id=?",
                           (uuid(identifier),)).fetchone()
        if row is None:
            raise ValueError("this registration was not started under the pilot")
        return json.loads(row["prepare"]), json.loads(row["selected"] or "null"), json.loads(row["snapshot"])

    def current(self, identifier, suffix, **params):
        return response(self.client, "GET", f"{self.root}/registrations/{uuid(identifier)}{suffix}", params=params)

    def confirmed_registration(self, identifier, revision=None):
        with self.rules.transaction() as conn:
            site, state = self.rules.load_site(conn, uuid(identifier))
            row = conn.execute("""SELECT revision, body, receipt FROM outbox
                WHERE site_id=? AND operation='registration' AND receipt IS NOT NULL
                  AND (? IS NULL OR revision=?)
                ORDER BY revision DESC LIMIT 1""", (identifier, revision, revision)).fetchone()
        if row is None or site.project_id != self.policy["project_id"] or state["route"] != "v2":
            raise ValueError("the exact project registration has no confirmed source receipt")
        if json.loads(row["receipt"]) != {"registration_id": identifier, "revision": row["revision"]}:
            raise ValueError("the registration receipt does not match the frozen source payload")
        return json.loads(row["body"])

    def stage(self, identifier, operation, revision, body):
        encoded = canonical(body)
        with self.rules.transaction() as conn:
            old = conn.execute("""SELECT body FROM fanren_outcome_outbox
                WHERE id=? AND operation=? AND revision=?""", (identifier, operation, revision)).fetchone()
            if old is not None:
                if old["body"] != encoded:
                    raise ValueError("same pilot event has different frozen evidence")
            else:
                conn.execute("INSERT INTO fanren_outcome_outbox VALUES (?,?,?,?,NULL)",
                             (identifier, operation, revision, encoded))

    def flush(self, identifier):
        with self.rules.transaction() as conn:
            self.state(conn, identifier)
            work = conn.execute("""SELECT * FROM fanren_outcome_outbox
                WHERE id=? AND receipt IS NULL ORDER BY rowid""", (identifier,)).fetchall()
        routes = {"target": "/outcome/target", "observe": "/outcome/observations", "use": "/outcome-uses"}
        saved = []
        for row in work:
            body = json.loads(row["body"])
            result = response(self.client, "POST", f"{self.root}/registrations/{identifier}{routes[row['operation']]}", json=body)
            item = result[{"target": "target", "observe": "observation", "use": "use"}[row["operation"]]]
            explicit = body.get("target") if row["operation"] == "target" else None
            if explicit and any(item.get(key) != value for key, value in explicit.items()):
                raise ValueError("the online receipt does not freeze the exact explicit audio target")
            if (item["registration_id"], item["project_id"]) != (identifier, self.policy["project_id"]):
                raise ValueError("service acknowledgement has different pilot scope")
            with self.rules.transaction() as conn:
                conn.execute("""UPDATE fanren_outcome_outbox SET receipt=?
                    WHERE id=? AND operation=? AND revision=? AND receipt IS NULL""",
                    (canonical(result), identifier, row["operation"], row["revision"]))
            saved.append(result)
        return saved

    def existing_audio_proof(self, conn, identifier, site, proof):
        origin = proof["origin"]
        key = proof.get("authority_key", origin["ref"])
        refs = {key}
        if attestation := origin.get("attestation"):
            refs.add(attestation["ref"])
        elif not proof.get("authority_key"):
            origin_comment = origin["ref"].rpartition(":comment:")[2]
            for private in self.policy.get("audio_external_approvals", {}).values():
                pinned = private["attestation"]
                if (pinned["comment_id"], pinned["sha256"], private["original"]["actor_id"]) == (
                    origin_comment, origin["sha256"], origin["actor_id"]
                ):
                    refs.add(private["original"]["ref"])
        for ref in sorted(refs):
            row = conn.execute("""SELECT registration_id FROM fanren_audio_authorization_uses WHERE origin_ref=?
                UNION ALL SELECT id FROM fanren_outcome_units
                WHERE json_extract(prepare, '$.audio_authorization') IS NULL
                  AND json_extract(snapshot, '$.scene')=?
                  AND json_extract(snapshot, '$.facts.action_authorization_ref')=?""", (ref, AUDIO_SCENE, ref)).fetchone()
            if row:
                return row[0]
        row = conn.execute("""SELECT id FROM fanren_outcome_units
            WHERE id != ? AND json_extract(snapshot, '$.scene') = ?
              AND json_extract(snapshot, '$.workspace_id') = ?
              AND json_extract(snapshot, '$.project_id') = ?
              AND json_extract(snapshot, '$.task_id') = ?
              AND json_extract(snapshot, '$.unit_id') = ?
              AND json_extract(snapshot, '$.target_version') = ?""",
            (identifier, AUDIO_SCENE, site.workspace_id, site.project_id, site.task_id,
             site.unit_id, site.target_version)).fetchone()
        return row[0] if row else None

    def reserve_audio_proof(self, conn, identifier, site, proof):
        if self.existing_audio_proof(conn, identifier, site, proof):
            raise ValueError("the original audio slot already belongs to a frozen registration or shares its approval; recover that registration")
        key = proof.get("authority_key", proof["origin"]["ref"])
        conn.execute("INSERT INTO fanren_audio_authorization_uses VALUES (?,?)", (key, identifier))

    def register(self, raw):
        site, preparation = self.prepare(raw)
        staged = site.model_dump()
        identifier = stable_id("registration", site.identity())
        staged["facts"].pop("prior_direct_outcome", None)
        if proof := preparation.get("audio_authorization"):
            refs = [proof["poster"]["ref"], proof["origin"]["ref"]]
            if attestation := proof["origin"].get("attestation"):
                refs.append(attestation["ref"])
            origin = proof["origin"]
            if origin.get("format") == NATIVE_CONFIRMATION_FORMAT:
                excluded_id = self.policy["audio_native_confirmation_links"][origin["ref"]]["excluded_delegation_comment_id"]
                excluded = (excluded_id, f"multica:{site.origin.instance_id}:{site.task_id}:comment:{excluded_id}")
                if site.native_ref in excluded:
                    raise AudioApprovalError("source_unverified", "the audit-only delegation cannot be the registration source")
                staged["evidence_refs"] = [ref for ref in staged["evidence_refs"] if ref not in excluded]
                refs.append(origin["proposal"]["ref"])
            if historic := proof.get("renewal", {}).get("historical_standard_ref"):
                refs.append(historic)
            staged["evidence_refs"] = list(dict.fromkeys([*staged["evidence_refs"], *refs]))
        selected = raw.get("source_reference")
        project_history = project_history_enabled(self.rules, site)
        native_whole = self._native_whole_ticket(site, proof)
        with self.rules.transaction() as conn:
            lineage = self._native_whole_lineage(conn, site) if native_whole else None
            if site.scene == AUDIO_SCENE and proof and proof["role"] == "speed_renewal":
                lineage = self._explicit_speed_lineage(conn, site, proof)
                if lineage is not None and selected is not None and selected["registration_id"] != site.prior_registration_id:
                    raise AudioApprovalError("scope_mismatch", "explicit speed renewal must cite its verified predecessor")
            old = conn.execute("SELECT 1 FROM fanren_outcome_units WHERE id=?", (identifier,)).fetchone()
            if old:
                saved_prepare, saved_selection, saved_snapshot = self.state(conn, identifier)
                expected = dict(saved_snapshot, facts={
                    key: value for key, value in saved_snapshot["facts"].items() if key != "prior_direct_outcome"
                })
                if project_history:
                    staged = with_project_history(conn, identifier, staged, raw["snapshot"], expected)
                if (saved_prepare, saved_selection, expected) != (preparation, selected, staged):
                    raise ValueError("the pilot registration was already frozen with a different input")
            else:
                saved_snapshot = None
                if project_history:
                    staged = with_project_history(conn, identifier, staged, raw["snapshot"])
        if saved_snapshot is None:
            if native_whole:
                self._check_native_whole_failure(site, lineage)
            self.recall(raw)
            if selected is not None:
                if selected["project_id"] != site.project_id:
                    raise ValueError("prior result is outside the accepted pilot project")
                prior = self.current(selected["registration_id"], f"/outcome/observations/{int(selected['revision'])}")
                if (prior["reference"] != selected or not prior["current"] or prior["target"]["scene_id"] != site.scene
                        or prior["target"]["sample_kind"] != "natural"
                        or instant(prior["observation"]["recorded_at"]) >= instant(site.observed_at)):
                    raise ValueError("prior result was not current and available before this decision")
                staged["facts"]["prior_direct_outcome"] = {
                    "reference": selected, "outcome": prior["observation"]["outcome"],
                    "criterion": prior["target"]["criterion"], "reason": prior["observation"]["reason"],
                    "evidence_refs": prior["observation"]["evidence_refs"],
                }
            with self.rules.transaction() as conn:
                if lineage is not None:
                    self.check_speed_successor(conn, site, identifier, preparation)
                elif site.prior_registration_id is not None:
                    previous, state = self.rules.load_site(conn, site.prior_registration_id)
                    if (state["route"] != "v2" or previous.identity()[:5] != site.identity()[:5]
                            or previous.target_version == site.target_version
                            or (previous.goal_scope, previous.success_criteria, previous.acceptance_node,
                                previous.sample_kind, previous.unit_id_source) != (
                                site.goal_scope, site.success_criteria, site.acceptance_node,
                                site.sample_kind, site.unit_id_source)
                            or instant(site.observed_at) < instant(previous.observed_at)):
                        raise ValueError("audio successor must link the existing source unit, goal and node with a new version")
                    self.check_speed_successor(conn, site, identifier, preparation)
                elif conn.execute("""SELECT 1 FROM sites
                    WHERE json_extract(input,'$.project_id')=? AND json_extract(input,'$.task_id')=?
                      AND json_extract(input,'$.unit_id')=? AND json_extract(input,'$.scene')=?""",
                    (site.project_id, site.task_id, site.unit_id, site.scene)).fetchone():
                    raise ValueError("link the prior registration when continuing the same unit")
                conn.execute("INSERT INTO fanren_outcome_units VALUES (?,?,?,?)",
                             (identifier, canonical(preparation), canonical(selected), canonical(staged)))
                if authorization := preparation.get("audio_authorization"):
                    self.reserve_audio_proof(conn, identifier, site, authorization)
            saved_snapshot = staged
        # The ledger freezes the predecessor's lineage identity. The pilot
        # snapshot and explicit target retain the new, approved execution scope.
        ledger_snapshot = saved_snapshot if lineage is None else dict(
            saved_snapshot, goal_scope=lineage.goal_scope, success_criteria=lineage.success_criteria)
        result = self.rules.register(ledger_snapshot)
        if result["route"] != "v2":
            raise ValueError("the installed binding does not enable this new unit")
        self.rules.flush(self.client, retry_feedback=True)
        with self.rules.transaction() as conn:
            frozen = conn.execute("""SELECT revision FROM outbox
                WHERE site_id=? AND operation='registration' AND receipt IS NOT NULL
                ORDER BY revision DESC LIMIT 1""", (identifier,)).fetchone()
            known = conn.execute("""SELECT body FROM fanren_outcome_outbox WHERE id=? AND operation='target'""",
                                 (identifier,)).fetchone()
        if known is None and frozen is None:
            raise ValueError("registration receipt is pending; retry the same snapshot before execution")
        if known is None:
            body = {"registration_revision": frozen["revision"]}
            if lineage is not None:
                body["target"] = self._explicit_audio_target(site, lineage, preparation)
            self.stage(identifier, "target", 1, body)
        self.flush(identifier)
        with self.rules.transaction() as conn:
            receipt = conn.execute("""SELECT receipt FROM fanren_outcome_outbox
                WHERE id=? AND operation='target' AND revision=1""", (identifier,)).fetchone()["receipt"]
        output = {"registration": self.rules.inspect(identifier), "target_receipt": json.loads(receipt)}
        if authorization := preparation.get("audio_authorization"):
            output["audio_authorization"] = {
                "role": authorization["role"], "scope": authorization["scope"],
                **{key: {field: value for field, value in authorization[key].items()
                         if field not in ("raw_text", "attestation")} for key in ("origin", "poster")},
            }
            origin = output["audio_authorization"]["origin"]
            if "proposal" in origin:
                origin["proposal"] = {field: value for field, value in origin["proposal"].items() if field != "raw_text"}
            if attestation := authorization["origin"].get("attestation"):
                output["audio_authorization"]["attestation_ref"] = attestation["ref"]
            if authorization["role"] == "speed_renewal":
                output["audio_authorization"]["renewal"] = authorization["renewal"]
        return output

    def check_speed_successor(self, conn, site, identifier, preparation):
        candidate = preparation.get("audio_authorization") or {}
        earlier = conn.execute("""SELECT prepare FROM fanren_outcome_units
            WHERE id<>? AND json_extract(snapshot, '$.prior_registration_id')=?""",
            (identifier, site.prior_registration_id)).fetchall()
        if any(candidate.get("role") == "speed_renewal"
               or (json.loads(row["prepare"]).get("audio_authorization") or {}).get("role") == "speed_renewal"
               for row in earlier):
            raise ValueError("the prior failure already has a successor registration; recover its original round")

    def observe(self, identifier, raw):
        with self.rules.transaction() as conn:
            prep, _, snapshot = self.state(conn, identifier)
        site = Site.model_validate(snapshot)
        thread = self.thread(site)
        adoption_id, execution_id, verification_id = (raw[key] for key in
            ("adoption_comment_id", "execution_comment_id", "verification_comment_id"))
        adoption, adoption_at = thread.receipt(adoption_id, "adoption", self.policy["lead_id"])
        execution, execution_at = thread.receipt(execution_id, "execution", prep["producer_id"])
        verification, verification_at = thread.receipt(verification_id, "verification", prep["reviewer_id"])
        execution_evidence = execution.get("evidence_refs")
        if (execution["adoption_comment_id"] != adoption_id or verification["execution_comment_id"] != execution_id
                or adoption["artifact_version"] != site.target_version or execution["artifact_version"] != site.target_version
                or not isinstance(execution_evidence, list) or not execution_evidence
                or any(not isinstance(ref, str) or not ref.strip() for ref in execution_evidence)
                or (site.scene == AUDIO_SCENE and adoption["candidate_id"] != "retake-segment")
                or instant(adoption_at) > instant(execution_at) or instant(execution_at) >= instant(verification_at)):
            raise ValueError("native action and independent verification do not form one ordered chain")
        self.rules.flush(self.client, retry_feedback=True)
        applied = self.confirmed_registration(identifier, raw["application_registration_revision"])
        verification_id_ref = uuid(verification["registration_id"])
        verified = self.confirmed_registration(verification_id_ref, verification["registration_revision"])
        if site.scene == AUDIO_SCENE:
            proof = prep.get("audio_authorization")
            if proof and proof["role"] == "speed_renewal":
                # A later stop prevents new tickets. Preserve feedback for an
                # already adopted and executed action under its frozen permit.
                if site.facts["action_authorization_ref"] != proof["poster"]["ref"]:
                    raise ValueError("the executed renewal differs from its frozen policy authorization")
            else:
                thread.check_audio_authorization(audio_scope(site.facts), adoption_at, valid_until=execution_at,
                                                 frozen=proof, legacy=proof is None)
            checked = self.rules.inspect(verification_id_ref)["frozen"]
            if checked["scene"] != site.scene:
                raise ValueError("the verification registration belongs to a different scene")
            executed, checked_verification = checked_audio_receipts(
                self, thread, prep, identifier, execution_id, execution, verification,
            )
            if (executed is not execution or verification.get("speed_measurement") is not None) and (
                    not verified["first_effective_action"]
                    or verified["first_effective_action"] != applied["first_effective_action"]):
                raise ValueError("the signed registration revision must contain the same actual execution")
            verify_audio(site.facts, checked["facts"], executed, checked_verification)
        application = applied["application"]
        action = applied["first_effective_action"]
        adoption_ref, execution_ref = thread.reference(adoption_id), thread.reference(execution_id)
        if (application is None or action is None or application["effective_candidate_id"] != adoption["candidate_id"]
                or instant(application["observed_at"]) != instant(adoption_at) or adoption_ref not in application["evidence_refs"]
                or instant(action["occurred_at"]) != instant(execution_at) or execution_ref not in action["evidence_refs"]
                or (verified["subject_ref"]["task_id"], verified["subject_ref"]["unit_id"], verified["goal"]["goal_id"],
                    verified["artifact_version"]) != (site.task_id, site.unit_id, applied["goal"]["goal_id"], verification["artifact_version"])):
            raise ValueError("the native receipts do not match the original application and verification registration")
        body = {"revision": raw["revision"], "application_registration_revision": applied["revision"],
                "application_event_id": application["event_id"], "application_revision": application["revision"],
                "execution": {"event_id": execution_id, "occurred_at": execution_at, "evidence_ref": execution_ref},
                "verification": {"event_id": verification_id, "occurred_at": verification_at,
                                 "evidence_ref": thread.reference(verification_id)},
                "verification_registration_id": verification_id_ref, "verification_registration_revision": verified["revision"],
                "outcome": verification["outcome"], "reason": verification["reason"],
                "evidence_refs": list(dict.fromkeys(verification["evidence_refs"]))}
        if "supersedes_revision" in verification:
            body["supersedes_revision"] = verification["supersedes_revision"]
        if verification_id_ref != identifier:
            link_id = verification["version_link_comment_id"]
            link, _ = thread.receipt(link_id, "version_link", self.policy["lead_id"])
            if (link["from_registration_id"], link["to_registration_id"], link["goal_scope"]) != (
                identifier, verification_id_ref, site.goal_scope
            ):
                raise ValueError("native version link does not match the adopted outcome scope")
            body["version_link_evidence_refs"] = [thread.reference(link_id)]
        # A staged body preserves the same native reporter and signed
        # evidence across resumed runs, including older unsigned sends.
        with self.rules.transaction() as conn:
            staged = conn.execute("""
                SELECT body FROM fanren_outcome_outbox WHERE id=? AND operation='observe' AND revision=?
            """, (identifier, raw["revision"])).fetchone()
        if staged:
            original = json.loads(staged["body"])
            if {key: value for key, value in original.items() if key != "report_attestation"} != body:
                raise ValueError("same pilot event has different frozen evidence")
            return {"delivery": self.flush(identifier)}
        from outcome_report_provenance import attested_report

        attestation = attested_report(thread, prep, body, identifier)
        if attestation is not None:
            body["report_attestation"] = attestation
        self.stage(identifier, "observe", raw["revision"], body)
        return {"delivery": self.flush(identifier)}

    def use(self, identifier, raw):
        with self.rules.transaction() as conn:
            _, source, snapshot = self.state(conn, identifier)
        if source is None:
            raise ValueError("the frozen decision did not carry an explicitly selected outcome")
        thread = NativeThread(self.policy, Site.model_validate(snapshot))
        effect, _ = thread.receipt(raw["effect_comment_id"], "use", self.policy["lead_id"])
        if effect["source_reference"] != source or not effect["applied_effect"].strip():
            raise ValueError("native effect does not confirm the actual use of the frozen source")
        body = {"registration_revision": raw["registration_revision"], "source_registration_id": source["registration_id"],
                "source_observation_revision": source["revision"],
                "applied_effect": f"{effect['applied_effect']} ({thread.reference(raw['effect_comment_id'])})"}
        self.stage(identifier, "use", 1, body)
        return {"delivery": self.flush(identifier)}
