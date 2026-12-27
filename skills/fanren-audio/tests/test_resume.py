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
            raw=json.dumps(binding)
            rec=dict(operation=op,run=old,binding=hashlib.sha256(raw.encode()).hexdigest())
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
