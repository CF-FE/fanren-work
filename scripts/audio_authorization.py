"""Verify and preserve the original grant for one audio.targeted-rework action."""

import argparse
import hashlib
import json
import re
import sys
from itertools import chain
from uuid import UUID

from decision_service.project_rules import Site, instant
from decision_service.storage import canonical
from audio_rework import SCENE, SCOPE_FIELDS, budget

NATIVE_MEMBER = ("member", "user")
PROPOSAL_INTRO = "如同意以下唯一补录范围，请直接回复「同意」。"
NATIVE_CONFIRMATION_FORMAT = "host_verified_native_confirmation"
NATIVE_CONFIRMATION_PIN_FIELDS = frozenset((
    "binding_method", "actor_id", "confirmation_created_at", "confirmation_sha256", "proposal_id",
    "proposal_revision", "proposal_created_at", "proposal_updated_at", "origin_parent_comment_id",
    "question_key", "excluded_delegation_comment_id",
))
NATIVE_ASSENT = re.compile(r"(?:我)?同意[。！!.]?")


class AudioApprovalError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def decode(document):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate field in audio authorization")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(f"invalid JSON constant: {value}")

    fields = json.loads(document, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(fields, dict):
        raise ValueError("audio authorization must be an object")
    return fields


def stored_ui_json(document):
    """Undo the known line-level Markdown escapes applied by Multica."""
    document = re.sub(r'(?m)^([ \t]*")([a-z][a-z0-9]*(?:\\_[a-z][a-z0-9]*)+)("[ \t]*:)',
                      lambda m: m[1] + m[2].replace(r"\_", "_") + m[3], document)
    document = re.sub(r'(?m)^(\s*"(?:segments|instructions)"\s*:\s*)\\\[([ \t]*)$', r'\1[\2', document)
    document = re.sub(r'(?m)^([ \t]*)\\\]([ \t]*,?[ \t]*)$', r'\1]\2', document)
    return re.sub(r'(?m)^(\s*"authorization_source"\s*:\s*"[^"\\\r\n]*Sentinel)\\_([0-9a-f]{32}[^"\\\r\n]*"[ \t]*,?[ \t]*)$',
                  r'\1_\2', document)


def decode_stored(document):
    try:
        return decode(document)
    except json.JSONDecodeError:
        normalized = stored_ui_json(document)
        if normalized == document:
            raise
        return decode(normalized)


def relay_source_reference(thread, claim, *, g8):
    if "approval_ref" in claim:
        return claim["approval_ref"]
    text = claim.get("authorization_source")
    if g8 and isinstance(text, str):
        # Older G8 replies put a native source pointer in this exact line.
        # The resulting pointer still needs the full native approval check.
        match = re.fullmatch(
            r"G8 原消息 Sentinel_[0-9a-f]{32}；原卡转达评论 "
            r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})。仅补录本轮已批准的许可。",
            text,
        )
        if match:
            return thread.reference(match[1])
    return ""


def event(thread, row):
    return {"ref": thread.reference(row["id"]), "actor_id": row["author_id"], "actor_type": row["author_type"],
            "created_at": row["created_at"], "raw_text": row["content"], "sha256": digest(row["content"])}


def _unedited(row):
    return (not row.get("deleted_at") and row["revision"] == 1
            and instant(row.get("updated_at") or row["created_at"]) == instant(row["created_at"]))


def immutable(thread, row, before):
    return (row is not None and thread.in_scope(row) and _unedited(row)
            and instant(row["created_at"]) <= instant(before))


def approval_grant(site, facts):
    bound = {key: facts.get(key) for key in SCOPE_FIELDS if key != "action_authorization_ref"}
    if (any(not isinstance(value, str) or not value.strip() for value in bound.values())
            or not re.fullmatch(r"P[0-9]{3,}", bound["segment_id"])
            or site.unit_id != f"{bound['episode_id']}:{bound['segment_id']}"):
        raise ValueError("audio approval needs the original episode, segment, words, voice and defect")
    if "retake_instruction" in facts:
        instruction = facts["retake_instruction"]
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("the frozen retake instruction must be nonempty text")
        bound["retake_instruction"] = instruction
    return dict(bound, unit_id=site.unit_id, candidate_id="retake-segment", artifact_version=site.target_version)


