"""Check the minimal scope fields returned by the live cover.produce resolver."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[3] / "workflow-by-multica/authorization"), *sys.path]):
    import guard_writer as guard


class CoverApproval(unittest.TestCase):
    def test_native_scope(self):
        action = "cover.produce"
        project, answer, review = [str(uuid4()) for _ in range(3)]
        subject = dict(operation_id="test", resource="sample", version="1")
        execution = guard.operation(action, subject, project)
        scope = "native_" + answer.replace("-", "")
        rule = dict(id=scope, decision_id=scope, action=action, review_ref=dict(id=review),
                    executions=[execution])
        actor = dict(project=project, issue="test", workspace="test")
        def run():
            return guard.run_attested(action, subject, lambda *args: args, context=(actor, "", [rule]))
        with patch.object(guard, "authorize", return_value=("", None, {})) as auth, patch.object(
                guard, "request", return_value=dict(execution=execution, status="writer_returned")):
            self.assertEqual(run(), (execution, answer, review))
            for change in (dict(authorization_source=str(uuid4())), dict(decision_id="other"),
                           dict(id="bad", decision_id="bad"), dict(review_ref=None)):
                with patch.dict(rule, change), self.assertRaises(PermissionError):
                    run()
            auth.assert_called_once()
