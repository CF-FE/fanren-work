"""Offline fixture of a released checkout, including ignored host metadata."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from export_fanren_release import READER, export, git
import fanren_skill_read as reader


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.root = base / "checkout"
        cls.root.mkdir()
        source = Path(__file__).resolve().parents[2]
        paths = [READER, *("skills/" + name for name in reader.PINS)]
        for raw in git(source, "ls-tree", "-rz", "HEAD", "--", *paths).split(b"\0"):
            if raw:
                meta, name = raw.decode().split("\t", 1)
                path = cls.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(git(source, "cat-file", "blob", meta.split()[-1]))
        (cls.root / ".gitignore").write_text(".DS_Store\n")
        git(cls.root, "init", "-q")
        git(cls.root, "remote", "add", "origin", reader.REMOTE)
        git(cls.root, "add", "-f", "--", *paths)
        git(cls.root, "-c", "user.name=fixture", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        cls.rev = git(cls.root, "rev-parse", "HEAD").decode().strip()
        cls.binding = base / "binding.json"
        cls.policy = reader.release_evidence(cls.root, cls.rev)
        cls.policy.pop("excerpts")
        cls.policy["reader"] = dict(path=READER, sha256=sha256((cls.root / READER).read_bytes()).hexdigest())
        cls.binding.write_text(json.dumps(cls.policy))
        cls.package = cls.root / "skills/fanren-visual"

    def test_ignored_metadata_omitted_only_at_export(self):
        baseline = export(self.root, self.binding)
        extra = self.package / ".DS_Store"
        self.addCleanup(extra.unlink)
        extra.write_bytes(b"host")
        self.assertEqual(export(self.root, self.binding), baseline)
        self.assertEqual(json.loads(baseline)["revision"], self.rev)
        with self.assertRaisesRegex(ValueError, "pinned tree"):
            reader.verified(self.package, "fanren-visual")

    def test_untracked_script(self):
        script = self.package / "extra.py"
        script.write_bytes(b"")
        self.addCleanup(script.unlink)
        with self.assertRaisesRegex(ValueError, "untracked"):
            export(self.root, self.binding)

    def test_changed_or_redirected_file(self):
        path = self.package / "SKILL.md"
        original = path.read_bytes()
        try:
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                export(self.root, self.binding)
            path.unlink()
            path.symlink_to(self.binding)
            with self.assertRaisesRegex(ValueError, "differs"):
                export(self.root, self.binding)
        finally:
            path.unlink(missing_ok=True)
            path.write_bytes(original)

    def test_reader_pin_and_revision(self):
        for change in [{"revision": "0"*40}, {"reader": dict(path=READER, sha256="0"*64)}]:
            policy = self.binding.with_name("other.json")
            policy.write_text(json.dumps({**self.policy, **change}))
            with self.assertRaises(ValueError):
                export(self.root, policy)
