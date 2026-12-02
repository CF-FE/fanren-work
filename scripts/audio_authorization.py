"""Verify and preserve the original grant for one audio.targeted-rework action."""

import hashlib
import json
import re

from decision_service.project_rules import instant
from audio_rework import budget

NATIVE_MEMBER = ("member", "user")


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


def immutable(thread, row, before):
    return (row is not None and thread.in_scope(row) and not row.get("deleted_at") and row["revision"] == 1
            and instant(row.get("updated_at") or row["created_at"]) == instant(row["created_at"])
            and instant(row["created_at"]) <= instant(before))


def verify(thread, scope, policy, before, valid_until=None, *, frozen=None, legacy=False):
    authorizers = policy["audio_authorizers"]
    ref = scope["action_authorization_ref"]
    child_id = ref.rpartition(":")[-1]
    row = thread.comments.get(child_id)
    if not immutable(thread, row, before) or thread.reference(child_id) != ref:
        raise ValueError("the audio action has no immutable authorization in the original Issue thread")
    poster = event(thread, row)
    bound = {key: scope[key] for key in
             ("episode_id", "segment_id", "transcript_revision", "line_text", "voice_reference", "defect_ref")}
    bound.update(unit_id=thread.site.unit_id, candidate_id="retake-segment", artifact_version=thread.site.target_version)
    direct = row["author_type"] in NATIVE_MEMBER and row["author_id"] in authorizers
    if legacy:
        if not direct:
            raise ValueError("historical audio grants require the original authorized member")
        claim = thread.fields(row) or {}
        origin, role = poster, "direct"
        expected = bound
    else:
        expected = {**bound, **budget(scope)}
        if frozen is not None:
            if frozen["poster"] != poster or frozen["scope"] != expected:
                raise ValueError("frozen audio approval proof differs from its original comment or scope")
            role = frozen["role"]
            imported = frozen.get("imported")
            external = frozen.get("external")
        else:
            role = "direct" if direct else thread.audio_relay_role(row)
            imported = policy.get("audio_imported_relays", {}).get(ref) if role == "g8" else None
            external = None
        document = thread.document(row)
        if document is None:
            raise ValueError("missing structured audio authorization")
        if imported is not None:
            if imported["poster_sha256"] != poster["sha256"]:
                raise ValueError("imported UI authorization bytes do not match the host pin")
        claim = decode_stored(document)
        if role == "direct":
            if "approval_ref" in claim:
                raise ValueError("a relayed source must use a bound relay account")
            origin = poster
        elif imported is not None:
            if claim.get("authorization_source") != imported["authorization_source"]:
                raise ValueError("imported G8 source reference does not match the original relay")
            source_ref = imported["approval_ref"]
            if "approval_ref" in claim and claim["approval_ref"] != source_ref:
                raise ValueError("imported G8 relay declares a conflicting original approval reference")
        else:
            source_ref = relay_source_reference(thread, claim, g8=role == "g8")
        if role != "direct":
            if not isinstance(source_ref, str):
                raise ValueError("relay must name the original audio approval reference")
            if source_ref.startswith("Sentinel_"):
                if frozen is None:
                    external = policy.get("audio_external_approvals", {}).get(source_ref)
                if external is None or external["original"]["ref"] != source_ref:
                    raise ValueError("private approval is not independently verified in host policy")
                origin = checked_external(thread, external, authorizers, expected, row["created_at"])
            else:
                origin = checked_native(thread, source_ref, authorizers, expected, row["created_at"],
                                        policy.get("audio_native_approvals", {}).get(source_ref))
    match_original(claim, expected)
    if not legacy and origin["actor_id"] not in authorizers:
        # The original grant, not the relay account, has business approval authority.
        raise ValueError("original audio authorizer is not authorized")
    references = {child_id, ref, origin["ref"], origin["ref"].rpartition(":")[-1]}
    if origin.get("attestation"):
        refs = origin["attestation"]["ref"]
        references.update((refs, refs.rpartition(":")[-1]))
    for other in thread.comments.values():
        if (other["id"] == child_id or other["author_id"] not in authorizers
                or other["author_type"] not in NATIVE_MEMBER or not thread.in_scope(other)
                or other.get("deleted_at") or instant(other["created_at"]) < instant(origin["created_at"])
                or (valid_until is not None and instant(other["created_at"]) > instant(valid_until))):
            continue
        if legacy:
            update = thread.fields(other) or {}
        else:
            document = thread.document(other)
            update = decode_stored(document) if document else {}
        if (update.get("kind"), update.get("state")) == ("authorization", "revoked") and any(
            revokes(thread, policy, update.get(field), references, origin["ref"])
            for field in ("authorization_comment_id", "approval_ref")
        ):
            raise ValueError("the exact audio repair authorization was revoked")
    if legacy:
        return None
    return {"origin": origin, "poster": poster, "role": role, "scope": expected,
            "imported": imported, "external": external}


def match_original(fields, expected):
    if (fields.get("kind"), fields.get("state")) != ("authorization", "approved") or any(
        fields.get(key) != value or type(fields.get(key)) is not type(value) for key, value in expected.items()
    ):
        raise ValueError("authorization does not approve the exact audio repair, version, segments and budget")


def checked_native(thread, source_ref, authorizers, expected, before, pin):
    source_id = source_ref.rpartition(":")[-1]
    source = thread.comments.get(source_id)
    if (not immutable(thread, source, before) or thread.reference(source_id) != source_ref
            or source["author_type"] not in NATIVE_MEMBER or source["author_id"] not in authorizers):
        raise ValueError("relay lacks an immutable original approval from the authorized member")
    document = thread.document(source)
    if document is None:
        if pin is None or not source["content"].strip() or any(
            line.strip() == "FANREN-ADR005" for line in source["content"].splitlines()
        ):
            raise ValueError("original native prose approval is not pinned or has an incomplete structured receipt")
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


def revokes(thread, policy, ref, references, origin):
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
        g8 = sibling["author_type"] in NATIVE_MEMBER and sibling["author_id"] == policy.get("audio_g8_member_id")
        return relay_source_reference(thread, decode_stored(document), g8=g8) == origin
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
