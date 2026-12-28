"""Only in-memory attempts and a temporary work directory. No synthesis."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import qa_client as q


class Resume(unittest.TestCase):
    def test_single_pending_row(self):
        with tempfile.TemporaryDirectory() as t, sqlite3.connect(":memory:") as db:
            work=Path(t).resolve()/"work"
            work.mkdir()
            op,old,now=[str(uuid4()) for _ in range(3)]
            req=dict(operation=op)
            item=dict(direction="a",action="b")
            binding=dict(scope={},request=req,**item)
            prior,job=str(uuid4()),str(uuid4())
            raw=json.dumps(dict(binding,run=prior,job=job))
            rec=dict(operation=op,run=old,prior_run=prior,job=job,binding=hashlib.sha256(raw.encode()).hexdigest())
            db.execute("CREATE TABLE attempts(slot,operation,binding,wav,receipt)")
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(op,raw))
            db.commit()
            q.pending(db,rec,binding)
            for key,value in [("slot",1),("operation","other"),("binding",raw+" "),("wav","w"),("receipt","r")]:
                with self.assertRaises(PermissionError):
                    with db:
                        db.execute("UPDATE attempts SET "+key+"=?",(value,))
                        q.pending(db,rec,binding)
            with patch.multiple(q,create=True,HOME=Path(t).resolve(),SCOPE={},ITEMS=[item],continuation=lambda *_:rec,current=lambda:None), \
                    patch.dict(os.environ,MULTICA_TASK_ID=now),patch.object(q,"bridge",side_effect=ConnectionError) as call:
                marker=work/"resume.run"
                marker.write_text(json.dumps(old))
                with self.assertRaises(PermissionError):
                    q.transact(db,req,0,False)
                marker.write_text(json.dumps(now))
                with self.assertRaises(ConnectionError):
                    q.transact(db,req,0,False)
                with self.assertRaises(FileExistsError):
                    q.transact(db,req,0,False)
                call.assert_called_once_with("preflight",binding)
                q.pending(db,rec,binding)

    def test_bound_completion_and_receipt(self):
        import time
        with tempfile.TemporaryDirectory() as t, sqlite3.connect(":memory:") as db:
            w=Path(t).resolve()/"work"
            w.mkdir()
            op,claim,prior,current,job,monitor=[str(uuid4()) for _ in range(6)]
            item=dict(direction="a",action="b")
            req=dict(operation=op)
            base=dict(scope={"agent":"test"},request=req,**item)
            stamped=dict(job=job,supervisor=monitor,subject_sha256="a"*64,expires=int(time.time())+500)
            raw=json.dumps(dict(base,run=prior,**stamped))
            rec=dict(operation=op,run=claim,prior_run=prior,job=job,binding=hashlib.sha256(raw.encode()).hexdigest())
            db.execute("CREATE TABLE attempts(slot,operation,binding,wav,receipt)")
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(op,raw))
            db.commit()
            def bridge(mode,b):
                if mode=="preflight":
                    self.assertEqual(b,base)
                    return dict(authorized=True,supervised=True,licensed=True,independent_pass=True,
                                active=True,pending=False,execution=op,remaining=1,run=current,**stamped)
                self.assertEqual(b,dict(base,run=current,**stamped))
                return dict(state="writer_returned",pending=False,supervisor_final=True,processes_after=0,
                            used=True,calls=1,receipt_ref="ref",wav_sha256="f"*64)
            with patch.multiple(q,create=True,HOME=w.parent,SCOPE={"agent":"test"},ITEMS=[item],
                                DEADLINE=stamped["expires"],continuation=lambda *_:rec,current=lambda:None), \
                 patch.dict(os.environ,MULTICA_TASK_ID=current),patch.object(q,"bridge",side_effect=bridge) as calls:
                (w/"resume.run").write_text(json.dumps(current))
                for bad in (claim,prior):
                    (w/"resume.dispatch").write_text(bad)
                    with self.assertRaises(PermissionError):
                        q.resumed(raw,rec)
                    (w/"resume.dispatch").unlink()
                q.transact(db,req,0,False)
                self.assertEqual(db.execute("SELECT binding,wav,receipt FROM attempts").fetchone(),(raw,"f"*64,"ref"))
                q.transact(db,req,0,True)
                with self.assertRaises(PermissionError):
                    q.transact(db,req,0,False)
                self.assertEqual([x.args[0] for x in calls.call_args_list],["preflight","dispatch","receipt"])
