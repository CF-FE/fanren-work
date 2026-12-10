"""Project a verified episode audio index into the existing chapter checklist."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID


def require(condition, message):
    if not condition:
        raise ValueError(message)


def slot_id(row):
    slot = row["source_slot"]
    value = slot.get("id") if isinstance(slot, dict) else slot
    require(isinstance(value, str) and value.strip(), "Missing source slot")
    return value


def update_row(description, issue, receipt, comments, raw, attachment_id):
    """Only the existing count and its evidence pointer can change."""
    index = json.loads(raw)
    episode = index["episode"]
    require(
        index["schema"] == "clou101.audio-index.v1"
        and index["issue_id"] == issue["id"]
        and re.fullmatch(r"[0-9]+-[0-9]+", episode)
        and issue["title"].startswith(episode + "｜"),
        "Index is not for this episode",
    )
    require(
        receipt["issue_id"] == issue["id"]
        and receipt["author_type"] == "agent"
        and receipt["author_id"] == issue["assignee_id"]
        and receipt.get("source_task_id")
        and receipt["revision"] == 1,
        "Need the owner's original Run receipt",
    )
    attachments = [a for a in receipt["attachments"] if a["id"] == attachment_id]
    require(len(attachments) == 1, "Attachment is not on this receipt")
    att = attachments[0]
    sha = hashlib.sha256(raw).hexdigest()
    require(
        att["issue_id"] == issue["id"]
        and att["comment_id"] == receipt["id"]
        and att["size_bytes"] == len(raw)
        and sha in receipt["content"],
        "Index bytes do not match the native receipt",
    )
    adopted, pending = index["pieces"], index["unresolved"]
    keys = [slot_id(r) for r in adopted + pending]
    require(keys and len(keys) == len(set(keys)), "Index contains duplicate slots")
    for row in adopted:
        require(
            re.fullmatch(r"[0-9a-f]{64}", row.get("sha256", ""))
            and row.get("frames", 0) > 0,
            "Adopted slot lacks audio evidence",
        )
    counts = f"{len(adopted)}/{len(keys)}"
    require(
        re.search(r"(?<![0-9])" + counts + r"(?![0-9])", receipt["content"]),
        "The owner's stated count does not match the attached index",
    )
    rows = [r for r in description.splitlines() if r.startswith("| ledger-snapshot |")]
    require(len(rows) == 1, "Expected one ledger-snapshot row")
    old = rows[0]
    count = re.compile(r"(?<![\w-])" + re.escape(episode) + r" (\d+)/(\d+)(?![0-9])")
    link = re.compile(
        r"\["
        + re.escape(episode)
        + r"\]\((https?://[^()\s]+/issues/"
        + re.escape(issue["id"])
        + r"#comment-)([0-9a-f-]{36})\)"
    )
    m, anchor = count.search(old), link.search(old)
    require(
        m and len(count.findall(old)) == 1 and anchor and len(link.findall(old)) == 1,
        "Existing episode count or its evidence link is ambiguous",
    )
    require(
        int(m[2]) == len(keys),
        "Frozen slot total changed; reconcile the source revision",
    )
    if anchor[2] == receipt["id"]:
        require(m[0] == episode + " " + counts, "Same receipt has a conflicting count")
    else:
        prev = comments.get(anchor[2])
        require(
            prev
            and prev["issue_id"] == issue["id"]
            and datetime.fromisoformat(prev["created_at"].replace("Z", "+00:00"))
            < datetime.fromisoformat(receipt["created_at"].replace("Z", "+00:00")),
            "Previous evidence missing or proposed receipt is stale",
        )
        require(
            int(m[1]) <= len(adopted),
            "Adopted count decreased; reconcile withdrawals explicitly",
        )
    new = count.sub(episode + " " + counts, old)
    new = link.sub(lambda hit: f"[{episode}]({hit[1]}{receipt['id']})", new)
    # Sum only the named episode counters in the existing checklist cell.
    columns = new.split(" | ")
    require(len(columns) == 7, "Unknown chapter checklist format")
    matches = re.findall(r"(?<![0-9-])([0-9]+-[0-9]+) ([0-9]+)/([0-9]+)", columns[5])
    require(
        len({e for e, _, _ in matches}) == len(matches)
        and all(
            f"[{e}](" in columns[6] and 0 <= int(n) <= int(d) for e, n, d in matches
        ),
        "Chapter episode counters conflict with their evidence links",
    )
    total = f"本行合计 {sum(int(n) for _, n, _ in matches)}/{sum(int(d) for _, _, d in matches)}。"
    columns[5] = re.sub(r"本行合计 [0-9]+/[0-9]+。", "", columns[5]) + total
    new = " | ".join(columns)
    return old, new, counts


def current_run(env):
    # In a warm Multica session the CLI applies the daemon's active overlay itself.
    # Read the task ID for attribution; leave all credential handling to the CLI.
    if env.get("MULTICA_TASK_ENV_FILE"):
        overlay = json.loads(Path(env["MULTICA_TASK_ENV_FILE"]).read_bytes())
        return (
            overlay.get("env", {}).get("MULTICA_TASK_ID")
            if overlay.get("active") is True
            else None
        )
    return (
        env.get("MULTICA_TASK_ID")
        if env.get("MULTICA_TOKEN", "").startswith("mat_")
        else None
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("workspace-id", "summary", "issue", "receipt", "attachment"):
        parser.add_argument("--" + flag, required=True, type=lambda x: str(UUID(x)))
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Update only the existing chapter row and read it back",
    )
    args = parser.parse_args()
    base = [
        os.environ.get("MULTICA_CLI_PATH") or "multica",
        "--workspace-id",
        args.workspace_id,
    ]

    def get(*parts):
        return json.loads(
            subprocess.check_output([*base, *parts, "--output", "json"], timeout=60)
        )

    parent = get("issue", "get", args.summary)
    child = get("issue", "get", args.issue)
    require(
        child["id"] == args.issue
        and parent["id"] == args.summary
        and args.summary != args.issue
        and child["workspace_id"] == parent["workspace_id"] == args.workspace_id
        and child["project_id"]
        and child["project_id"] == parent["project_id"],
        "Issue scope mismatch",
    )
    if args.apply:
        agent = os.environ.get("MULTICA_AGENT_ID")
        task = current_run(os.environ)
        require(
            agent
            and task
            and agent == parent["assignee_id"]
            and os.environ.get("MULTICA_WORKSPACE_ID") == args.workspace_id,
            "Apply requires the chapter owner's injected original Run",
        )
        require(
            any(
                r["id"] == task
                and r["status"] == "running"
                and r["agent_id"] == agent
                and r["issue_id"] == original
                and r["workspace_id"] == args.workspace_id
                for original in (args.summary, args.issue)
                for r in get("issue", "runs", original, "--active")
            ),
            "No matching owner Run on either original Issue",
        )
    comments = {
        c["id"]: c for c in get("issue", "comment", "list", args.issue, "--full")
    }
    record = comments[args.receipt]
    require(
        any(a["id"] == args.attachment for a in record["attachments"]),
        "Attachment not owned by the selected original receipt",
    )
    with TemporaryDirectory(prefix=".rollup-", dir=".") as directory:
        downloaded = json.loads(
            subprocess.check_output(
                [
                    *base,
                    "attachment",
                    "download",
                    args.attachment,
                    "--output-dir",
                    directory,
                ],
                timeout=60,
            )
        )
        path = Path(downloaded["path"]).resolve()
        require(
            path.parent == Path(directory).resolve()
            and downloaded["id"] == args.attachment,
            "Downloaded attachment identity mismatch",
        )
        raw = path.read_bytes()
    old, new, counts = update_row(
        parent["description"],
        child,
        comments[args.receipt],
        comments,
        raw,
        args.attachment,
    )
    status = "already_current" if old == new else "ready"
    if args.apply and new != old:
        # Server-side exact replacement rejects a concurrent edit. After an unknown ACK,
        # re-read the authoritative row before considering another write.
        cmd = [
            *base,
            "issue",
            "edit-description",
            args.summary,
            "--old",
            old,
            "--new",
            new,
            "--output",
            "json",
        ]
        require(task == current_run(os.environ), "Run changed before write")
        try:
            subprocess.run(cmd, capture_output=True, check=True, timeout=45)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            if new not in get("issue", "get", args.summary)["description"].splitlines():
                raise ValueError(
                    "Original write not confirmed; inspect the current row before retrying"
                ) from exc
        require(
            new in get("issue", "get", args.summary)["description"].splitlines(),
            "Chapter readback differs",
        )
        status = "updated"
    print(
        json.dumps(
            {
                "status": status,
                "counts": counts,
                "summary": args.summary,
                "source": args.issue,
                "receipt": args.receipt,
                "attachment": args.attachment,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(str(exc))
