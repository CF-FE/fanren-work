"""Reconcile one explicitly selected Fanren audio review receipt. Default read only."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid5, NAMESPACE_URL

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "workflow-by-multica/deployment"))
from production_cycle.handoff_trace import trace

WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
PROJECT = "be3d81b3-9bbd-4b58-98f6-6180911cea96"
DSH = "57fee1c5-429c-4f28-86a6-1194def8b3bd"
OMP = "55018af7-7e18-404a-ba44-fe1a17167945"


def bound_verification(source, comments, owner):
    """Require the owner's directed review and its matching original execution."""
    def original(identifier):
        row, = [c for c in comments if c["id"] == identifier]
        if (row["issue_id"] != source["issue_id"] or row["author_type"] != "agent"
                or row["author_id"] != owner or row["revision"] != 1 or row.get("deleted_at")):
            raise ValueError("unverified handoff or execution")
        return row

    def record(row):
        _, body = row["content"].split("\nFANREN-ADR005\n")
        return json.loads(body)

    handoff = original(source["parent_id"])
    result = record(source)
    execution = original(result["execution_comment_id"])
    facts = record(execution)
    return (result["kind"] == "verification" and facts["kind"] == "execution"
            and f"mention://agent/{OMP})" in handoff["content"]
            and execution["id"] in handoff["content"]
            and handoff["source_task_id"] == execution["source_task_id"] == facts["execution_run_id"]
            and handoff["parent_id"] == execution["parent_id"]
            and all(result[k] == facts[k] for k in ("unit_id", "artifact_version", "registration_id", "audio_scope")))


def inspect(card, project, comments, runs, receipt, owner):
    return inspect_with_trace(card, project, comments, runs, receipt, owner)[0]


def inspect_with_trace(card, project, comments, runs, receipt, owner):
    source, = [c for c in comments if c["id"] == receipt]
    issue = card["id"]
    if (card["workspace_id"] != WORKSPACE or card["project_id"] != PROJECT
            or project["id"] != PROJECT or project["lead_type"] != "agent"
            or owner != project["lead_id"] or owner in (DSH, OMP)
            or source["issue_id"] != issue or source["author_type"] != "agent"
            or source["author_id"] not in (DSH, OMP) or source["type"] != "comment"
            or source["revision"] != 1 or source.get("deleted_at")):
        raise ValueError("verify original, project and current lead")
    facts = trace(card, comments, runs, receipt, owner)
    if card["status"] not in ("in_progress", "in_review"):
        return "hold", facts
    tasks = [r for r in runs if r["issue_id"] == issue and r["workspace_id"] == WORKSPACE]
    review, = [r for r in tasks if r["id"] == source["source_task_id"] and r["agent_id"] == source["author_id"]]
    if (review.get("squad_id") or not source.get("parent_id")
            or source["parent_id"] != review.get("trigger_comment_id")):
        return "hold", facts
    # Only the original direct request can justify a manual lead notification.
    requests = [c for c in comments if c["id"] == source["parent_id"]]
    if len(requests) != 1:
        return "hold", facts
    request = requests[0]
    origin = review.get("attribution") or {}
    evidence = origin.get("evidence") or {}
    if (request["issue_id"] != issue or request["author_type"] != "agent"
            or request["author_id"] != owner or request["type"] != "comment"
            or request["revision"] != 1 or request.get("deleted_at")
            or f"](mention://agent/{source['author_id']})" not in (request.get("content") or "")
            or origin.get("delegated_from_task_id") not in (None, request.get("source_task_id"))
            or evidence.get("kind") not in (None, "comment")
            or evidence.get("ref_id") not in (None, request["id"])
            or not any(r["id"] == request.get("source_task_id") and r["agent_id"] == owner
                       and not r.get("squad_id") for r in tasks)):
        return "hold", facts
    if source["author_id"] == OMP and not bound_verification(source, comments, owner):
        return "hold", facts
    if facts["runs"] or facts["replies"]:
        return ("read_back" if facts["phase"] == "reply_linked" else "reconcile"), facts
    if any(c.get("resolved_at") and c["issue_id"] == issue and (
            not c.get("parent_id") or c["id"] in (request["id"], receipt)) for c in comments):
        return "reconcile", facts
    if any(r.get("trigger_comment_id") == receipt or receipt in (r.get("delivered_comment_ids") or [])
           for r in tasks):
        return "reconcile", facts
    if any("mention://agent/" in (c.get("content") or "") or c["author_id"] == owner
           for c in comments if c != request and c["created_at"] >= source["created_at"]):
        return "reconcile", facts
    if any(c["author_id"] in (DSH, OMP) and c["created_at"] > source["created_at"] for c in comments):
        return "reconcile", facts
    if review["status"] != "completed" or any(r["status"] not in ("completed", "failed", "cancelled")
                                              for r in tasks):
        return "hold", facts
    return "missing", facts


def read(*args):
    return json.loads(subprocess.check_output(["multica", *args, "--output", "json"], timeout=40))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("issue", "receipt", "owner"):
        parser.add_argument(field, type=lambda value: str(UUID(value)))
    parser.add_argument("--recover", action="store_true", help="Direct lead requests only, after checking scope and other threads")
    a = parser.parse_args()
    card = read("issue", "get", a.issue)
    if card["id"] != a.issue:
        raise ValueError("issue mismatch")
    project = read("project", "get", PROJECT)
    comments = read("issue", "comment", "list", a.issue, "--thread", a.receipt, "--full")
    runs = read("issue", "runs", a.issue)
    state, facts = inspect_with_trace(card, project, comments, runs, a.receipt, a.owner)
    key = str(uuid5(NAMESPACE_URL, f"fanren-review-return/{a.issue}/{a.receipt}"))
    print(json.dumps(dict(state=state, receipt=a.receipt, key=key, trace=facts)), flush=True)
    if state == "missing" and a.recover:
        if read("issue", "runs", a.issue, "--active"):
            raise RuntimeError("active run, reconcile first")
        body = (f"[@凡人项目负责人](mention://agent/{a.owner}) 请核收本帖听核回件 {a.receipt}，"
                "沿原卡和原登记号核对在途、回执及已记进度。仅在原授权内补记缺项并读回，结果不明先对账。不得重听、录制、领额、代签或另行派工。")
        result = read("issue", "comment", "add", a.issue, "--parent", a.receipt,
                      "--idempotency-key", key, "--content", body)
        current = read("issue", "comment", "list", a.issue, "--thread", a.receipt, "--full")
        reply, = [c for c in current if c["id"] == result["id"] and c["parent_id"] == a.receipt
                  and c["issue_id"] == a.issue and not c.get("deleted_at") and c["content"] == body]
        print(reply["id"])


if __name__ == "__main__":
    main()
