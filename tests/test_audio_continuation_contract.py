import unittest
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from audio_continuation_contract import MARKER, compare, prepare


class ContinuationContract(unittest.TestCase):
    def setUp(self):
        self.scope = MARKER + "\n冻结 v2 单槽，原声线，代表轮一次"
        self.card = {"id": "issue", "workspace_id": "ws", "project_id": "project"}
        self.project = {
            "id": "project",
            "workspace_id": "ws",
            "lead_type": "agent",
            "lead_id": "lead",
        }
        self.workspace = {"id": "ws", "slug": "workspace"}
        native = dict(
            issue_id="issue",
            type="comment",
            revision=1,
            created_at="2026-01-01T08:00:00Z",
            updated_at="2026-01-01T08:00:00Z",
        )
        self.original = dict(native, id="request", author_type="member")
        self.proposal = dict(
            native,
            id="proposal",
            parent_id="request",
            author_type="agent",
            author_id="lead",
            source_task_id="run",
            content=self.scope,
        )
        self.run = dict(id="run", workspace_id="ws", issue_id="issue", agent_id="lead")

    def prepare(self, **options):
        return prepare(
            self.card,
            self.project,
            self.workspace,
            [self.original, self.proposal],
            [self.run],
            "request",
            "proposal",
            "http://multica.test:3000",
            **options
        )

    def test_prepare_requires_original_scope_and_owner(self):
        first = self.prepare()
        self.assertEqual(first, self.prepare())
        self.assertEqual(first["approval_input"]["scope"], self.scope)
        self.assertEqual(
            first["approval_input"]["issue_ref"],
            "http://multica.test:3000/workspace/issues/issue#comment-proposal",
        )
        for changed, value in [
            ("revision", 2),
            ("author_id", "other"),
            ("parent_id", "other"),
            ("source_task_id", "different-run"),
            ("issue_id", "other"),
        ]:
            old = self.proposal[changed]
            self.proposal[changed] = value
            with self.assertRaises(ValueError):
                self.prepare()
            self.proposal[changed] = old
        self.proposal["content"] = self.scope + "\nFANREN-ADR005\n{}"
        with self.assertRaisesRegex(ValueError, "retake"):
            self.prepare()

    def test_legacy_scope_preserves_real_times_and_exact_reply(self):
        self.proposal["content"] = "Existing reviewed continuation proposal"
        with self.assertRaisesRegex(ValueError, "scope digest"):
            self.prepare()
        prepared = self.prepare(
            prior_scope_sha=sha256(self.proposal["content"].encode()).hexdigest()
        )
        bound = prepared["approval_input"]
        reply = "original-reply"
        full = dict(
            bound,
            opened_at="2026-01-01T09:00:00Z",
            attested_at="2026-01-01T09:15:00Z",
            status="approved",
            decision="approved",
            approver_id="owner",
            attested_by="witness",
            reply_ref=reply,
        )
        identities = dict(approver="owner", attestor="witness")
        for invalid in (
            {"reply_ref": "other"},
            {"attested_by": "other"},
            {"scope": "changed"},
            {"issue_ref": "http://another.test"},
            {"project_id": "other"},
            {"opened_at": "2026-01-01T07:59:00Z"},
            {"attested_at": "2026-01-01T08:00:00Z"},
        ):
            with self.assertRaises(ValueError):
                compare(prepared, dict(full, **invalid), reply_ref=reply, **identities)
        with self.assertRaisesRegex(ValueError, "historical"):
            compare(prepared, full, **identities)
        readback = compare(prepared, full, reply_ref=reply, **identities)
        self.assertEqual(readback["stage"], "receipt_readable")
        self.assertEqual(readback["original_proposal_at"], "2026-01-01T08:00:00Z")
        self.assertEqual(readback["opened_at"], full["opened_at"])

    def test_missing_pending_and_declined_do_not_claim_or_bind(self):
        prepared = self.prepare()
        args = dict(approver="owner", attestor="witness")
        base = prepared["approval_input"]
        self.assertEqual(
            compare(prepared, {"error": {"code": "not_found"}}, **args),
            {"stage": "approval_record_missing", "request_id": "request"},
        )
        for status in ("pending", "declined", "revoked"):
            receipt = dict(base, status=status, opened_at="2026-01-01T09:00:00Z")
            self.assertEqual(
                compare(prepared, receipt, **args)["stage"], "approval_" + status
            )
        with self.assertRaises(ValueError):
            compare(prepared, {"error": {"code": "unavailable"}}, **args)
