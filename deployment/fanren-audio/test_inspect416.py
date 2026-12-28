"""Actual Guard protocol/decision code with isolated native rows; no service or DB."""
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parents[2]/"workflow-by-multica/authorization")]
import authority as guard
from guard_writer import operation
p=guard.p


def uid():
    return str(uuid4())


def fixture(action):
    actor={k:uid() for k in ("workspace","project","issue","agent")}
    source,question,approver,reviewer,run=uid(),uid(),uid(),uid(),uid()
    scope="native_"+source.replace("-","")
    subject=dict(resource="QA101",operation_id="fixture",version="a"*64)
    op=operation(action,subject,actor["project"])
    content="/note\n\nQUALIFICATION-REVIEW/1 "+"d"*64
    ref=dict(id=uid(),revision=1,sha=p.digest(content.encode()))
    start="2026-12-26T00:00:00Z"
    now="2026-12-27T00:00:00Z"
    cfg=dict(actor,action=action,id=scope,decision_id=scope,adapter="external_effect",level=2,
             policy="e"*64,purpose="fixture",candidate=p.digest(p.encode([op])),auto_bound=True,
             authorizers=[actor["agent"],reviewer,approver],approver=approver,reviewer=reviewer,
             approved_at=start,review_digest="d"*64,question=question,authorization_source=source,
             answer_revision=1,question_revision=1,valid_from=start,valid_until="2027-01-01T00:00:00Z",
             independent=True,references=["review"],asset=None,subjects=[subject],executions=[op],
             max_uses=1,anchors={question:["agent",actor["agent"],"f"*64],source:["member",approver,"b"*64]})
    actor.update(task=uid(),visibility="workspace",user=uid(),membership_generation="a"*64)
    note=dict(ref,author_id=reviewer,author_type="agent",source_task_id=run,content=content,
              created_at=now,deleted_at=None,run=dict(id=run,status="completed",agent_id=reviewer,
              issue_id=actor["issue"],workspace_id=actor["workspace"],started_at=start,completed_at=now))
    origin=dict(config=cfg,scope=scope,epoch=uid(),baseline_sha256="a"*64,roots=1,rows=2,
                changes=0,challenge=uid(),started=start,intact=True)
    data=dict(origin=origin,actor=actor,remaining=1,signals=[],notes=[],intact=True,
              anchors=sorted([k,v[0],v[1],1,None,v[2]] for k,v in cfg["anchors"].items()),
              proof=dict(valid=True,source_id=source,logical_id=scope,source_revision=1,authority="multica"))
    return dict(cfg,review_ref=ref),dict(data=data,at=now,stamp="a"*64),note


class Inspect(unittest.TestCase):
    def test_matrix(self):
        for action in ("recording.claim","recording.produce","recording.rework"):
            self.matrix(action)

    def matrix(self,action):
        cfg,record,note=fixture(action)
        d=record["data"]
        op=cfg["executions"][0]
        request=dict(mode="inspect",scope=cfg["id"],task=d["actor"]["task"])
        def query(args):
            if len(args)==3:
                return [cfg]
            if len(args)==4:
                if not args[3] and d["notes"]:
                    self.fail("unexpected notes")
                return record
            if len(args)==8:
                return dict(execution=op,secret=None if args[-1] else uid(),remaining=int(not args[-1]))
            if len(args)==6 and args[-1]=="report":
                return dict(execution=op,status="writer_returned")
            self.fail("unexpected operation")
        def call(**kw):
            return guard.authorize(dict(request,**kw),"offline")
        def inspect(label,*reasons):
            reply=call()
            self.assertEqual(reply["result"],"blocked")
            self.assertEqual(reply["reasons"],sorted(["diagnostic_only",*reasons]))
            self.assertIsNone(reply["ticket"])
            print(action,label,reply["result"],reply["reasons"],reply["remaining"],reply["signals"])
            return reply
        with patch.object(guard.native,"allowed",return_value=True),patch.object(guard.native,"query",query):
            v=inspect("eligible")["version"]
            for target in (cfg["authorization_source"],note["id"]):
                with patch.dict(d,signals=[[1,uid(),[target]]]):
                    reasons=["revoked_or_ambiguous"] if target!=note["id"] else []
                    self.assertEqual(inspect("stop",*reasons)["signals"],1)
            with patch.dict(cfg,authorizers=[]),patch.dict(d["origin"]["config"],authorizers=[]):
                inspect("bad adapter input","invalid_evidence_or_clearance")
            with patch.dict(d,proof=None):
                inspect("proof missing","authority_invalid")
            with patch.dict(d["proof"],valid=False):
                inspect("revoked","authority_invalid")
            with patch.dict(record,at=cfg["valid_until"]):
                inspect("expired","outside_period")
            with patch.dict(d,anchors=[]):
                inspect("revision","anchor_changed")
            with patch.dict(d,intact=False):
                inspect("continuity","continuity_gap")
            with patch.dict(d["actor"],membership_generation="b"*64):
                self.assertNotEqual(inspect("generation changed")["version"],v)
            with patch.object(guard.native,"query",return_value=[]):
                self.assertIsNone(call())
            with patch.object(guard.native,"query",side_effect=[[cfg],None]):
                self.assertIsNone(call())
            effect=dict(execution=op,references=dict(review=cfg["review_ref"]))
            with patch.dict(d,notes=[note]):
                prep=call(mode="prepare",ticket=None,version=None,**effect)
                self.assertEqual(prep["result"],"prepared")
            self.assertEqual(inspect("pending")["version"],v)
            with patch.dict(d,notes=[note]):
                conflict=call(mode="consume",ticket=prep["ticket"],version="0"*64,**effect)
                self.assertEqual(conflict["reasons"],["version_changed"])
                done=call(mode="consume",ticket=prep["ticket"],version=prep["version"],**effect)
                self.assertEqual(done["result"],"committed")
            d["remaining"]=0
            self.assertEqual(inspect("committed","quota_exhausted")["version"],v)
            self.assertEqual(call(mode="report",execution=op)["status"],"writer_returned")
            inspect("reported","quota_exhausted")
            with patch.dict(d["proof"],valid=False):
                inspect("spent revoked","authority_invalid","quota_exhausted")


if __name__=="__main__":
    unittest.main(argv=sys.argv[:1])