def render_approval_scope(grant):
    # Quote values individually so embedded line breaks cannot change field boundaries.
    def quote(value):
        return json.dumps(value, ensure_ascii=False)

    parts = "、".join(quote(part) for part in grant["segments"])
    count = grant["max_generation_per_segment"]
    instruction = grant.get("retake_instruction")
    return "\n".join((
        f"请批准第 {quote(grant['episode_id'])} 集 {grant['segment_id']} 的定点补录，"
        f"成品限 {quote(grant['artifact_version'])} 版，保留原词和原声线参数。",
        f"台本版本 {quote(grant['transcript_revision'])}，原词 {quote(grant['line_text'])}。",
        f"原声线参数 {quote(grant['voice_reference'])}。",
        *((f"仅将表演提示改为 {quote(instruction)}。",) if instruction else ()),
        f"只补录以下 {len(grant['segments'])} 片，保持顺序，每片最多生成 {count} 次。{parts}",
        f"原问题记录 {quote(grant['defect_ref'])}。",
        f"台本校验值 {grant['transcript_sha256']}（供系统核对）。",
    ))


def proposal_slots(facts):
    if "speed_standard" not in facts:
        return []
    standard = facts["speed_standard"]
    slots = standard.get("slots") if isinstance(standard, dict) else None
    if not isinstance(slots, list) or len(slots) != len(facts["segments"]):
        raise AudioApprovalError("scope_mismatch", "native proposal requires the frozen ordered slot IDs")
    ids = [slot.get("slot_id") if isinstance(slot, dict) else None for slot in slots]
    if any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name) for name in ids) or len(set(ids)) != len(ids):
        raise AudioApprovalError("scope_mismatch", "native proposal requires unique frozen slot IDs")
    return ids


def proposal_body(scope, slots):
    return PROPOSAL_INTRO + "\n\n" + scope + ("\n原槽：" + "、".join(slots) if slots else "")


def approval_packet(draft):
    if draft.scene != SCENE or draft.origin is None or "speed_adjustments" in draft.facts:
        raise ValueError("use the original audio targeted-rework snapshot for one-off approval")
    grant = {**approval_grant(draft, draft.facts), **budget(draft.facts)}
    scope = render_approval_scope(grant)
    slots = proposal_slots(draft.facts)
    return {
        "workspace_id": draft.workspace_id,
        "project_id": draft.project_id,
        "issue_id": draft.task_id,
        "parent_comment_id": draft.origin.parent_comment_id,
        "scope": scope,
        "scope_sha256": digest(scope),
        "native_proposal": proposal_body(scope, slots) + "\n\nFANREN-ADR005\n" + json.dumps(
            dict(kind="authorization_proposal", state="pending", scope_sha256=digest(scope), slot_ids=slots, **grant),
            ensure_ascii=False, indent=2,
        ),
        "native_approval_draft": "FANREN-ADR005\n" + json.dumps(
            dict(kind="authorization", state="approved", **grant), ensure_ascii=False, indent=2
        ),
    }


def checked_confirmation(thread, row, expected):
    """Bind plain assent to one immutable direct parent and its exact grant."""
    parent = thread.comments.get(row.get("parent_id"))
    if not immutable(thread, parent, row["created_at"]):
        raise AudioApprovalError("source_incomplete", "plain approval requires its immutable direct proposal in the original thread")
    thread.audio_relay_role(parent)
    return _checked_proposal(thread, parent, expected)


