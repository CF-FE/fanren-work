"""Native handoff facts, without project policy, mutations or acceptance inference."""


def trace(card, comments, runs, trigger, agent, current=None):
    """Match a direct trigger, a directed follow-up or a supplement in this thread.

    Caller supplies an independently scoped complete thread and validates authority.
    A matching task or a progress reply cannot establish acceptance or accounting.
    """
    issue, workspace = card["id"], card["workspace_id"]
    source, = [c for c in comments if c["id"] == trigger]
    if (source["issue_id"] != issue or source.get("deleted_at")
            or source["revision"] != 1 or source["type"] != "comment"):
        raise ValueError("verify original comment")
    triggers = {trigger}
    related = [c for c in comments if c["issue_id"] == issue and not c.get("deleted_at")]
    for row in related:
        if (row.get("parent_id") == trigger and row["author_id"] != agent
                and row.get("revision") == 1 and row.get("type") == "comment"
                and f"mention://agent/{agent})" in (row.get("content") or "")):
            triggers.add(row["id"])
    tasks = [r for r in runs if r["workspace_id"] == workspace and r["issue_id"] == issue
             and r["agent_id"] == agent and (r.get("trigger_comment_id") in triggers
                or triggers.intersection(r.get("delivered_comment_ids") or []))]
    replies = [c for c in related if c.get("parent_id") in triggers
               and c["author_type"] == "agent" and c["author_id"] == agent
               and c.get("type", "comment") == "comment" and c.get("revision", 1) == 1]
    state, phase = "reconcile", "unconfirmed"
    if replies:
        state = "read_back"
        task_ids = {t["id"] for t in tasks}
        phase = ("reply_linked" if any(r.get("source_task_id") in task_ids for r in replies)
                 else "reply_unverified")
    elif len(tasks) == 1:
        task = tasks[0]
        if task["status"] == "running":
            state = "continue_here" if current == task["id"] else "in_flight"
            phase = "running"
        elif task["status"] in ("queued", "waiting_local_directory", "dispatched", "deferred"):
            phase = "waiting"
        else:
            phase = "run_without_reply"
    elif tasks:
        phase = "multiple_runs"
    return dict(state=state, phase=phase, trigger=trigger, author=source["author_id"],
                triggers=sorted(triggers), runs=[(r["id"], r["status"]) for r in tasks],
                replies=[(c["id"], c.get("source_task_id")) for c in replies])
