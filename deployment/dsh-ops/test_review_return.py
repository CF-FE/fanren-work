import unittest
from review_return import DSH, PROJECT, WORKSPACE, inspect


class Recovery(unittest.TestCase):
    def setUp(self):
        self.card = dict(id="i", workspace_id=WORKSPACE, project_id=PROJECT, status="in_progress")
        self.project = dict(id=PROJECT, lead_type="agent", lead_id="o")
        self.note = dict(id="c", issue_id="i", author_type="agent", author_id=DSH, revision=1,
                         parent_id="p", source_task_id="r", type="comment", created_at="1", content="pending")
        self.review = dict(id="r", trigger_comment_id="p", issue_id="i", workspace_id=WORKSPACE,
                           status="completed", agent_id=DSH)
        self.comments = [self.note]
        self.runs = [self.review]

    def state(self):
        return inspect(self.card, self.project, self.comments, self.runs, "c", "o")

    def test_missing_then_ack_loss(self):
        self.assertEqual(self.state(), "missing")
        self.note["content"] += " mention://agent/o"
        self.assertEqual(self.state(), "reconcile")
        self.runs.append(dict(self.review, id="o1", agent_id="o", delivered_comment_ids=["c"]))
        self.assertEqual(self.state(), "reconcile")

    def test_inflight_or_closed(self):
        self.review["status"] = "running"
        self.assertEqual(self.state(), "hold")
        self.review["status"] = "completed"
        self.card["status"] = "done"
        self.assertEqual(self.state(), "hold")

    def test_later_return(self):
        self.comments.append(dict(self.note, id="other", created_at="2"))
        self.assertEqual(self.state(), "reconcile")

    def test_changed_lead_or_edited(self):
        self.project["lead_id"] = "other"
        with self.assertRaises(ValueError):
            self.state()
        self.project["lead_id"] = "o"
        self.note["revision"] = 2
        with self.assertRaises(ValueError):
            self.state()

    def test_recover_same_key_and_no_second_post(self):
        from unittest.mock import patch
        import io
        from review_return import main, trace
        import uuid

        ids = {name: str(uuid.uuid4()) for name in ("i", "o", "c")}
        self.card.update(id=ids["i"])
        self.review.update(issue_id=ids["i"])
        self.note.update(issue_id=ids["i"], id=ids["c"])
        self.project.update(lead_id=ids["o"])
        keys = []
        active_checks = []

        def native(*args):
            if args[0] == "project":
                return self.project
            if args[1] == "runs":
                if "--active" in args:
                    active_checks.append(args)
                    return []
                return self.runs
            if args[1] == "get":
                return self.card
            if args[2] == "list":
                return self.comments
            self.assertEqual(args[2], "add")
            self.assertEqual(len(active_checks), 1)
            keys.append(args[args.index("--idempotency-key") + 1])
            self.comments.append(dict(self.note, id="new", parent_id=ids["c"],
                                      author_id="publisher", content=args[-1], created_at="2"))
            return {"id": "new"}

        with patch("review_return.read", native), patch("sys.stdout", io.StringIO()) as output, patch(
                "review_return.trace", wraps=trace) as traced, patch(
                "sys.argv", ["tool", ids["i"], ids["c"], ids["o"], "--recover"]):
            import json
            main()
            self.assertEqual(traced.call_count, 1)
            main()
            self.assertEqual(traced.call_count, 2)
            first, _, second = output.getvalue().splitlines()
            self.assertEqual(json.loads(first)["state"], "missing")
            self.assertEqual(json.loads(second)["state"], "reconcile")
            self.assertIn("new", json.loads(second)["trace"]["triggers"])
        self.assertEqual(len(keys), 1)
        body = self.comments[-1]["content"]
        self.assertNotIn(".py", body)
        self.assertIn("原登记号", body)
        self.assertIn("结果不明先对账", body)
        self.assertIn("不得重听、录制、领额、代签或另行派工", body)

    def test_original_omp_assignment_and_recovered_return(self):
        import json
        from unittest.mock import patch
        from review_return import OMP

        facts = dict(unit_id="slot", artifact_version="v1", registration_id="reg",
                     audio_scope={"version": 1})
        prefix = "receipt\nFANREN-ADR005\n"
        self.note.update(author_id=OMP, content=prefix + json.dumps(dict(
            facts, kind="verification", execution_comment_id="exec")))
        self.review.update(agent_id=OMP)
        request = dict(self.note, id="p", created_at="0", author_id="o", source_task_id="maker",
                       parent_id="original", content=f"[@review](mention://agent/{OMP}) exec")
        execution = dict(request, id="exec", content=prefix + json.dumps(dict(
            facts, kind="execution", execution_run_id="maker")))
        self.comments.extend([request, execution])
        self.assertEqual(self.state(), "missing")
        for row, field, value in [(request, "content", "exec"), (execution, "source_task_id", "other"),
                                  (execution, "content", execution["content"].replace("v1", "v2"))]:
            with patch.dict(row, {field: value}):
                self.assertEqual(self.state(), "hold")
        self.comments.append(dict(request, id="repair", author_id="publisher", parent_id="c", created_at="2",
                                  content="[@owner](mention://agent/o)"))
        self.assertEqual(self.state(), "reconcile")
        self.runs.append(dict(self.review, id="new", agent_id="o", trigger_comment_id="repair"))
        self.assertEqual(self.state(), "reconcile")
        self.comments.append(dict(self.note, id="ack", parent_id="repair", created_at="3",
                                  author_id="o", source_task_id="new"))
        self.assertEqual(self.state(), "read_back")