def _checked_proposal(thread, parent, expected):
    scope = render_approval_scope(expected)
    scope_hash = digest(scope)
    slots = proposal_slots(thread.site.facts)
    pin = thread.policy.get("audio_native_proposals", {}).get(parent["id"])
    attachment_hash = None
    if pin:
        if pin["sha256"] != digest(parent["content"]):
            raise AudioApprovalError("source_changed", "native proposal comment differs from the verified original")
        if scope_hash != pin["scope_sha256"] or slots != pin["slot_ids"]:
            raise AudioApprovalError("scope_mismatch", "native proposal has a different frozen audio scope")
        body = thread.approval_attachment(parent, pin["attachment_id"])
        attachment_hash = digest(body)
        if attachment_hash != pin["attachment_sha256"]:
            raise AudioApprovalError("source_changed", "native proposal attachment differs from the verified original")
        marker, _, document = body.partition("\n")
        if marker.rstrip("\r") != "FANREN-ADR005":
            raise AudioApprovalError("source_incomplete", "native proposal attachment has no exact approval draft")
        grant = decode(document)
    else:
        prefix, separator, document = parent["content"].strip().partition("\n\nFANREN-ADR005\n")
        prefix = prefix.removeprefix("/note\n").lstrip()
        if not separator:
            raise AudioApprovalError("source_incomplete", "missing structured audio authorization or direct proposal")
        if prefix != proposal_body(scope, slots):
            raise AudioApprovalError("scope_mismatch", "native proposal prose differs from the exact frozen scope")
        proposal = decode_stored(document)
        if (set(proposal) != set(expected) | {"kind", "state", "scope_sha256", "slot_ids"}
                or (proposal["kind"], proposal["state"], proposal["scope_sha256"], proposal["slot_ids"]) != (
                    "authorization_proposal", "pending", scope_hash, slots)):
            raise AudioApprovalError("scope_mismatch", "native proposal must freeze exactly one matching audio action")
        grant = {key: proposal[key] for key in expected}
        grant.update(kind="authorization", state="approved")
    if set(grant) != set(expected) | {"kind", "state"}:
        raise AudioApprovalError("scope_mismatch", "native proposal must contain exactly one audio grant")
    match_original(grant, expected)
    proof = {"ref": thread.reference(parent["id"]), "actor_id": parent["author_id"], "created_at": parent["created_at"],
             "sha256": digest(parent["content"]), "scope_sha256": scope_hash, "slot_ids": slots}
    if attachment_hash:
        proof.update(attachment_id=pin["attachment_id"], attachment_sha256=attachment_hash)
    return grant, proof


def _checked_linked_confirmation(thread, row, pin, expected, before):
    """Use the host-verified original confirmation and the one pinned earlier proposal."""
    if (not isinstance(pin, dict) or pin.keys() != NATIVE_CONFIRMATION_PIN_FIELDS
            or pin["binding_method"] != NATIVE_CONFIRMATION_FORMAT):
        raise AudioApprovalError("source_unverified", "the host pin must verify the original native confirmation independently")
    site = thread.site
    if (site.question_key != pin["question_key"] or site.origin.parent_comment_id != pin["origin_parent_comment_id"]
            or expected["segments"] != [expected["line_text"]] or expected["max_generation_per_segment"] != 1
            or len(proposal_slots(site.facts)) != 1):
        raise AudioApprovalError("scope_mismatch", "linked confirmation is for the original preparation and whole slot only")
    proposal_id = pin["proposal_id"]
    parent = thread.comments.get(proposal_id)
    if parent is None or not thread.in_scope(parent):
        raise AudioApprovalError("source_not_found", "the pinned original proposal is missing from its native thread")
    excluded = pin["excluded_delegation_comment_id"]
    thread.reference(excluded)  # Validate the native comment ID; it need not exist in either thread.
    if excluded in (row["id"], proposal_id, site.origin.parent_comment_id):
        raise AudioApprovalError("source_unverified", "the audit-only delegation cannot serve as an authority anchor")
    if (row["author_id"] != pin["actor_id"] or (parent["author_type"], parent["author_id"]) !=
            ("agent", thread.policy["lead_id"])):
        raise AudioApprovalError("source_unverified", "linked confirmation or proposal has a different native author")
    if (row.get("parent_id") is not None or parent.get("deleted_at") or parent["revision"] != pin["proposal_revision"]
            or digest(row["content"]) != pin["confirmation_sha256"]
            or instant(row["created_at"]) != instant(pin["confirmation_created_at"])
            or instant(parent["created_at"]) != instant(pin["proposal_created_at"])
            or instant(parent["updated_at"]) != instant(pin["proposal_updated_at"])):
        raise AudioApprovalError("source_changed", "linked confirmation or proposal differs from its pinned original")
    if not (instant(parent["created_at"]) <= instant(parent["updated_at"]) < instant(row["created_at"]) < instant(before)):
        raise AudioApprovalError("source_time_mismatch", "the frozen proposal, confirmation and preparation are out of order")
    if (row["content"] != f"确认：**{expected['episode_id']} {expected['segment_id']}**"
            or not thread.policy.get("audio_native_proposals", {}).get(proposal_id)):
        raise AudioApprovalError("source_incomplete", "linked confirmation needs the exact assent and pinned proposal attachment")
    if thread.audio_relay_role(parent) != "project_lead":
        raise AudioApprovalError("source_unverified", "the original proposal requires the bound project lead")
    claim, proposal = _checked_proposal(thread, parent, expected)
    proposal.update(revision=parent["revision"], updated_at=parent["updated_at"], raw_text=parent["content"])
    return claim, proposal


