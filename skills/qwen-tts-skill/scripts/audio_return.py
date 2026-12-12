"""Read-only native return check. Never grants approval or dispatches work."""
import argparse
import json
import subprocess
from uuid import UUID


def inspect_return(card, comments, runs, trigger, agent, current=None):
    issue = card["id"]
    source, = [c for c in comments if c["id"] == trigger]
    if (source["issue_id"] != issue or source.get("deleted_at") or
            source["revision"] != 1 or source["type"] != "comment"):
        raise ValueError("verify original comment")
    receipts = [c for c in comments if c["issue_id"] == issue and
                c.get("parent_id") == trigger and c["author_type"] == "agent"
                and c["author_id"] == agent]
    tasks = [r for r in runs if r["workspace_id"] == card["workspace_id"]
             and r["issue_id"] == issue and r["agent_id"] == agent
             and (r.get("trigger_comment_id") == trigger or
                  trigger in (r.get("delivered_comment_ids") or []))]
    # A reply can be a progress note. Always inspect it before any next action.
    state = "reconcile"
    if receipts:
        state = "read_back"
    elif len(tasks) == 1 and tasks[0]["status"] == "running":
        state = "continue_here" if current == tasks[0]["id"] else "in_flight"
    return dict(state=state, trigger=trigger, author=source["author_id"],
                runs=[(r["id"], r["status"]) for r in tasks],
                replies=[(c["id"], c.get("source_task_id")) for c in receipts])


def native(*args):
    return json.loads(subprocess.check_output(
        ["multica", "issue", *args, "--output", "json"], timeout=30))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("project", "issue", "trigger", "agent"):
        parser.add_argument(field, type=lambda s: str(UUID(s)))
    parser.add_argument("--current", type=lambda s: str(UUID(s)))
    a = parser.parse_args()
    card = native("get", a.issue)
    if card["project_id"] != a.project or card["id"] != a.issue:
        raise ValueError("wrong project or issue")
    runs = native("runs", a.issue)
    thread = native("comment", "list", a.issue, "--thread", a.trigger, "--full")
    print(json.dumps(inspect_return(card, thread, runs, a.trigger, a.agent, a.current)))
