import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/qwen-tts-skill/scripts"))
from audio_return import inspect_return


class ReturnTest(unittest.TestCase):
    def setUp(self):
        self.card = dict(id="i", workspace_id="w")
        self.comments = [dict(id="t", issue_id="i", author_id="source",
                              type="comment", revision=1)]
        self.run = dict(id="r", workspace_id="w", issue_id="i", agent_id="a",
                        trigger_comment_id="t", status="running")

    def state(self, *tasks):
        return inspect_return(self.card, self.comments, tasks, "t", "a", "r")["state"]

    def test_current_and_other(self):
        self.assertEqual(self.state(self.run), "continue_here")
        self.assertEqual(self.state(dict(self.run,id="other")), "in_flight")

    def test_unknown_or_completed(self):
        self.assertEqual(self.state(), "reconcile")
        self.assertEqual(self.state(dict(self.run,status="completed")), "reconcile")
        self.assertEqual(self.state(self.run,self.run), "reconcile")

    def test_supplement(self):
        self.assertEqual(self.state(dict(self.run,trigger_comment_id="other",
                                         delivered_comment_ids=["t"])), "continue_here")

    def test_foreign(self):
        for field in ["issue_id","workspace_id","agent_id","trigger_comment_id"]:
            self.assertEqual(self.state(dict(self.run,**{field:"other"})), "reconcile")

    def test_readback(self):
        reply = dict(issue_id="i",id="c",author_type="agent",author_id="a",parent_id="other")
        self.comments.append(reply)
        self.assertEqual(self.state(self.run), "continue_here")
        reply["parent_id"]="t"
        self.assertEqual(self.state(self.run), "read_back")

    def test_edited(self):
        self.comments[0]["revision"]=2
        with self.assertRaises(ValueError):
            self.state(self.run)