def verify(thread, scope, policy, before, valid_until=None, *, frozen=None, legacy=False, load_approval=None):
    authorizers = policy["audio_authorizers"]
    ref = scope["action_authorization_ref"]
    child_id = ref.rpartition(":")[-1]
    pin = None if legacy else policy.get("audio_native_confirmation_links", {}).get(ref)
    linked = thread.read_comments(child_id) if pin is not None else {}
    row = (linked if pin is not None else thread.comments).get(child_id)
    if row is None:
        raise AudioApprovalError("source_not_found", "the audio authorization reference was not found in the original Issue thread")
    if instant(row["created_at"]) > instant(before):
        raise AudioApprovalError("source_after_prepare", "the audio authorization postdates the preparation or event it must precede")
    if (not _unedited(row) or thread.reference(child_id) != ref
            or (pin is None and not thread.in_scope(row))):
        raise AudioApprovalError("source_changed", "the audio action has no immutable authorization in the original Issue thread")
    poster = event(thread, row)
    direct = row["author_type"] in NATIVE_MEMBER and row["author_id"] in authorizers
    private = None
    proposal = None
    if legacy:
        if not direct:
            raise ValueError("historical audio grants require the original authorized member")
        claim = thread.fields(row) or {}
        origin, role = poster, "direct"
        expected = {key: scope[key] for key in SCOPE_FIELDS if key != "action_authorization_ref"}
        expected.update(unit_id=thread.site.unit_id, candidate_id="retake-segment", artifact_version=thread.site.target_version)
    else:
        expected = {**approval_grant(thread.site, scope), **budget(scope)}
        if pin is not None and not direct:
            raise AudioApprovalError("source_unverified", "linked confirmation requires the original authorized native member")
        if frozen is not None:
            if frozen["poster"] != poster:
                raise AudioApprovalError("source_changed", "frozen audio approval differs from its original comment")
            if frozen["scope"] != expected:
                raise AudioApprovalError("scope_mismatch", "frozen audio approval differs from its original scope")
            role = frozen["role"]
            imported = frozen.get("imported")
            external = frozen.get("external")
        else:
            role = "direct" if direct else thread.audio_relay_role(row)
            imported = policy.get("audio_imported_relays", {}).get(ref) if role == "g8" else None
            external = None
        document = thread.document(row)
        if pin is not None:
            claim, proposal = _checked_linked_confirmation(thread, row, pin, expected, before)
        elif document is None:
            if not direct or role != "direct" or not NATIVE_ASSENT.fullmatch(row["content"].strip()):
                raise AudioApprovalError("source_incomplete", "missing structured audio authorization")
            claim, proposal = checked_confirmation(thread, row, expected)
        else:
            claim = decode_stored(document)
        if imported is not None:
            if imported["poster_sha256"] != poster["sha256"]:
                raise ValueError("imported UI authorization bytes do not match the host pin")
        if role == "private_approval" or (frozen is None and "approval_request_id" in claim):
            if role == "direct" or imported is not None or "approval_ref" in claim:
                raise ValueError("private approval needs an unambiguous original-thread relay")
            match_original(claim, expected)
            origin = private = checked_private(thread, policy, claim, expected, row, load_approval)
            role = "private_approval"
        elif role == "direct":
            if "approval_ref" in claim:
                raise ValueError("a relayed source must use a bound relay account")
            origin = {**poster, "proposal": proposal} if proposal else poster
            if pin is not None:
                origin["format"] = NATIVE_CONFIRMATION_FORMAT
        elif imported is not None:
            if claim.get("authorization_source") != imported["authorization_source"]:
                raise ValueError("imported G8 source reference does not match the original relay")
            source_ref = imported["approval_ref"]
            if "approval_ref" in claim and claim["approval_ref"] != source_ref:
                raise ValueError("imported G8 relay declares a conflicting original approval reference")
        else:
            source_ref = relay_source_reference(thread, claim, g8=role == "g8")
        if role not in ("direct", "private_approval"):
            if not isinstance(source_ref, str):
                raise ValueError("relay must name the original audio approval reference")
            if source_ref.startswith("Sentinel_"):
                if frozen is None:
                    external = policy.get("audio_external_approvals", {}).get(source_ref)
                if external is None or external["original"]["ref"] != source_ref:
                    raise AudioApprovalError("source_unverified", "private approval is not independently verified in host policy")
                origin = checked_external(thread, external, authorizers, expected, row["created_at"])
            else:
                origin = checked_native(thread, source_ref, authorizers, expected, row["created_at"],
                                        policy.get("audio_native_approvals", {}).get(source_ref))
    match_original(claim, expected)
    if not legacy and origin["actor_id"] not in authorizers:
        # The original grant, not the relay account, has business approval authority.
        raise ValueError("original audio authorizer is not authorized")
    references = {child_id, ref, origin["ref"], origin["ref"].rpartition(":")[-1]}
    if private:
        references.update((private["reply_ref"], private["issue_ref"], private["request_comment_ref"],
                           private["request_comment_ref"].rpartition(":")[-1]))
    if origin.get("proposal"):
        refs = origin["proposal"]["ref"]
        references.update((refs, refs.rpartition(":")[-1]))
    if origin.get("attestation"):
        refs = origin["attestation"]["ref"]
        references.update((refs, refs.rpartition(":")[-1]))
    for other in chain(thread.comments.values(), linked.values()):
        if (other["id"] == child_id or other["author_id"] not in authorizers
                or other["author_type"] not in NATIVE_MEMBER
                or (other["id"] not in linked and not thread.in_scope(other)) or other.get("deleted_at")
                or (pin is None and not private and instant(other["created_at"]) < instant(origin["created_at"]))
                or (valid_until is not None and instant(other["created_at"]) > instant(valid_until))):
            continue
        if legacy:
            update = thread.fields(other) or {}
        else:
            document = thread.document(other)
            update = decode_stored(document) if document else {}
        if (update.get("kind"), update.get("state")) == ("authorization", "revoked") and any(
            revokes(thread, policy, update.get(field), references, origin["ref"], private=private)
            for field in ("authorization_comment_id", "approval_ref")
        ):
            raise AudioApprovalError("revoked", "the exact audio repair authorization was revoked")
    if legacy:
        return None
    return {"origin": origin, "poster": poster, "role": role, "scope": expected,
            "imported": imported, "external": external}


