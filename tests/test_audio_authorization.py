import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audio_authorization import approval_packet, decode_stored, digest
from audio_rework import scope
from cover_outcome import AUDIO_SCENE, NativeThread, Pilot
from decision_service.project_rules import RuleSet, Site
from decision_service.storage import canonical


def uid(n):
    return str(UUID(int=n))


W, P, I, ROOT_ID, OWNER, G8, LEAD, MIKA, REVIEW, ORIGINAL, COPY, PREP, OTHER = map(uid, range(1, 14))
AT = "2026-12-02T12:00:00Z"
LATER = "2026-12-02T12:00:01Z"
AFTER = "2026-12-02T12:00:02Z"


def ref(identifier):
    return f"multica:test:{I}:comment:{identifier}"


GRANT = dict(kind="authorization", state="approved", candidate_id="retake-segment", unit_id="11-06:P023",
             episode_id="11-06", segment_id="P023", artifact_version="v2", transcript_revision="v1",
             line_text="第一句。第二句。", voice_reference="C053/Ryan/96001", defect_ref=ref(ROOT_ID),
             transcript_sha256="a" * 64, segments=["第一句。", "第二句。"], max_generation_per_segment=1)


def snapshot(**kwargs):
    facts = {key: GRANT[key] for key in ("episode_id", "segment_id", "transcript_revision", "line_text",
              "voice_reference", "defect_ref", "transcript_sha256", "segments", "max_generation_per_segment")}
    facts.update(action_authorization_ref=ref(COPY), defect_confirmed=True, scope_verified=True, action_authorized=True,
                 required_checks=["target_defect"], preservation_checks=["seams", "technical", "transcript", "voice"])
    return dict(workspace_id=W, project_id=P, task_id=I, scene=AUDIO_SCENE, unit_id="11-06:P023",
                unit_id_source="adapter", question_key="q2", question="Which repair?", target_version="v2",
                goal_scope="P023", success_criteria="90 percent and preserved voice", acceptance_node="independent check",
                owner_ref=f"agent:{LEAD}", native_ref=ref(ROOT_ID), observed_at=AFTER, evidence_ready_at=LATER,
                facts=facts, evidence_refs=[ref(ORIGINAL)],
                choices=[dict(candidate_id="retake-segment", description="retake only this item", parameters={})],
                origin=dict(instance_id="test", workspace_id=W, project_id=P, issue_id=I, parent_comment_id=ROOT_ID), **kwargs)


def row(i, actor, fields, *, kind="agent", when=AT, parent=ROOT_ID):
    return dict(id=i, issue_id=I, parent_id=parent, author_id=actor, author_type=kind, created_at=when, updated_at=when,
                revision=1, content="FANREN-ADR005\n" + json.dumps(fields, ensure_ascii=False, indent=2))


