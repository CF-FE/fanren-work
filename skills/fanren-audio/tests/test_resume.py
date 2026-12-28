"""An old continuation marker must never enable a fresh dispatch."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import qa_client as q


class NoResume(unittest.TestCase):
    def test_pending_stays_fenced_even_with_legacy_marker(self):
        with tempfile.TemporaryDirectory() as t, sqlite3.connect(":memory:") as db:
            root = Path(t).resolve()
            (root/"inputs").mkdir()
            (root/"inputs/resume.json").write_text("{}")
            req = dict(operation=str(uuid4()))
            db.execute("CREATE TABLE attempts(slot,operation,binding,wav,receipt)")
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(req["operation"],json.dumps(req)))
            db.commit()
            before = db.execute("SELECT * FROM attempts").fetchall()
            with patch.multiple(q,create=True,HOME=root,SCOPE={},ITEMS=[dict(direction="a",action="b")]), patch.object(q,"bridge") as call:
                with self.assertRaises(PermissionError):
                    q.transact(db,req,0,False)
                call.assert_not_called()
                self.assertEqual(before,db.execute("SELECT * FROM attempts").fetchall())
            self.assertFalse(hasattr(q, "resumed"))
