import ast
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import review_copy


class ReviewCopy(unittest.TestCase):
    def test_read_only(self):
        tree = ast.parse(review_copy.build())
        names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
        self.assertEqual(names, {"digest", "required_text", "exact_file", "record_file", "art_asset"})
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "review"
            subprocess.run([sys.executable, "-B", review_copy.__file__, str(dest)], check=True,
                           capture_output=True)
            self.assertEqual({p.name for p in dest.iterdir()}, {"review.md", "cover.py"})
            self.assertIn("画面品质", (dest / "review.md").read_text())
            for verb in ["illustration", "render", "submit"]:
                run = subprocess.run([sys.executable, "-B", str(dest / "cover.py"), verb],
                                     text=True, capture_output=True)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("invalid choice", run.stderr)