def match_original(fields, expected):
    if (fields.get("kind"), fields.get("state")) != ("authorization", "approved") or any(
        fields.get(key) != value or type(fields.get(key)) is not type(value) for key, value in expected.items()
    ):
        raise AudioApprovalError("scope_mismatch", "authorization does not approve the exact audio repair, version, segments and budget")


def checked_private(thread, policy, claim, expected, row, load_approval):
    config = policy.get("audio_private_approval")
    if not config or load_approval is None:
        raise ValueError("private audio approval is disabled for this project")
    site = thread.site
    if site.unit_id in config.get("protected_units", {}).get(site.task_id, ()):
        raise ValueError("this native audio unit must use its existing approval and execution ledger")
    request_id, issue_ref = claim.get("approval_request_id"), claim.get("approval_issue_ref")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", request_id):
        raise ValueError("invalid private audio approval_request_id")
    issue_base = config["issue_base_url"].rstrip("/")
    if not isinstance(issue_ref, str):
        raise ValueError("private audio approval requires the original Issue comment link")
    issue_url, separator, comment_id = issue_ref.partition("#comment-")
    try:
        valid_id = str(UUID(comment_id)) == comment_id
    except ValueError:
        valid_id = False
    issue_refs = {f"{issue_base}/{site.task_id}"}
    if thread.issue_identifier:
        issue_refs.add(f"{issue_base}/{thread.issue_identifier}")
    anchor = thread.comments.get(comment_id)
    if (not separator or issue_url not in issue_refs or not valid_id or anchor is row
            or not immutable(thread, anchor, row["created_at"])):
        raise ValueError("private audio approval is outside the frozen original Issue and request thread")

    data = load_approval(request_id)
    fixed = dict(project_id=site.project_id, request_id=request_id, issue_ref=issue_ref, scope=render_approval_scope(expected))
    for field, value in fixed.items():
        if data.get(field) != value:
            raise AudioApprovalError("scope_mismatch", f"private audio approval {field} does not match the approved original work unit")
    if data.get("status") == "pending":
        raise AudioApprovalError("awaiting_reply", "original private audio approval request is still pending")
    if data.get("status") == "declined" or data.get("decision") == "declined":
        raise AudioApprovalError("declined", "the original private audio approval was declined")
    fixed.update(status="approved", decision="approved")
    if (data.get("status"), data.get("decision")) != ("approved", "approved"):
        raise AudioApprovalError("source_unverified", "private audio approval does not match the approved original status and decision")
    for field in ("approver_id", "reply_ref", "attested_by"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise ValueError(f"private audio approval receipt is missing {field}")
    attestors = config.get("attestors")
    if (not isinstance(attestors, list) or data["attested_by"] not in attestors
            or data["approver_id"] not in policy["audio_authorizers"]):
        raise ValueError("private audio approval has an unauthorized approver or attestor")
    proof = {**fixed, **{key: data[key] for key in ("approver_id", "reply_ref", "attested_by")}}
    at = data.get("attested_at")
    if not isinstance(at, str):
        raise ValueError("private audio approval receipt is missing attested_at")
    try:
        ordered = instant(anchor["created_at"]) <= instant(at) <= instant(row["created_at"])
    except ValueError:
        ordered = False
    if not ordered:
        raise AudioApprovalError("source_time_mismatch", "private audio approval attested_at must follow the original request anchor and precede the relay")
    proof["attested_at"] = at
    # The native relay time is observable even if the receipt has no original reply timestamp.
    return {**proof, "format": "decision_service_private_approval",
            "ref": f"decision-service:{site.project_id}:approval:{request_id}",
            "request_comment_ref": thread.reference(comment_id), "actor_id": proof["approver_id"],
            "created_at": row["created_at"], "sha256": digest(canonical(proof))}


def checked_native(thread, source_ref, authorizers, expected, before, pin):
    source_id = source_ref.rpartition(":")[-1]
    source = thread.comments.get(source_id)
    if source is None:
        raise AudioApprovalError("source_not_found", "relay lacks an immutable original approval in this thread")
    if instant(source["created_at"]) > instant(before):
        raise AudioApprovalError("source_time_mismatch", "the original audio approval comes after the relay")
    if (not immutable(thread, source, before) or thread.reference(source_id) != source_ref
            or source["author_type"] not in NATIVE_MEMBER or source["author_id"] not in authorizers):
        raise AudioApprovalError("source_unverified", "relay lacks an immutable original approval from the authorized member")
    document = thread.document(source)
    if document is None:
        if pin is None and NATIVE_ASSENT.fullmatch(source["content"].strip()):
            _, proposal = checked_confirmation(thread, source, expected)
            return {**event(thread, source), "proposal": proposal}
        if pin is None or not source["content"].strip() or any(
            line.strip() == "FANREN-ADR005" for line in source["content"].splitlines()
        ):
            raise AudioApprovalError("source_incomplete", "original native prose approval is not pinned or has an incomplete structured receipt")
        proof = event(thread, source)
        if (pin["actor_id"] != proof["actor_id"] or pin["sha256"] != proof["sha256"]
                or instant(pin["created_at"]) != instant(proof["created_at"])):
            raise ValueError("original native approval author, time or bytes differ from the host pin")
        match_original(pin["grant"], expected)
        return {**proof, "format": "host_verified_native_prose"}
    original = decode_stored(document)
    if "approval_ref" in original:
        raise ValueError("the cited native original must not itself be a relay")
    match_original(original, expected)
    return event(thread, source)


def revokes(thread, policy, ref, references, origin, *, private=None):
    if not isinstance(ref, str):
        return False
    if ref in references:
        return True
    sibling = thread.comments.get(ref.rpartition(":")[-1])
    if sibling is None or not thread.in_scope(sibling):
        return False
    sibling_ref = thread.reference(sibling["id"])
    if ref not in (sibling_ref, sibling["id"]):
        return False
    imported = policy.get("audio_imported_relays", {}).get(sibling_ref)
    if imported and imported["poster_sha256"] == digest(sibling["content"]):
        return imported["approval_ref"] == origin
    try:
        document = thread.document(sibling)
        if not document:
            return False
        claim = decode_stored(document)
        if private:
            return (claim.get("approval_request_id"), claim.get("approval_issue_ref")) == (
                private["request_id"], private["issue_ref"]
            )
        g8 = sibling["author_type"] in NATIVE_MEMBER and sibling["author_id"] == policy.get("audio_g8_member_id")
        return relay_source_reference(thread, claim, g8=g8) == origin
    except ValueError:
        return False


def checked_external(thread, imported, authorizers, expected, before):
    """Private-channel original independently read and installed by the host maintainer."""
    record, pinned = imported["original"], imported["attestation"]
    row = thread.comments.get(pinned["comment_id"])
    if (not immutable(thread, row, before) or row["author_type"] not in NATIVE_MEMBER
            or row["author_id"] != record["actor_id"] or row["author_id"] not in authorizers
            or digest(row["content"]) != pinned["sha256"]):
        raise ValueError("private approval lacks its native authorizer attestation")
    if (record["actor_type"] not in NATIVE_MEMBER or not record["raw_text"].strip() or not record["session_ref"].strip()
            or not re.fullmatch(r"Sentinel_[0-9a-f]{32}", record["ref"]) or record["ref"] not in row["content"]
            or instant(record["created_at"]) > instant(row["created_at"])):
        raise ValueError("missing or mismatched original private approval provenance")
    match_original(imported["grant"], expected)
    return {**record, "sha256": digest(record["raw_text"]), "attestation": event(thread, row)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render an audio approval request from the original draft snapshot")
    parser.add_argument("--packet", action="store_true", help="include scope digest and an unsent native approval draft")
    args = parser.parse_args()
    try:
        packet = approval_packet(Site.model_validate(decode(sys.stdin.read())))
        print(json.dumps(packet, ensure_ascii=False) if args.packet else packet["scope"])
    except ValueError as error:
        raise SystemExit(str(error)) from None