class AudioAuthorizationTest(unittest.TestCase):
    def setUp(self):
        self.members = [dict(user_id=G8, workspace_id=W), dict(user_id=OWNER, workspace_id=W)]
        self.project = dict(id=P, workspace_id=W, lead_id=LEAD, lead_type="agent")
        self.agent = dict(id=MIKA, workspace_id=W, system_key="mika", archived_at=None)
        self.policy = dict(workspace_id=W, project_id=P, instance_id="test", lead_id=LEAD, audio_authorizers=[OWNER],
                           audio_g8_member_id=G8, audio_coordinator_agent_id=MIKA, scene_enabled_at={AUDIO_SCENE: AT})
        self.rows = {ROOT_ID: row(ROOT_ID, LEAD, {}, parent=None), ORIGINAL: row(ORIGINAL, OWNER, GRANT, kind="member")}
        self.snap = snapshot()
        self.requests = []
        self.addCleanup(patch.stopall)
        patch.dict("os.environ", {"MULTICA_CLI_PATH": str(ROOT / "fixture-cli"), "MULTICA_TOKEN": "isolated"}).start()
        patch.object(NativeThread, "query", side_effect=self.native_read).start()
        path = ROOT / "decisions" / (AUDIO_SCENE + ".json")
        rules = RuleSet.model_validate_json(path.read_bytes())
        patch("decision_service.project_rules.load_rules", return_value=("a" * 40, [str(path.name)], rules.required,
              rules.exclude, rules.preferences, rules.retests)).start()
        client = httpx.Client(base_url="https://fixture.invalid", transport=httpx.MockTransport(self.service))
        self.addCleanup(client.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = dict(bindings=[dict(workspace_id=W, project_id=P, scene=AUDIO_SCENE, repository=str(ROOT),
                                      multica_instance_id="test", ref="refs/heads/published", directory="decisions", enabled_at=AT,
                                      route_version="test")])
        self.pilot = Pilot(config, Path(tmp.name) / "checkpoint.sqlite", self.policy, client)

    def native_read(self, argv):
        op = argv[3:5]
        if op == ["issue", "get"]:
            return dict(id=I, project_id=P, workspace_id=W)
        if op == ["issue", "comment"]:
            return list(self.rows.values())
        if op == ["workspace", "member"]:
            return self.members
        if op == ["project", "get"]:
            return self.project
        if op == ["agent", "get"]:
            return self.agent
        self.fail(f"unexpected native read {op}")

    def service(self, request):
        if request.method == "GET" and request.url.path.endswith("/decision-outcomes"):
            return httpx.Response(200, json=dict(items=[], next_cursor=None))
        body = json.loads(request.content)
        self.requests.append((request.url.path, body))
        if request.url.path.endswith("/outcome/target"):
            identifier = request.url.path.split("/")[-3]
            extra = body.get("target", {})
            if extra:
                prior_request = next(item for _, item in reversed(self.requests[:-1]) if item.get("registration_id") == identifier)
                extra = dict(extra, artifact_version=prior_request["artifact_version"],
                             scene_id=prior_request["scene_id"], sample_kind=prior_request["sample_kind"],
                             node_id=prior_request["node"]["node_id"])
            return httpx.Response(200, json=dict(target=dict(registration_id=identifier, project_id=P,
                registration_revision=body["registration_revision"], frozen_at=AFTER, **extra)))
        if request.url.path.endswith("/outcome/observations"):
            return httpx.Response(200, json=dict(observation=dict(registration_id=request.url.path.split("/")[-3],
                                                                 project_id=P, **body)))
        if "/registrations" in request.url.path and "registration_id" in body and "revision" in body:
            return httpx.Response(200, json={"registration": {**body, "project_id": P}})
        self.fail(f"unexpected service write {request.url.path}")

    def relay(self, actor=G8, kind="member", **fields):
        self.rows[COPY] = row(COPY, actor, {**GRANT, "approval_ref": ref(ORIGINAL), **fields}, kind=kind, when=LATER)

    def prepare(self):
        s = self.snap
        self.rows[PREP] = row(PREP, LEAD, dict(kind="prepare", unit_id=s["unit_id"], artifact_version=s["target_version"],
                              audio_scope=scope(s["facts"]), goal_scope=s["goal_scope"], criterion=s["success_criteria"],
                              acceptance_node=s["acceptance_node"], producer_id=LEAD, reviewer_id=REVIEW,
                              execution_started=False), when=AFTER)
        return dict(snapshot=s, prepare_comment_id=PREP)

    def test_four_native_paths_record_actual_poster_and_same_origin(self):
        for poster, kind, role in [(OWNER, "member", "direct"), (G8,"member","g8"), (LEAD,"agent","project_lead"),
                                   (MIKA,"agent","workspace_coordinator")]:
            with self.subTest(role=role):
                if role == "direct":
                    self.snap["facts"]["action_authorization_ref"] = ref(ORIGINAL)
                else:
                    self.snap["facts"]["action_authorization_ref"] = ref(COPY)
                    self.relay(poster, kind)
                pilot = Pilot(self.pilot.rules.config.model_dump(),
                              self.pilot.rules.checkpoint.with_name(f"{role}.sqlite"), self.policy, self.pilot.client)
                registered = pilot.register(self.prepare())
                proof = registered["audio_authorization"]
                self.assertEqual((proof["role"], proof["origin"]["actor_id"], proof["poster"]["actor_id"]), (role, OWNER, poster))
                self.assertEqual(proof["origin"]["ref"], ref(ORIGINAL))
                self.assertEqual(proof["scope"]["max_generation_per_segment"], 1)
                self.assertEqual(proof["origin"]["sha256"], digest(self.rows[ORIGINAL]["content"]))
                self.assertNotIn("raw_text", proof["origin"])
                self.assertEqual(pilot.register(self.prepare()), registered)

    def test_missing_role_source_or_exact_budget_fails_before_registration(self):
        for label, alter in [("wrong account", lambda: self.relay(OTHER)),
                             ("missing source", lambda: self.relay(approval_ref="")),
                             ("different card", lambda: self.relay(approval_ref=ref(ORIGINAL).replace(I, OTHER))),
                             ("different version", lambda: self.relay(artifact_version="v3")),
                             ("different split", lambda: self.relay(segments=["第一句。第二句。"])),
                             ("bool budget", lambda: self.relay(max_generation_per_segment=True)),
                             ("malformed", lambda: self.rows[COPY].update(content='FANREN-ADR005\n{"state": "approved"'))]:
            with self.subTest(label=label):
                self.relay()
                alter()
                with self.assertRaises(ValueError):
                    self.pilot.register(self.prepare())
        self.relay(LEAD, "agent")
        self.project["lead_id"] = OTHER
        with self.assertRaisesRegex(ValueError, "not currently bound"):
            self.pilot.register(self.prepare())
        self.relay(MIKA, "agent")
        self.agent["system_key"] = "another-role"
        with self.assertRaisesRegex(ValueError, "not currently bound"):
            self.pilot.register(self.prepare())
        self.assertEqual(self.requests, [])

    def test_private_source_requires_pinned_bytes_and_member_attestation(self):
        sentinel = "Sentinel_" + "b" * 32
        self.rows[ORIGINAL]["content"] = f"原批准：{sentinel}"
        text = f"G8 原消息 {sentinel}；原卡转达。"
        self.rows[COPY] = row(COPY, G8, dict(GRANT, authorization_source=text, instructions=["只录两片"]), kind="member", when=LATER)
        body = self.rows[COPY]["content"]
        for key in GRANT.keys() | {"authorization_source"}:
            body = body.replace(f'"{key}":', '"' + key.replace('_', r'\_') + '":')
        body = body.replace(": [\n", ": \\[\n").replace("  ]", "  \\]").replace("Sentinel_", r"Sentinel\_")
        self.rows[COPY]["content"] = body
        self.policy["audio_imported_relays"] = {ref(COPY): dict(approval_ref=sentinel, poster_sha256=digest(body), authorization_source=text)}
        with self.assertRaisesRegex(ValueError, "not independently verified"):
            self.pilot.prepare(self.prepare())
        self.policy["audio_external_approvals"] = {sentinel: dict(
            original=dict(ref=sentinel, actor_id=OWNER, actor_type="member", session_ref="fixture-session", created_at=AT,
                          raw_text="仅两片各一次"), grant=GRANT,
            attestation=dict(comment_id=ORIGINAL, sha256=digest(self.rows[ORIGINAL]["content"])))}
        _, prep = self.pilot.prepare(self.prepare())
        self.assertEqual(prep["audio_authorization"]["origin"]["session_ref"], "fixture-session")
        self.assertEqual(prep["audio_authorization"]["poster"]["raw_text"], body)
        self.rows[COPY]["content"] += " "
        with self.assertRaisesRegex(ValueError, "host pin"):
            self.pilot.prepare(self.prepare())

    def test_native_and_private_aliases_share_the_same_budget_in_either_order(self):
        sentinel = "Sentinel_" + "b" * 32
        self.rows[ORIGINAL] = row(ORIGINAL, OWNER, dict(GRANT, instructions=[sentinel]), kind="member")
        self.relay(approval_ref=sentinel)
        self.policy["audio_external_approvals"] = {sentinel: dict(
            original=dict(ref=sentinel, actor_id=OWNER, actor_type="member", session_ref="fixture-session",
                          created_at=AT, raw_text="仅两片各一次"), grant=GRANT,
            attestation=dict(comment_id=ORIGINAL, sha256=digest(self.rows[ORIGINAL]["content"])))}
        for first, second in ((ORIGINAL, COPY), (COPY, ORIGINAL)):
            with self.subTest(first=first):
                pilot = Pilot(self.pilot.rules.config.model_dump(),
                              self.pilot.rules.checkpoint.with_name(f"{first}.sqlite"), self.policy, self.pilot.client)
                previous = snapshot()
                previous.update(question_key="closed previous round", target_version="v1")
                self.snap["prior_registration_id"] = pilot.rules.register(previous)["registration_id"]
                self.snap["question_key"] = "first via " + first
                self.snap["facts"]["action_authorization_ref"] = ref(first)
                receipt = pilot.register(self.prepare())
                self.assertEqual(pilot.register(self.prepare()), receipt)
                before = len(self.requests)
                self.snap["question_key"] = "retry under a different origin"
                self.snap["facts"]["action_authorization_ref"] = ref(second)
                with self.assertRaisesRegex(ValueError, "already belongs"):
                    pilot.register(self.prepare())
                self.assertEqual(len(self.requests), before)
                with pilot.rules.transaction() as conn:
                    self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)

    def test_second_direct_source_cannot_reserve_the_same_version(self):
        previous = snapshot()
        previous.update(question_key="closed previous round", target_version="v1")
        self.snap["prior_registration_id"] = self.pilot.rules.register(previous)["registration_id"]
        self.snap["facts"]["action_authorization_ref"] = ref(ORIGINAL)
        first = self.pilot.register(self.prepare())
        self.assertEqual(self.pilot.register(self.prepare()), first)
        before = len(self.requests)
        self.rows[COPY] = row(COPY, OWNER, GRANT, kind="member", when=LATER)
        self.snap["facts"]["action_authorization_ref"] = ref(COPY)
        self.snap["question_key"] = "same version, different confirmation"
        prepared = self.prepare()
        self.assertEqual(self.pilot.audio_approval_check(prepared),
                         {"status": "recover_existing", "registration_id": first["target_receipt"]["target"]["registration_id"]})
        with self.assertRaisesRegex(ValueError, "already belongs"):
            self.pilot.register(prepared)
        self.assertEqual(len(self.requests), before)

    def prepare_plain_confirmation(self):
        packet = approval_packet(Site.model_validate(self.snap))
        self.rows[COPY] = row(COPY, LEAD, {}, when=AT)
        self.rows[COPY]["content"] = packet["native_proposal"]
        self.rows[ORIGINAL] = row(ORIGINAL, OWNER, {}, kind="member", when=LATER, parent=COPY)
        self.rows[ORIGINAL]["content"] = "同意"
        self.snap["facts"]["action_authorization_ref"] = ref(ORIGINAL)
        return packet, self.prepare()

    def test_plain_confirmation_binds_only_the_direct_proposal_and_replays(self):
        packet, prepared = self.prepare_plain_confirmation()
        preview = self.pilot.audio_approval_check(prepared)
        self.assertEqual(preview["status"], "verified")
        self.assertEqual(preview["scope_sha256"], packet["scope_sha256"])
        first = self.pilot.register(prepared)
        self.assertEqual(first["audio_authorization"]["origin"]["proposal"]["ref"], ref(COPY))
        self.assertEqual(first, self.pilot.register(prepared))
        self.assertEqual(self.pilot.audio_approval_check(prepared)["status"], "recover_existing")
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)

    def test_plain_confirmation_rejects_unrelated_values_and_changes(self):
        from copy import deepcopy
        for which, changed in [
            ("reply", {"content": "还有第二项的话我也同意"}),
            ("reply", {"content": "不同意"}),
            ("reply", {"author_id": OTHER}),
            ("reply", {"revision": 2}),
            ("reply", {"parent_id": ROOT_ID}),
            ("reply", {"created_at": "2026-12-02T13:00:00Z", "updated_at": "2026-12-02T13:00:00Z"}),
            ("proposal", {"author_id": OTHER}),
            ("proposal", {"revision": 2}),
            ("proposal", {"parent_id": OTHER}),
        ]:
            with self.subTest(which=which, changed=changed):
                _, prepared = self.prepare_plain_confirmation()
                self.rows[ORIGINAL if which == "reply" else COPY].update(changed)
                with self.assertRaises(ValueError):
                    self.pilot.register(prepared)
        packet, prepared = self.prepare_plain_confirmation()
        for substituted in [
            packet["native_proposal"].replace("每片最多生成 1 次", "每片最多生成 2 次"),
            packet["native_proposal"].replace('"segment_id": "P023"', '"segment_id": "P024"'),
            packet["native_proposal"].replace('"artifact_version": "v2"', '"artifact_version": "v3"'),
            packet["native_proposal"][:-1] + ',"second": {"segment_id":"P024"}}',
        ]:
            self.rows[COPY]["content"] = substituted
            with self.assertRaises(ValueError):
                self.pilot.register(deepcopy(prepared))
        self.assertEqual(self.requests, [])

    def test_plain_confirmation_rejects_different_physical_slot(self):
        self.snap["facts"]["speed_standard"] = {"slots": [{"slot_id": "a"}, {"slot_id": "b"}]}
        _, prepared = self.prepare_plain_confirmation()
        self.assertEqual(self.pilot.audio_approval_check(prepared)["status"], "verified")
        self.snap["facts"]["speed_standard"]["slots"][0]["slot_id"] = "another"
        self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "scope_mismatch")
        self.assertEqual(self.requests, [])

    def test_plain_confirmation_can_use_one_pinned_attached_draft(self):
        packet, prepared = self.prepare_plain_confirmation()
        self.rows[COPY]["content"] = "经宿主校验的既有冻结提案"
        body = packet["native_approval_draft"]
        self.policy["audio_native_proposals"] = {COPY: dict(
            sha256=digest(self.rows[COPY]["content"]), attachment_id=OTHER, attachment_sha256=digest(body),
            scope_sha256=packet["scope_sha256"], slot_ids=[])}
        with patch.object(NativeThread, "approval_attachment", return_value=body) as download:
            _, proof = self.pilot.prepare(prepared)
            self.assertEqual(proof["audio_authorization"]["origin"]["proposal"]["attachment_sha256"], digest(body))
            download.assert_called_once_with(self.rows[COPY], OTHER)
        with patch.object(NativeThread, "approval_attachment", return_value=body + "\n"):
            self.assertEqual(self.pilot.audio_approval_check(prepared)["reason_code"], "source_changed")
        self.assertEqual(self.requests, [])

    def linked_confirmation(self, slot="whole"):
        self.snap["facts"].update(segments=[GRANT["line_text"]], speed_standard={"slots": [{"slot_id": slot}]},
                                  action_authorization_ref=ref(ORIGINAL))
        packet = approval_packet(Site.model_validate(self.snap))
        self.rows[COPY] = row(COPY, LEAD, {}, when=AT)
        self.rows[COPY].update(content="固定正文及原附件", revision=4,
                               updated_at="2026-12-02T12:00:00.5Z")
        confirmation = row(ORIGINAL, OWNER, {}, kind="member", when=LATER, parent=None)
        confirmation["content"] = "确认：**11-06 P023**"
        self.snap["evidence_refs"] = [ref(ORIGINAL), ref(OTHER)]
        self.rows.pop(ORIGINAL)
        linked = {ORIGINAL: confirmation}
        original_native_read = self.native_read

        def native_read(argv):
            if argv[3:5] == ["issue", "comment"] and argv[7:9] == ["--thread", ORIGINAL]:
                return list(linked.values())
            return original_native_read(argv)

        patch.object(NativeThread, "query", side_effect=native_read).start()
        body = packet["native_approval_draft"]
        download = patch.object(NativeThread, "approval_attachment", return_value=body).start()
        self.policy["audio_native_proposals"] = {COPY: dict(
            sha256=digest(self.rows[COPY]["content"]), attachment_id=uid(110), attachment_sha256=digest(body),
            scope_sha256=packet["scope_sha256"], slot_ids=[slot])}
        self.policy["audio_native_confirmation_links"] = {ref(ORIGINAL): dict(
            binding_method="host_verified_native_confirmation", proposal_id=COPY, proposal_revision=4,
            proposal_created_at=AT, proposal_updated_at=self.rows[COPY]["updated_at"], actor_id=OWNER,
            confirmation_sha256=digest(confirmation["content"]), confirmation_created_at=LATER,
            excluded_delegation_comment_id=OTHER, question_key=self.snap["question_key"], origin_parent_comment_id=ROOT_ID)}
        return linked, download

    def test_linked_native_confirmation_keeps_the_original_and_reserves_at_most_once(self):
        linked, _ = self.linked_confirmation()
        prepared = self.prepare()
        preview = self.pilot.audio_approval_check(prepared)
        self.assertEqual((preview["status"], preview["origin_ref"]), ("verified", ref(ORIGINAL)))
        self.assertEqual(self.requests, [])
        with patch.dict(self.snap, {"native_ref": ref(OTHER)}):
            with self.assertRaisesRegex(ValueError, "audit-only delegation"):
                self.pilot.register(self.prepare())
        receipt = self.pilot.register(prepared)
        origin = receipt["audio_authorization"]["origin"]
        self.assertEqual((receipt["audio_authorization"]["role"],
                          origin["ref"], origin["actor_id"], origin["created_at"]),
                         ("direct", ref(ORIGINAL), OWNER, LATER))
        self.assertEqual(origin["proposal"]["revision"], 4)
        self.assertNotIn("raw_text", origin["proposal"])
        self.assertNotIn("attestation_ref", receipt["audio_authorization"])
        core = self.pilot.confirmed_registration(receipt["target_receipt"]["target"]["registration_id"])
        self.assertIn(ref(COPY), core["evidence_refs"])
        self.assertNotIn(ref(OTHER), core["evidence_refs"])
        self.assertEqual(self.pilot.register(prepared), receipt)
        self.assertEqual(self.pilot.audio_approval_check(prepared)["status"], "recover_existing")
        with patch.dict(self.snap, {"question_key": "different preparation key"}):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "scope_mismatch")
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT origin_ref FROM fanren_audio_authorization_uses").fetchone()[0], ref(ORIGINAL))
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)
        linked[ORIGINAL]["content"] += " edited"
        self.assertEqual(self.pilot.audio_approval_check(prepared)["reason_code"], "source_changed")

    def test_linked_native_confirmation_rejects_changed_or_unbound_sources(self):
        linked, download = self.linked_confirmation()
        binding = self.policy["audio_native_confirmation_links"]
        for rows, identifier, field, value, reason in (
            (linked, ORIGINAL, "parent_id", ROOT_ID, "source_changed"),
            (linked, ORIGINAL, "author_id", G8, "source_unverified"),
            (linked, ORIGINAL, "revision", 2, "source_changed"),
            (self.rows, COPY, "issue_id", uid(120), "source_not_found"),
            (self.rows, COPY, "author_id", OTHER, "source_unverified"),
            (self.rows, COPY, "revision", 5, "source_changed"),
            (self.rows, COPY, "updated_at", "2026-12-02T12:00:08Z", "source_changed"),
            (self.rows, COPY, "content", "另一份提案", "source_changed"),
        ):
            with self.subTest(identifier=identifier, field=field):
                with patch.dict(rows[identifier], {field: value}):
                    self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], reason)
        with patch.dict(binding, clear=True):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_not_found")
        with patch.dict(self.policy["audio_native_proposals"], clear=True):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_incomplete")
        with patch.object(download, "return_value", download.return_value + "\n"):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_changed")
        with patch.dict(linked[ORIGINAL], {"created_at": AFTER, "updated_at": AFTER}), patch.dict(
            binding[ref(ORIGINAL)], {"confirmation_created_at": AFTER},
        ):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_time_mismatch")
        with patch.dict(binding[ref(ORIGINAL)], {"proposal_id": OTHER}):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_not_found")
        with patch.dict(binding[ref(ORIGINAL)], {"binding_method": "same_displayed_author", "pointer_id": OTHER}):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "source_unverified")
        with patch.dict(self.snap, {"target_version": "other-version"}):
            self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "scope_mismatch")
        for field, value in (("voice_reference", "other"), ("transcript_sha256", "b" * 64),
                             ("max_generation_per_segment", 2), ("speed_standard", {"slots": [{"slot_id": "other"}]})):
            with self.subTest(field=field), patch.dict(self.snap["facts"], {field: value}):
                self.assertEqual(self.pilot.audio_approval_check(self.prepare())["reason_code"], "scope_mismatch")
        self.assertEqual(self.requests, [])

    def test_linked_native_confirmation_honors_revocation_in_both_threads(self):
        linked, _ = self.linked_confirmation()
        prepared = self.prepare()
        revoke = uid(111)
        for rows, parent, ref_id in ((self.rows, ROOT_ID, COPY), (linked, ORIGINAL, ORIGINAL)):
            with self.subTest(parent=parent), patch.dict(rows, {revoke: row(
                revoke, OWNER, {"kind": "authorization", "state": "revoked", "approval_ref": ref(ref_id)},
                kind="member", parent=parent, when=AFTER,
            )}):
                self.assertEqual(self.pilot.audio_approval_check(prepared)["reason_code"], "revoked")
                with self.pilot.rules.transaction() as conn:
                    self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 0)
        self.assertEqual(self.requests, [])

    def whole_successor(self):
        original = uid(117)
        self.rows[original] = row(original, OWNER, {**GRANT, "artifact_version": "split"}, kind="member")
        self.snap.update(target_version="split", question_key="previous split", goal_scope="Reassemble two parts")
        self.snap["facts"]["action_authorization_ref"] = ref(original)
        prior = self.pilot.register(self.prepare())["target_receipt"]["target"]
        prior_id = prior["registration_id"]
        self.snap.update(target_version="v2", question_key="whole successor", prior_registration_id=prior_id,
                         goal_scope="New whole turn once", success_criteria="整轮字速至少参考值90%，核原词及接缝",
                         observed_at="2026-12-02T12:00:06Z")
        slot = f"T023_000_{len(GRANT['line_text']):03d}"
        linked, _ = self.linked_confirmation(slot)
        self.snap["facts"]["speed_standard"].update(
            reference_id="frozen-reference", reference_characters=6, reference_effective_frames=24000,
            reference_sample_rate_hz=24000, measurement_unit="pronounced_han_characters/second", minimum_ratio_bps=9000)
        self.snap["facts"]["speed_standard"]["slots"][0]["pronounced_han_characters"] = 6
        self.policy["audio_native_whole_retake"] = dict(workspace_id=W, project_id=P, issue_id=I,
            approval_ref=ref(ORIGINAL), prior_registration_id=prior_id, artifact_version="v2", slot_id=slot, limit=1)
        previous = dict(target={**prior, "artifact_version": "split"}, status="not_met", decisive={
            "verification": {"evidence_ref": self.snap["facts"]["defect_ref"]},
            "recorded_at": "2026-12-02T12:00:03Z"})
        return prior_id, previous, linked

    def test_whole_successor_retains_lineage_but_freezes_a_new_explicit_target_and_one_ticket(self):
        prior_id, prior_outcome, linked = self.whole_successor()
        live = {}

        def outcome(identifier, suffix):
            self.assertEqual(suffix, "/outcome")
            return prior_outcome if identifier == prior_id else {"status": "pending", "target": live}

        with self.pilot.rules.transaction() as conn:
            before = self.pilot.state(conn, prior_id)
        with patch.object(self.pilot, "current", side_effect=outcome):
            receipt = self.pilot.register(self.prepare())
            live.update(receipt["target_receipt"]["target"])
            identifier = live["registration_id"]
            self.assertEqual(live["goal_id"], "Reassemble two parts")
            self.assertEqual(live["criterion"], self.snap["success_criteria"])
            self.assertIn(self.snap["goal_scope"], live["recheck_condition"])
            self.assertIn(ref(PREP), live["evidence_refs"])
            self.assertIn(ref(COPY), live["evidence_refs"])
            self.assertNotIn(ref(OTHER), live["evidence_refs"])
            core = self.pilot.confirmed_registration(identifier)
            self.assertEqual(core["previous_registration_id"], prior_id)
            self.assertEqual(core["goal"], self.pilot.confirmed_registration(prior_id)["goal"])
            self.assertNotIn(ref(OTHER), core["evidence_refs"])
            self.assertEqual(self.pilot.register(self.prepare()), receipt)
            adoption_at = "2026-12-02T12:00:07Z"
            self.assertIsNone(self.pilot.speed_ticket(identifier))
            adopt = uid(118)
            self.rows[adopt] = row(adopt, LEAD, dict(kind="adoption", unit_id=self.snap["unit_id"], artifact_version="v2",
                candidate_id="retake-segment", registration_id=identifier, registration_revision=live["registration_revision"]),
                when=adoption_at)
            application = dict(kind="application", effective_candidate_id="retake-segment", selection="recommended",
                reason="whole original turn", revision=1, artifact_version="v2", task_id=I, unit_id=self.snap["unit_id"],
                observed_at=adoption_at, evidence_refs=[ref(adopt)])
            self.pilot.check_audio_application(identifier, application)
            self.pilot.rules.record(identifier, application)
            self.pilot.rules.flush(self.pilot.client)
            ticket = self.pilot.speed_ticket(identifier)
            delegate = row(OTHER, OWNER, {}, kind="member", when=LATER, parent=ORIGINAL)
            delegate["content"] = f"经办核查委托，参考提案 {COPY}"
            with patch.dict(linked, {OTHER: delegate}):
                self.assertEqual(self.pilot.speed_ticket(identifier), ticket)
            self.assertEqual(ticket["approval_ref"], ref(ORIGINAL))
            self.assertEqual((ticket["ticket_kind"], ticket["approval_ref"], ticket["prior_registration_id"],
                              ticket["slot_ids"], ticket["adjustments"]),
                             ("native_whole_retake", ref(ORIGINAL), prior_id,
                              [self.policy["audio_native_whole_retake"]["slot_id"]], {"0": None}))
            self.assertEqual(self.pilot.speed_ticket(identifier), ticket)
            for field, value in (("slot_id", "another"), ("approval_ref", ref(OTHER)), ("prior_registration_id", uid(119))):
                with self.subTest(field=field), patch.dict(self.policy["audio_native_whole_retake"], {field: value}):
                    self.assertIsNone(self.pilot.speed_ticket(identifier))
            revoke = uid(120)
            linked[revoke] = row(revoke, OWNER, dict(kind="authorization", state="revoked", approval_ref=ref(ORIGINAL)),
                                 kind="member", parent=ORIGINAL, when="2026-12-02T12:00:08Z")
            with self.assertRaisesRegex(ValueError, "revoked"):
                self.pilot.speed_ticket(identifier)
            execution, verification = uid(121), uid(122)
            executed = "2026-12-02T12:00:07.5Z"
            reviewed = "2026-12-02T12:00:09Z"
            frozen_scope = scope(self.snap["facts"])
            self.rows[execution] = row(execution, LEAD, dict(kind="execution", unit_id=self.snap["unit_id"],
                adoption_comment_id=adopt, artifact_version="v2", audio_scope=frozen_scope, evidence_refs=["fixture-wav"]),
                when=executed)
            self.pilot.rules.record(identifier, dict(kind="result", revision=1, observed_at=reviewed, task_id=I,
                unit_id=self.snap["unit_id"], artifact_version="v2", goal_id=live["goal_id"], action_ref=ref(execution),
                outcome="pending", execution_status="completed", quality_status="pending", result_refs=["fixture-wav"],
                evidence_refs=[ref(execution)], first_effective_action=dict(occurred_at=executed, evidence_refs=[ref(execution)])))
            self.pilot.rules.flush(self.pilot.client)
            latest = self.pilot.confirmed_registration(identifier)["revision"]
            self.rows[verification] = row(verification, REVIEW, dict(kind="verification", unit_id=self.snap["unit_id"],
                execution_comment_id=execution, artifact_version="v2", audio_scope=frozen_scope, registration_id=identifier,
                registration_revision=latest, outcome="pending", reason="awaiting complete independent measurement",
                checks={key: "pending" for key in ("target_defect", "transcript", "voice", "technical", "seams")},
                evidence_refs=["fixture-review"]), when=reviewed)
            observed = self.pilot.observe(identifier, dict(adoption_comment_id=adopt, execution_comment_id=execution,
                verification_comment_id=verification, application_registration_revision=latest, revision=1))
            self.assertEqual(observed["delivery"][0]["observation"]["verification"]["evidence_ref"], ref(verification))
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(self.pilot.state(conn, prior_id), before)
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 2)

    def test_whole_successor_rejects_wrong_predecessor_observation_before_any_new_reservation(self):
        prior_id, prior_outcome, _ = self.whole_successor()
        writes = len(self.requests)
        prepared = self.prepare()
        with patch.object(self.pilot, "current", return_value={**prior_outcome, "status": "met"}):
            with self.assertRaisesRegex(ValueError, "current verified predecessor failure"):
                self.pilot.register(prepared)
        for field, value in (("prior_registration_id", uid(119)), ("approval_ref", ref(COPY)), ("slot_id", "wrong")):
            with self.subTest(field=field), patch.dict(self.policy["audio_native_whole_retake"], {field: value}):
                with self.assertRaisesRegex(ValueError, "same source unit|existing source unit"):
                    self.pilot.register(prepared)
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT registration_id FROM fanren_audio_authorization_uses").fetchone()[0], prior_id)
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)
        self.assertEqual(len(self.requests), writes)

    def test_speed_renewal_preserves_verified_whole_target_in_split_ledger_lineage(self):
        prior_id, prior_outcome, _ = self.whole_successor()
        with patch.object(self.pilot, "current", return_value=prior_outcome):
            prior = self.pilot.register(self.prepare())["target_receipt"]["target"]
        source = prior["registration_id"]
        execution_id, review_id, permit = uid(151), uid(152), uid(153)
        old_scope = scope(self.snap["facts"])
        standard = old_scope["speed_standard"]
        artifact = "b" * 64
        slot = standard["slots"][0]
        timing = dict(sha256=artifact, effective_frames=48000, sample_rate_hz=24000)
        refs = [f"sha256:{artifact}"]
        version = self.snap["target_version"]
        self.rows[execution_id] = row(execution_id, LEAD, dict(kind="execution", unit_id=self.snap["unit_id"],
            artifact_version=version, audio_scope=old_scope, evidence_refs=refs, speed_artifact_sha256=artifact,
            speed_slots=[dict(slot_id=slot["slot_id"], sha256=artifact, job_id="original-supervised-job")]))
        self.rows[review_id] = row(review_id, REVIEW, dict(kind="verification", unit_id=self.snap["unit_id"],
            artifact_version=version, registration_id=source, execution_comment_id=execution_id, audio_scope=old_scope,
            outcome="not_met", checks={"target_defect": "fail"}, evidence_refs=refs,
            speed_measurement=dict({k: value for k, value in standard.items() if k != "slots"},
                method="rms-184-10ms-trim-outer-silence", artifact_sha256=artifact, effective_frames=48000,
                sample_rate_hz=24000, pronounced_han_characters=6, segments=[{**slot, **timing}])))
        self.rows[permit] = row(permit, OWNER, {}, kind="member")
        self.rows[permit]["content"] = "只续经核低于冻结目标的原槽一次。"
        self.policy["audio_speed_renewal"] = dict(issue_id=I, comment_id=permit, actor_id=OWNER,
                                                   sha256=digest(self.rows[permit]["content"]))
        self.snap.update(prior_registration_id=source, question_key="speed-" + source, target_version="whole-renewal",
                         observed_at="2026-12-02T12:00:09Z")
        self.snap["facts"].update(action_authorization_ref=ref(permit), defect_ref=ref(review_id),
                                    speed_adjustments={"0": "自然连贯"}, retake_instruction="自然连贯")
        reference = dict(registration_id=source, project_id=P, revision=1)
        observation = dict(outcome="not_met", application={"effective_candidate_id": "retake-segment"},
            application_artifact_version=version, verification_artifact_version=version, recorded_at=LATER,
            execution=dict(event_id=execution_id, evidence_ref=ref(execution_id)),
            verification=dict(event_id=review_id, evidence_ref=ref(review_id), occurred_at=LATER))
        def current(identifier, suffix):
            self.assertEqual(identifier, source)
            return (dict(status="not_met", reference=reference) if suffix == "/outcome" else
                    dict(reference=reference, current=True, observation=observation, target=prior))
        writes = len(self.requests)
        with patch.object(self.pilot, "current", side_effect=current):
            with patch.dict(self.snap, {"prior_registration_id": prior_id}):
                with self.assertRaisesRegex(ValueError, "preserve frozen words, voice and segment boundaries"):
                    self.pilot.register(self.prepare())
            with patch.dict(self.snap, {"goal_scope": "Reassemble two parts"}):
                with self.assertRaisesRegex(ValueError, "preserve the predecessor whole-turn goal"):
                    self.pilot.register(self.prepare())
            with self.assertRaisesRegex(ValueError, "cite its verified predecessor"):
                self.pilot.register(dict(self.prepare(), source_reference={**reference, "registration_id": prior_id}))
            with self.pilot.rules.transaction() as conn:
                original = conn.execute("SELECT receipt FROM fanren_outcome_outbox WHERE id=? AND operation='target'",
                                        (source,)).fetchone()[0]
                conn.execute("UPDATE fanren_outcome_outbox SET receipt=NULL WHERE id=? AND operation='target'", (source,))
            with self.assertRaisesRegex(ValueError, "confirmed explicit whole-turn target"):
                self.pilot.register(self.prepare())
            with self.pilot.rules.transaction() as conn:
                conn.execute("UPDATE fanren_outcome_outbox SET receipt=? WHERE id=? AND operation='target'", (original, source))
                self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 2)
            self.assertEqual(len(self.requests), writes)
            prepared = self.prepare()
            output = self.pilot.register(prepared)
            target = output["target_receipt"]["target"]
            self.assertEqual(target["goal_id"], "Reassemble two parts")
            self.assertEqual(target["criterion"], self.snap["success_criteria"])
            self.assertIn(self.snap["goal_scope"], target["recheck_condition"])
            self.assertTrue({ref(PREP), ref(permit), ref(review_id)} <= set(target["evidence_refs"]))
            ledger = self.pilot.confirmed_registration(target["registration_id"])
            self.assertEqual(ledger["previous_registration_id"], source)
            self.assertEqual(ledger["goal"], self.pilot.confirmed_registration(source)["goal"])
            self.assertEqual(output, self.pilot.register(prepared))
            after = len(self.requests)
            with patch.dict(self.snap, {"question_key": "different key, same failed WAV", "target_version": "duplicate"}):
                with self.assertRaisesRegex(ValueError, "already has a successor"):
                    self.pilot.register(self.prepare())
            self.assertEqual(len(self.requests), after)
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 3)

    def test_historical_rate_uses_unchanged_preexisting_original_role_record(self):
        from audio_speed_renewal import carried_standard, SPEED_UNIT

        prior_id, comment = uid(130), uid(131)
        self.rows[comment] = row(comment, REVIEW, {})
        self.rows[comment]["content"] = "原验收标准：47个发音字 / 10.95秒，90%。"
        standard = dict(reference_id=ref(comment), reference_characters=47, reference_sample_rate_hz=24000,
                        reference_effective_frames=262800, measurement_unit=SPEED_UNIT, minimum_ratio_bps=9000)
        self.policy["audio_prior_speed_standards"] = {prior_id: dict(
            comment_id=comment, sha256=digest(self.rows[comment]["content"]), standard=standard,
            transcript_sha256=self.snap["facts"]["transcript_sha256"])}
        frozen = Site.model_validate(self.snap)
        preparation = dict(producer_id=LEAD, reviewer_id=REVIEW)
        thread = NativeThread(self.policy, frozen)
        self.assertEqual(carried_standard(thread, prior_id, preparation), (standard, ref(comment)))
        self.assertNotIn("speed_standard", thread.site.facts)
        with self.assertRaisesRegex(ValueError, "no structured or historically verified"):
            carried_standard(thread, uid(132), preparation)
        self.rows[comment]["updated_at"] = LATER
        with self.assertRaisesRegex(ValueError, "unchanged original-role"):
            carried_standard(thread, prior_id, preparation)
        self.rows[comment].update(created_at=AFTER, updated_at=AFTER)
        with self.assertRaisesRegex(ValueError, "before this decision"):
            carried_standard(thread, prior_id, preparation)

    def test_historical_execution_budget_is_recovered_only_from_verified_originals(self):
        from audio_rework import BUDGET
        from audio_speed_renewal import checked_audio_receipts, SPEED_METHOD, SPEED_UNIT

        self.relay()
        frozen = self.pilot.register(self.prepare())
        identifier = frozen["target_receipt"]["target"]["registration_id"]
        target_revision = frozen["target_receipt"]["target"]["registration_revision"]
        with self.pilot.rules.transaction() as conn:
            preparation, _, snapshot = self.pilot.state(conn, identifier)
        registered = Site.model_validate(dict(snapshot, success_criteria="语速不低于参考值 90%"))
        old_source, adoption, execution, run = [uid(i) for i in range(141, 145)]
        self.rows[old_source] = row(old_source, REVIEW, {})
        self.rows[old_source]["content"] = "原来已采用同一字速参考"
        slots = [dict(slot_id="orig-a", pronounced_han_characters=3), dict(slot_id="orig-b", pronounced_han_characters=3)]
        standard = dict(reference_id=ref(old_source), reference_characters=47, reference_sample_rate_hz=24000,
                        reference_effective_frames=262800, measurement_unit=SPEED_UNIT, minimum_ratio_bps=9000,
                        slots=slots)
        self.policy["audio_prior_speed_standards"] = {identifier: dict(
            comment_id=old_source, sha256=digest(self.rows[old_source]["content"]), standard=standard,
            transcript_sha256=registered.facts["transcript_sha256"])}
        self.rows[adoption] = row(adoption, LEAD, dict(kind="adoption", unit_id=registered.unit_id, artifact_version="v2"),
                                  when=AFTER)
        hashes = ["b"*64, "c"*64, "d"*64]
        expected = scope(registered.facts)
        actual = dict(
            kind="execution", unit_id=registered.unit_id, artifact_version="v2", registration_id=identifier,
            registration_revision=target_revision, adoption_comment_id=adoption,
            transcript_sha256=registered.facts["transcript_sha256"],
            audio_scope={key: value for key, value in expected.items() if key not in BUDGET},
            evidence_refs=[f"sha256:{hashes[0]}"], wav_sha256=hashes[1:],
            pace={name: {"sha256": sha} for name, sha in zip(("P023.wav", "part1.wav", "part2.wav"), hashes)},
            api_actions=[f"{run}/11-06/v1/p023-split/{identifier}/r{target_revision}/{slot['slot_id']}/generate_custom_voice/1"
                         for slot in slots],
        )
        self.rows[execution] = row(execution, LEAD, actual, when="2026-12-02T12:00:03Z")
        self.rows[execution]["source_task_id"] = run
        thread = NativeThread(self.policy, registered)
        measurement = dict(
            **{key: value for key, value in standard.items() if key != "slots"},
            method=SPEED_METHOD, artifact_sha256=hashes[0], effective_frames=50000, sample_rate_hz=24000,
            pronounced_han_characters=6, segments=[
                dict(**slot, sha256=sha, effective_frames=25000, sample_rate_hz=24000)
                for slot, sha in zip(slots, hashes[1:])],
        )
        review = dict(registration_id=identifier, artifact_version="v2", execution_comment_id=execution,
                      audio_scope=actual["audio_scope"], outcome="not_met", speed_measurement=measurement,
                      checks={"target_defect": "fail"}, evidence_refs=[f"sha256:{hashes[0]}"])
        def check_pair(action, verification):
            return checked_audio_receipts(self.pilot, thread, preparation, identifier, execution, action, verification)
        normalized, checked_review = check_pair(actual, review)
        self.assertEqual(normalized, dict(actual, audio_scope=expected))
        self.assertEqual(checked_review, dict(review, audio_scope=expected))
        self.assertNotEqual(review["audio_scope"], normalized["audio_scope"])
        for conflicting in (
            dict(review, registration_id=uid(145)), dict(review, artifact_version="other"),
            dict(review, execution_comment_id=uid(146)),
            dict(review, audio_scope=dict(review["audio_scope"], voice_reference="wrong")),
            dict(review, audio_scope=dict(review["audio_scope"], max_generation_per_segment=2)),
        ):
            with self.subTest(conflicting=conflicting), self.assertRaises(ValueError):
                check_pair(actual, conflicting)
        self.assertEqual(check_pair(normalized, review)[1], checked_review)
        explicit_review = dict(review, audio_scope=expected)
        self.assertIs(check_pair(actual, explicit_review)[1], explicit_review)
        self.assertIs(check_pair(normalized, explicit_review)[1], explicit_review)
        for conflicting in (
            dict(review, speed_measurement=dict(measurement, artifact_sha256=hashes[1])),
            dict(review, speed_measurement=dict(measurement, segments=list(reversed(measurement["segments"])))),
            dict(explicit_review, speed_measurement=dict(measurement, segments=list(reversed(measurement["segments"])))),
            dict(review, speed_measurement=dict(measurement, actual_ratio_bps=9600)),
            dict(review, speed_measurement=dict(measurement, reference_ref="another-source")),
            dict(review, outcome="met", checks={"target_defect": "pass"}),
        ):
            with self.subTest(conflicting=conflicting), self.assertRaises(ValueError):
                check_pair(actual, conflicting)
        with self.assertRaisesRegex(ValueError, "unique native slot"):
            check_pair(normalized, dict(explicit_review, speed_measurement=dict(
                measurement, segments=list(reversed(measurement["segments"])))))
        for bad in (dict(actual, transcript_sha256="0"*64), dict(actual, registration_revision=target_revision+1),
                    dict(actual, audio_scope={**actual["audio_scope"], "voice_reference": "wrong"})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_pair(bad, review)
        del self.policy["audio_prior_speed_standards"]
        with self.assertRaisesRegex(ValueError, "no structured or historically verified"):
            check_pair(actual, review)

    def test_speed_renewal_reuses_only_the_frozen_digest_from_the_actual_predecessor(self):
        from audio_speed_renewal import check_renewal_slots

        self.relay()
        saved = self.pilot.register(self.prepare())
        identifier = saved["target_receipt"]["target"]["registration_id"]
        with self.pilot.rules.transaction() as conn:
            _, _, prior = self.pilot.state(conn, identifier)
        current = Site.model_validate(dict(prior, target_version="v3", prior_registration_id=identifier))
        thread = NativeThread(self.policy, current)
        execution, adoption = uid(147), uid(148)
        event = dict(unit_id=current.unit_id, artifact_version=prior["target_version"], registration_id=identifier)
        self.rows[execution] = row(execution, LEAD, dict(event, kind="execution"), when=AFTER)
        self.rows[adoption] = row(adoption, LEAD, dict(event, kind="adoption"), when=AFTER)
        digest = "a" * 64
        preparation = dict(audio_authorization=dict(role="speed_renewal", renewal=dict(
            source_registration_id=identifier, slot_ids=["first", "second"], indexes=[1], reuse={"0": digest})))
        reused = dict(slot_id="first", sha256=digest, reused_from=ref(execution))
        generated = dict(slot_id="second", sha256="b" * 64, job_id="new-original-job")
        prior_action = dict(evidence_refs=[ref(execution), ref(adoption)], occurred_at=AFTER)
        with patch.object(self.pilot, "confirmed_registration", return_value={"first_effective_action": prior_action}):
            check_renewal_slots(self.pilot, thread, preparation, [reused, generated])
            for wrong in (
                [dict(reused, reused_from=ref(adoption)), generated],
                [dict(reused, sha256="c" * 64), generated],
                [dict(reused, reused_from=ref(uid(149))), generated],
                [reused, dict(generated, reused_from=ref(execution))],
            ):
                with self.subTest(slots=wrong), self.assertRaises(ValueError):
                    check_renewal_slots(self.pilot, thread, preparation, wrong)
            older = {key: value for key, value in event.items() if key != "registration_id"}
            self.rows[execution] = row(execution, LEAD, dict(older, kind="execution"), when=AFTER)
            check_renewal_slots(self.pilot, thread, preparation, [reused, generated])
            self.rows[execution] = row(execution, LEAD, dict(event, kind="execution", registration_id=uid(149)), when=AFTER)
            with self.assertRaisesRegex(ValueError, "original producer execution receipt"):
                check_renewal_slots(self.pilot, thread, preparation, [reused, generated])

    def pin_native_approval(self):
        self.rows[ORIGINAL]["content"] = "批准同一话轮两片各一次，沿用原词原声线。"
        self.policy["audio_native_approvals"] = {ref(ORIGINAL): dict(
            actor_id=OWNER, created_at=AT, sha256=digest(self.rows[ORIGINAL]["content"]), grant=GRANT)}
        text = f"G8 原消息 Sentinel_{'b' * 32}；原卡转达评论 {ORIGINAL}。"
        self.rows[COPY] = row(COPY, G8, dict(GRANT, authorization_source=text), kind="member", when=LATER)
        body = self.rows[COPY]["content"].replace('"candidate_id"', r'"candidate\_id"')
        body = body.replace(": [\n", ": \\[\n").replace("  ]", "  \\]").replace("Sentinel_", r"Sentinel\_")
        self.rows[COPY]["content"] = body
        self.policy["audio_imported_relays"] = {ref(COPY): dict(
            approval_ref=ref(ORIGINAL), poster_sha256=digest(body), authorization_source=text)}

    def test_pinned_native_prose_and_escaped_g8_relay_share_one_original_grant(self):
        self.pin_native_approval()
        previous = snapshot()
        previous.update(question_key="closed previous round", target_version="v1")
        self.snap["prior_registration_id"] = self.pilot.rules.register(previous)["registration_id"]
        first = self.pilot.register(self.prepare())
        proof = first["audio_authorization"]
        self.assertEqual((proof["role"], proof["origin"]["ref"], proof["origin"]["created_at"], proof["poster"]["actor_id"]),
                         ("g8", ref(ORIGINAL), AT, G8))
        self.assertNotIn("session_ref", proof["origin"])
        before = list(self.requests)
        sibling = uid(80)
        self.rows[sibling] = row(sibling, MIKA, dict(GRANT, approval_ref=ref(ORIGINAL)), when=LATER)
        self.snap["question_key"] = "same approved prose, new relay comment"
        self.snap["facts"]["action_authorization_ref"] = ref(sibling)
        with self.assertRaisesRegex(ValueError, "already belongs"):
            self.pilot.register(self.prepare())
        self.assertEqual(self.requests, before)
        with self.pilot.rules.transaction() as conn:
            reserved = conn.execute("SELECT origin_ref, registration_id FROM fanren_audio_authorization_uses").fetchall()
        self.assertEqual([tuple(item) for item in reserved],
                         [(ref(ORIGINAL), first["target_receipt"]["target"]["registration_id"])])

    def test_same_stored_markdown_format_works_for_new_relay_comments(self):
        self.pin_native_approval()
        self.policy.pop("audio_imported_relays")
        self.rows[COPY]["content"] = self.rows[COPY]["content"].replace(
            f"{ORIGINAL}。", f"{ORIGINAL}。仅补录本轮已批准的许可。"
        )
        previous = snapshot()
        previous.update(question_key="closed previous round", target_version="v1")
        self.snap["prior_registration_id"] = self.pilot.rules.register(previous)["registration_id"]
        first = self.pilot.register(self.prepare())
        self.assertEqual(first["audio_authorization"]["origin"]["ref"], ref(ORIGINAL))
        before = list(self.requests)
        for index, (actor, kind) in enumerate(((G8, "member"), (LEAD, "agent"), (MIKA, "agent"))):
            with self.subTest(actor=actor):
                new_id = uid(80 + index)
                self.rows[new_id] = row(new_id, actor, dict(GRANT, approval_ref=ref(ORIGINAL)), kind=kind, when=LATER)
                self.rows[new_id]["content"] = (
                    self.rows[new_id]["content"].replace('"approval_ref"', r'"approval\_ref"')
                    .replace(": [\n", ": \\[\n").replace("  ],", "  \\],")
                )
                self.snap["question_key"] = f"second use through {actor}"
                self.snap["facts"]["action_authorization_ref"] = ref(new_id)
                _, prepared = self.pilot.prepare(self.prepare())
                proof = prepared["audio_authorization"]
                self.assertEqual((proof["origin"]["ref"], proof["poster"]["ref"]), (ref(ORIGINAL), ref(new_id)))
                with self.assertRaisesRegex(ValueError, "already belongs"):
                    self.pilot.register(self.prepare())
        self.assertEqual(self.requests, before)

    def test_rendered_json_preserves_valid_strings_and_rejects_ambiguous_shapes(self):
        valid = {"note": r"an underscore \_ is part of this string"}
        self.assertEqual(decode_stored(json.dumps(valid)), valid)
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            decode_stored('{\n  "approval\\_ref": "x",\n  "approval_ref": "y"\n}')
        with self.assertRaises(ValueError):
            decode_stored(r'{"voice_reference":"C053\qRyan"}')

    def test_native_prose_requires_unchanged_original_verified_mapping_and_strict_relay(self):
        def no_mapping():
            self.policy.pop("audio_native_approvals")

        def scoped_conflict():
            self.policy["audio_native_approvals"][ref(ORIGINAL)]["grant"] = dict(GRANT, max_generation_per_segment=2)

        def bad_relay():
            self.rows[COPY]["content"] = self.rows[COPY]["content"].replace('"state": "approved",',
                                                                             '"state": "approved", "state": "approved",')
            self.policy["audio_imported_relays"][ref(COPY)]["poster_sha256"] = digest(self.rows[COPY]["content"])

        for action, error in [(lambda: self.rows.pop(ORIGINAL), "immutable original"),
                              (no_mapping, "not pinned"), (scoped_conflict, "exact audio repair"),
                              (lambda: self.rows[ORIGINAL].update(content="换了正文"), "host pin"),
                              (lambda: self.rows[ORIGINAL].update(author_id=OTHER), "authorized member"),
                              (lambda: self.rows[ORIGINAL].update(created_at=LATER, updated_at=LATER), "host pin"),
                              (bad_relay, "duplicate field")]:
            with self.subTest(error=error):
                self.pin_native_approval()
                saved = dict(self.rows[ORIGINAL])
                action()
                with self.assertRaisesRegex(ValueError, error):
                    self.pilot.register(self.prepare())
                self.rows[ORIGINAL] = saved
        self.assertEqual(self.requests, [])

    def test_revoking_original_prose_or_its_g8_relay_also_blocks_other_relay(self):
        self.pin_native_approval()
        sibling = uid(80)
        self.rows[sibling] = row(sibling, MIKA, dict(GRANT, approval_ref=ref(ORIGINAL)), when=LATER)
        self.snap["facts"]["action_authorization_ref"] = ref(sibling)
        for referenced in (ORIGINAL, COPY):
            with self.subTest(referenced=referenced):
                self.rows[OTHER] = row(OTHER, OWNER, dict(kind="authorization", state="revoked",
                                                        authorization_comment_id=referenced), kind="member", when=AFTER)
                with self.assertRaisesRegex(ValueError, "revoked"):
                    self.pilot.register(self.prepare())
        self.assertEqual(self.requests, [])


    def test_replay_and_legacy_readback(self):
        self.relay()
        old = snapshot()
        old.update(question_key="q1", target_version="v1")
        old_grant = row(OTHER, OWNER, dict(GRANT, artifact_version="v1"), kind="member")
        self.rows[OTHER] = old_grant
        old["facts"]["action_authorization_ref"] = ref(OTHER)
        for key in ("transcript_sha256", "segments", "max_generation_per_segment"):
            old["facts"].pop(key)
        old_id = self.pilot.rules.register(old)["registration_id"]
        with self.pilot.rules.transaction() as conn:
            conn.execute("INSERT INTO fanren_outcome_units VALUES (?,?,?,?)",
                         (old_id, canonical({"comment_id": uid(90), "reviewer_id": REVIEW, "producer_id": LEAD}),
                          "null", canonical(Site.model_validate(old).model_dump())))
        self.assertEqual(self.pilot.business_input(old)["prepare_comment_id"], uid(90))
        old_thread = NativeThread(self.policy, Site.model_validate(old))
        self.assertIsNone(old_thread.check_audio_authorization(scope(old["facts"]), LATER, legacy=True))
        self.snap["prior_registration_id"] = old_id
        first = self.pilot.register(self.prepare())
        self.assertEqual(first["audio_authorization"]["origin"]["ref"], ref(ORIGINAL))
        before = len(self.requests)
        self.assertEqual(self.pilot.register(self.prepare())["target_receipt"], first["target_receipt"])
        self.assertEqual(len(self.requests), before)
        self.relay(MIKA, "agent")
        self.snap["question_key"] = "other relay, same grant"
        with self.assertRaisesRegex(ValueError, "already belongs"):
            self.pilot.register(self.prepare())
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)
        self.assertEqual(len(self.requests), before)

    def test_original_revocation_crosses_relay_and_still_applies_after_freeze(self):
        self.relay()
        site, prep = self.pilot.prepare(self.prepare())
        self.rows[OTHER] = row(OTHER, OWNER, dict(kind="authorization", state="revoked", authorization_comment_id=ORIGINAL),
                               kind="member", when=AFTER)
        thread = NativeThread(self.policy, site)
        with self.assertRaisesRegex(ValueError, "revoked"):
            thread.check_audio_authorization(scope(site.facts), LATER, valid_until=AFTER, frozen=prep["audio_authorization"])

    def test_normal_registration_renews_only_verified_speed_failure_and_deduplicates(self):
        from audio_speed_renewal import checked_audio_receipts, SPEED_UNIT

        execution_id, review_id, policy_id = [uid(i) for i in (120, 121, 122)]
        prior = snapshot()
        prior.update(question_key="prior check", success_criteria="整轮字速至少参考值90%")
        common = dict(reference_id="frozen-r1", reference_characters=1, reference_effective_frames=24000,
                      reference_sample_rate_hz=24000, measurement_unit=SPEED_UNIT, minimum_ratio_bps=9000,
                      method="rms-dbfs-minus40-10ms-trim-outer-silence")
        slots = [dict(slot_id="slot-one", pronounced_han_characters=1),
                 dict(slot_id="slot-two", pronounced_han_characters=1)]
        prior["facts"]["speed_standard"] = dict(common, slots=slots)
        prior_id = self.pilot.rules.register(prior)["registration_id"]
        with self.pilot.rules.transaction() as conn:
            conn.execute("INSERT INTO fanren_outcome_units VALUES (?,?,?,?)",
                         (prior_id, canonical({"producer_id": LEAD, "reviewer_id": REVIEW}),
                          "null", canonical(Site.model_validate(prior).model_dump())))
        self.rows[policy_id] = row(policy_id, OWNER, {}, kind="member")
        self.rows[policy_id]["content"] = "/note\n只续未达冻结语速的原段，每片一次。"
        self.policy["audio_speed_renewal"] = dict(issue_id=I, comment_id=policy_id, actor_id=OWNER,
                                                   sha256=digest(self.rows[policy_id]["content"]))
        hashes = [ch * 64 for ch in "abc"]
        refs = ["sha256:" + item for item in hashes]
        fields = dict(artifact_version="v2", unit_id=prior["unit_id"], audio_scope=scope(prior["facts"]))
        self.rows[execution_id] = row(execution_id, LEAD, dict(fields, kind="execution", evidence_refs=refs, speed_artifact_sha256=hashes[0],
            speed_slots=[dict(slot_id="slot-one", sha256=hashes[1], job_id="old-a"),
                         dict(slot_id="slot-two", sha256=hashes[2], reused_from="native:old-b")]))
        measurement = dict(common, artifact_sha256=hashes[0],
                           pronounced_han_characters=2, sample_rate_hz=24000, effective_frames=60000, segments=[
                               dict(slots[0], sha256=hashes[1], sample_rate_hz=24000, effective_frames=30000),
                               dict(slots[1], sha256=hashes[2], sample_rate_hz=24000, effective_frames=24000)])
        self.rows[review_id] = row(review_id, REVIEW, dict(fields, kind="verification",
            execution_comment_id=execution_id, registration_id=prior_id, outcome="not_met", checks={"target_defect": "fail"},
            speed_measurement=measurement, evidence_refs=refs))
        native = NativeThread(self.policy, Site.model_validate(prior))
        executed, _ = native.receipt(execution_id, "execution", LEAD)
        reviewed, _ = native.receipt(review_id, "verification", REVIEW)
        self.assertEqual(checked_audio_receipts(self.pilot, native, {}, prior_id, execution_id, executed, reviewed),
                         (executed, reviewed))
        with self.assertRaisesRegex(ValueError, "contradicts"):
            checked_audio_receipts(self.pilot, native, {}, prior_id, execution_id, executed,
                                   dict(reviewed, outcome="met", checks={"target_defect": "pass"}))
        allow = dict(registration_id=prior_id, project_id=P, revision=1)
        result = dict(outcome="not_met", application={"effective_candidate_id": "retake-segment"},
                      application_artifact_version="v2", verification_artifact_version="v2",
                      recorded_at=AT, execution=dict(event_id=execution_id, evidence_ref=ref(execution_id)),
                      verification=dict(event_id=review_id, evidence_ref=ref(review_id), occurred_at=AT))
        self.snap.update(question_key="the next repair", prior_registration_id=prior_id, target_version="v3",
                         success_criteria=prior["success_criteria"])
        self.snap["facts"].update(speed_standard=prior["facts"]["speed_standard"],
                                  action_authorization_ref=ref(policy_id), defect_ref=ref(execution_id),
                                  speed_adjustments={"0": "首句一气接续"})

        def actual_prepare():
            raw = self.prepare()
            self.rows[PREP]["content"] = self.rows[PREP]["content"].replace('"artifact_version": "v2"',
                                                                          '"artifact_version": "v3"')
            return raw

        live_target = {}
        def live_read(identifier, path):
            if identifier != prior_id:
                self.assertEqual(path, "/outcome")
                return dict(status="pending", target=live_target)
            if path == "/outcome":
                return dict(status="not_met", reference=allow)
            return dict(current=True, reference=allow, observation=result)

        with patch.object(self.pilot, "current", side_effect=live_read):
            limited = dict(registration_id=prior_id, artifact_sha256=hashes[0], slot_ids=["slot-one"])
            self.policy["audio_speed_renewal"]["pilot_source"] = {**limited, "registration_id": uid(130)}
            with self.assertRaisesRegex(ValueError, "authorized pilot source registration"):
                self.pilot.register(actual_prepare())
            self.policy["audio_speed_renewal"]["pilot_source"] = {**limited, "slot_ids": ["slot-two"]}
            with self.assertRaisesRegex(ValueError, "authorized pilot slots"):
                self.pilot.register(actual_prepare())
            self.policy["audio_speed_renewal"]["pilot_source"] = {**limited, "artifact_sha256": hashes[1]}
            with self.assertRaisesRegex(ValueError, "original failure asset"):
                self.pilot.register(actual_prepare())
            rule = self.policy["audio_speed_renewal"]
            del rule["pilot_source"]
            rule["execution_ticket_source"] = {**limited, "registration_id": uid(130)}
            first = self.pilot.register(actual_prepare())
            live_target.update(first["target_receipt"]["target"])
            proof = first["audio_authorization"]
            self.assertEqual(proof["renewal"]["indexes"], [0])
            self.assertEqual(proof["renewal"]["reuse"], {"1": hashes[2]})
            identifier = first["target_receipt"]["target"]["registration_id"]
            self.assertIsNone(self.pilot.speed_ticket(identifier))
            self.assertEqual(self.pilot.register(actual_prepare()), first)
            adopted = uid(123)
            self.rows[adopted] = row(adopted, LEAD, dict(
                kind="adoption", unit_id=self.snap["unit_id"], artifact_version="v3", candidate_id="retake-segment",
                registration_id=identifier, registration_revision=first["target_receipt"]["target"]["registration_revision"]),
                when=AFTER)
            application = dict(kind="application", effective_candidate_id="retake-segment", selection="recommended",
                reason="same words and voice; one measured adjustment", revision=1, artifact_version="v3", task_id=I,
                unit_id=self.snap["unit_id"], observed_at=AFTER, evidence_refs=[ref(adopted)])
            self.pilot.check_audio_application(identifier, application)
            self.pilot.rules.record(identifier, application)
            self.pilot.rules.flush(self.pilot.client)
            self.assertIsNone(self.pilot.speed_ticket(identifier))
            for wrong in ({**limited, "slot_ids": ["slot-two"]}, {**limited, "artifact_sha256": hashes[1]}):
                rule["execution_ticket_source"] = wrong
                self.assertIsNone(self.pilot.speed_ticket(identifier))
            rule["execution_ticket_source"] = limited
            ticket = self.pilot.speed_ticket(identifier)
            self.assertEqual((ticket["indexes"], ticket["adjustments"], ticket["scope"]["max_generation_per_segment"]),
                             ([0], {"0": "首句一气接续"}, 1))
            unrelated = snapshot()
            unrelated["question_key"] = "ordinary unsent"
            unrelated["task_id"] = unrelated["origin"]["issue_id"] = uid(124)
            self.pilot.rules.register(unrelated)
            previous_writes = list(self.requests)
            readonly = Pilot(self.pilot.rules.config.model_dump(), self.pilot.rules.checkpoint, self.policy,
                             self.pilot.client, read_only=True)
            with readonly.rules.transaction() as conn:
                self.assertGreater(conn.execute("SELECT count(*) FROM outbox WHERE receipt IS NULL").fetchone()[0], 0)
            with patch.object(readonly, "current", side_effect=self.pilot.current.side_effect) as get:
                self.assertEqual(readonly.speed_ticket(identifier), ticket)
                self.assertEqual((ticket["thread_id"], ticket["producer_id"]), (ROOT_ID, LEAD))
                old_revision = live_target["registration_revision"]
                live_target["registration_revision"] += 1
                with self.assertRaisesRegex(ValueError, "exact live target"):
                    readonly.speed_ticket(identifier)
                live_target["registration_revision"] = old_revision
                revoked = uid(125)
                self.rows[revoked] = row(revoked, OWNER, dict(kind="authorization", state="revoked",
                                                          authorization_comment_id=policy_id), kind="member", when=AFTER)
                with self.assertRaisesRegex(ValueError, "standing audio speed authorization was revoked"):
                    readonly.speed_ticket(identifier)
                del self.rows[revoked]
                self.assertEqual(len(self.requests), len(previous_writes))
                get.side_effect = None
                get.return_value = {"status": "met", "reference": allow}
                with self.assertRaisesRegex(ValueError, "no current confirmed direct failure"):
                    readonly.speed_ticket(identifier)
            self.snap["question_key"] = "duplicate relay or observation"
            with self.assertRaisesRegex(ValueError, "already has a successor"):
                self.pilot.register(actual_prepare())
        with self.pilot.rules.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM fanren_audio_authorization_uses").fetchone()[0], 1)

    def test_record_guards_only_new_audio_adoption_and_rechecks_revocation(self):
        self.relay()
        registered = self.pilot.register(self.prepare())
        target = registered["target_receipt"]["target"]
        identifier = target["registration_id"]
        native = dict(kind="adoption", unit_id=GRANT["unit_id"], artifact_version="v2", candidate_id="retake-segment",
                      registration_id=identifier, registration_revision=target["registration_revision"])
        self.rows[OTHER] = row(OTHER, LEAD, native, when=AFTER)
        record = dict(kind="application", effective_candidate_id="retake-segment", observed_at=AFTER, evidence_refs=[ref(OTHER)])
        self.pilot.check_audio_application(identifier, record)
        self.rows[OTHER] = row(OTHER, LEAD, dict(native, registration_revision=999), when=AFTER)
        with self.assertRaisesRegex(ValueError, "confirmed native target"):
            self.pilot.check_audio_application(identifier, record)
        self.rows[OTHER] = row(OTHER, LEAD, native, when=AFTER)
        revoked = uid(90)
        self.rows[revoked] = row(revoked, OWNER, dict(kind="authorization", state="revoked", approval_ref=ref(ORIGINAL)),
                                 kind="member", when=AFTER)
        with self.assertRaisesRegex(ValueError, "revoked"):
            self.pilot.check_audio_application(identifier, record)
        self.pilot.check_audio_application(identifier, {"kind": "result"})


if __name__ == "__main__":
    unittest.main()
