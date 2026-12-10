"""Prepare and compare one existing audio continuation approval with its original card."""

from argparse import ArgumentParser
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse
from uuid import UUID

MARKER = "FANREN-AUDIO-CONTINUATION/1"


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(result.utcoffset() is not None, "receipt timestamps must include a timezone")
    return result


def checked_comment(row, issue):
    need(
        row["issue_id"] == issue
        and row.get("type") == "comment"
        and row["revision"] == 1
        and not row.get("deleted_at")
        and instant(row["created_at"]) == instant(row["updated_at"]),
        "the comment must be an unedited original on this Issue",
    )


def prepare(
    card,
    project,
    workspace,
    comments,
    runs,
    request_id,
    proposal_id,
    origin,
    *,
    prior_scope_sha=None,
):
    issue_id = card["id"]
    workspace_id = card["workspace_id"]
    need(
        project["id"] == card["project_id"]
        and project["workspace_id"] == workspace_id
        and project["lead_type"] == "agent",
        "original Issue and project appointment differ",
    )
    entries = {row["id"]: row for row in comments}
    original = entries[request_id]
    proposal = entries[proposal_id]
    checked_comment(original, issue_id)
    checked_comment(proposal, issue_id)
    need(
        proposal["parent_id"] == request_id
        and proposal["author_type"] == "agent"
        and proposal["author_id"] == project["lead_id"]
        and instant(original["created_at"]) <= instant(proposal["created_at"]),
        "require the current lead's original proposal in direct reply to the original request",
    )
    need(
        any(
            run["id"] == proposal["source_task_id"]
            and run["workspace_id"] == workspace_id
            and run["issue_id"] == issue_id
            and run["agent_id"] == proposal["author_id"]
            for run in runs
        ),
        "no original project-lead Run for the proposal",
    )
    scope = proposal["content"]
    need(
        scope.strip()
        and len(scope) <= 8192
        and "FANREN-ADR005" not in scope.splitlines(),
        "approval scope is empty, oversized or belongs to the targeted retake route",
    )
    body_hash = sha256(scope.encode("utf-8")).hexdigest()
    if MARKER not in scope.splitlines():
        need(
            prior_scope_sha == body_hash,
            "historical continuation proposal requires its reviewed exact scope digest",
        )
    need(
        workspace["id"] == workspace_id,
        "native workspace lookup returned a different workspace",
    )
    slug = workspace["slug"]
    parsed = urlparse(origin)
    need(
        parsed.scheme in ("http", "https")
        and parsed.netloc
        and not parsed.username
        and not parsed.password
        and parsed.path in ("", "/")
        and not parsed.params
        and not parsed.query
        and not parsed.fragment,
        "expected the workspace's web origin",
    )
    return {
        "stage": "prepared",
        "approval_input": {
            "project_id": project["id"],
            "request_id": request_id,
            "issue_ref": f"{origin.rstrip('/')}/{slug}/issues/{issue_id}#comment-{proposal_id}",
            "scope": scope,
        },
        "original_request_at": original["created_at"],
        "original_proposal_at": proposal["created_at"],
        "scope_sha256": body_hash,
    }


def compare(prepared, receipt, *, approver, attestor, reply_ref=None):
    if (receipt.get("error") or {}).get("code") == "not_found":
        return {
            "stage": "approval_record_missing",
            "request_id": prepared["approval_input"]["request_id"],
        }
    bound = prepared["approval_input"]
    need(
        all(receipt.get(key) == value for key, value in bound.items()),
        "approval receipt does not match the original request and frozen scope",
    )
    opened = instant(receipt["opened_at"])
    need(
        opened >= instant(prepared["original_proposal_at"]),
        "approval record predates the frozen proposal",
    )
    status = receipt["status"]
    if status in ("pending", "declined", "revoked"):
        return {"stage": "approval_" + status, "request_id": bound["request_id"]}
    if MARKER not in bound["scope"].splitlines():
        need(
            reply_ref,
            "historical proposal requires the reviewed original reply reference",
        )
    need(
        status == receipt.get("decision") == "approved"
        and receipt.get("approver_id") == approver
        and receipt.get("attested_by") == attestor
        and receipt.get("reply_ref")
        and (reply_ref is None or receipt["reply_ref"] == reply_ref)
        and instant(receipt["attested_at"]) >= opened,
        "approval witness, original reply or times differ",
    )
    return {
        "stage": "receipt_readable",
        "request_id": bound["request_id"],
        "opened_at": receipt["opened_at"],
        "attested_at": receipt["attested_at"],
        "original_proposal_at": prepared["original_proposal_at"],
        "reply_ref": receipt["reply_ref"],
        "scope_sha256": prepared["scope_sha256"],
    }


def native(cli, workspace, *args):
    result = subprocess.run(
        [cli, "--workspace-id", str(workspace), *args, "--output", "json"],
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    need(result.returncode == 0, "native read failed: " + " ".join(args[:3]))
    return json.loads(result.stdout)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--workspace", required=True, type=UUID)
    p.add_argument("--issue", required=True, type=UUID)
    p.add_argument("--request", required=True, type=UUID)
    p.add_argument("--proposal", required=True, type=UUID)
    p.add_argument("--web-origin", required=True)
    p.add_argument(
        "--prior-scope-sha",
        help="Reviewed exact digest for a proposal predating the continuation marker",
    )
    p.add_argument(
        "--receipt",
        type=Path,
        help="JSON returned by the authorized Decision Service get_approval_request",
    )
    p.add_argument("--approver")
    p.add_argument("--attestor")
    p.add_argument("--reply-ref")
    args = p.parse_args()
    cli = os.environ.get("MULTICA_CLI_PATH", "multica")
    read = lambda *values: native(cli, args.workspace, *values)
    issue = str(args.issue)
    card = read("issue", "get", issue)
    need(
        card["id"] == issue and card["workspace_id"] == str(args.workspace),
        "native lookup returned a different Issue or workspace",
    )
    project = read("project", "get", card["project_id"])
    comments = read(
        "issue", "comment", "list", issue, "--thread", str(args.proposal), "--full"
    )
    result = prepare(
        card,
        project,
        read("workspace", "get", str(args.workspace)),
        comments,
        read("issue", "runs", issue),
        str(args.request),
        str(args.proposal),
        args.web_origin,
        prior_scope_sha=args.prior_scope_sha,
    )
    if args.receipt:
        need(
            args.approver and args.attestor,
            "receipt comparison requires the appointed approver and attestor",
        )
        result = compare(
            result,
            json.loads(args.receipt.read_text(encoding="utf-8")),
            approver=args.approver,
            attestor=args.attestor,
            reply_ref=args.reply_ref,
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        sys.exit(str(error))
