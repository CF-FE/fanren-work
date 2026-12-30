"""Local MCP and immutable copy tests, without GitHub, SSH or an active Run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import fanren_skill_read as reader


EXPECTED_TOOLS = {
    "fanren-subtitle": ["scripts/check_srt.py", "scripts/locate.py", "scripts/timeline.py"],
    "fanren-assembly": ["scripts/playback.py"],
}


class SourcePins(unittest.TestCase):
    def test_release_evidence(self):
        root = Path(__file__).resolve().parents[2]
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in reader.PINS:
            shutil.copytree(root / reader.source_path(name), tmp / reader.source_path(name),
                            ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
        evidence = reader.release_evidence(tmp, "a" * 40)
        self.assertEqual(set(evidence["excerpts"]), set(reader.PINS))
        for name, spec in evidence["packages"].items():
            self.assertEqual(spec["tree"], reader.PINS[name])
            self.assertEqual(spec["files"], EXPECTED_TOOLS.get(name, []))
            for agent, grants in evidence["roles"].items():
                self.assertEqual(grants[name], "full" if name in reader.PACKAGES[agent] else "review")
        with self.assertRaises(ValueError):
            reader.package_access("unknown", "fanren-visual")

    def test_pinned_packages(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(reader.REMOTE, "git@github.com:CF-FE/fanren-work.git")
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in reader.PINS:
            with self.subTest(skill=name):
                # Mirror a clean checkout. The deployed reader still rejects any unpinned file.
                src = shutil.copytree(root / reader.source_path(name), tmp / name, symlinks=True,
                                      ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
                original = reader.verified(src, name)
                files = reader.review_files(name, original)
                self.assertEqual(set(files) - {"SKILL.md"},
                                 set(EXPECTED_TOOLS.get(name, [])))
                review = files["SKILL.md"].decode()
                for section in reader.SECTIONS[name]:
                    self.assertIn(section, review)
                if name == "fanren-visual":
                    self.assertIn("画面品质", review)
                    self.assertIn("公子已明确否定的版本不得采用", review)
                    self.assertNotIn("cover.py render", review)
                    self.assertNotIn("visual_ai.py submit", review)
                if name == "fanren-audio":
                    self.assertIn("station.py verify", review)
                    self.assertIn("同角跨场连听", review)
                    self.assertIn("纯转写只供核词", review)
                    self.assertIn("识别、定位、漏答", review)
                    self.assertNotIn("station.py deliver", review)
                    self.assertNotIn("station.py produce", review)
                for path in EXPECTED_TOOLS.get(name, []):
                    self.assertEqual(files[path], original[path])


class SkillRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.cache = self.base / ("a" * 40)
        self.cache.mkdir()
        self.name = "fanren-assembly"
        self.run_dir = self.base / "multica_workspaces/cloud-work-bb5c5700b1af/clou-282-1234567890ab/worktree"
        self.run_dir.mkdir(parents=True)
        self.task = "12345678-0000-0000-0000-1234567890ab"
        self.issue = "12345678-0000-0000-0000-1234567890cd"
        self.owner = dict(workspace_id=reader.WORKSPACE, task_id=self.task)
        self.meta = dict(managed_by="multica-daemon-managed-env", workspace_id=reader.WORKSPACE,
                         issue_id=self.issue)
        self.card = dict(id=self.issue, workspace_id=reader.WORKSPACE, project_id=reader.PROJECT)
        self.run = dict(id=self.task, status="running", issue_id=self.issue, workspace_id=reader.WORKSPACE)
        self.enterContext(patch.object(reader, "REV", self.cache.name))
        self.enterContext(patch.object(reader, "CACHE", self.cache))
        self.enterContext(patch.dict(reader.PINS))
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.enterContext(patch.object(Path, "cwd", return_value=self.run_dir))
        self.enterContext(patch.dict(os.environ, MULTICA_TASK_ID=self.task, MULTICA_WORKSPACE_ID=reader.WORKSPACE))
        self.enterContext(patch.object(reader, "native", side_effect=self.native))
        self.bind(reader.OUTPUT_AGENT)
        for name in reader.PINS:
            text = ["# Production", "private production method", *reader.EXAMPLES.get(name, ())]
            for title in reader.SECTIONS[name]:
                text.extend(("## " + title, "review steps"))
            files = {"SKILL.md": ("\n".join(text) + "\n").encode(), "scripts/test.py": b"raise Exception"}
            for path in EXPECTED_TOOLS.get(name, []):
                files[path] = b"# read only"
            reader.materialize(self.cache / name, files)
            reader.PINS[name] = hashlib.sha256(b"".join(k.encode() + b"\0" + hashlib.sha256(v).digest()
                                             for k, v in sorted(files.items()))).hexdigest()
            if name == self.name:
                self.files = files

    def bind(self, agent):
        os.environ["MULTICA_AGENT_ID"] = agent
        self.run["agent_id"] = self.meta["agent_id"] = agent
        (self.run_dir.parent / ".task_owner").write_text(json.dumps(self.owner))
        (self.run_dir.parent / ".managed_env.json").write_text(json.dumps(self.meta))

    def native(self, *args):
        if args == ("get", self.issue):
            return self.card
        self.assertEqual(args, ("runs", self.issue, "--active"))
        return [self.run]

    def call(self, **params):
        return reader.answer({"method": "tools/call",
                              "params": {"name": "read_fanren_skill", "arguments": params}})

    def test_all_four_roles_and_dual_output_assignment(self):
        for agent in reader.PACKAGES:
            self.bind(agent)
            for name in reader.PINS:
                with self.subTest(agent=agent, skill=name):
                    r = json.loads(self.call(skill=name)["content"][0]["text"])
                    self.assertEqual(r["commit"], reader.REV)
                    self.assertEqual(r["repository"], "CF-FE/fanren-work")
                    self.assertEqual(r["source"], "skills/" + name)
                    full = ((agent == reader.AUDIO_AGENT and name == "fanren-audio")
                            or (agent == reader.OUTPUT_AGENT and name in ("fanren-subtitle", "fanren-assembly")))
                    self.assertEqual(r["access"], "full" if full else "review")
                    self.assertEqual("scripts/test.py" in r["sha256"], full)
                    if not full:
                        expected = {"SKILL.md"}
                        expected.update(EXPECTED_TOOLS.get(name, []))
                        self.assertEqual(set(r["sha256"]), expected)
                        text = (self.run_dir / r["directory"] / "SKILL.md").read_text(encoding="utf-8")
                        self.assertIn("review steps", text)
                        self.assertNotIn("private production method", text)
                        if name == "fanren-audio":
                            self.assertIn("review_listen.py", text)
                            self.assertIn("station.py verify", text)

    def test_missing_or_false_identity_never_materializes(self):
        for key in ("MULTICA_AGENT_ID", "MULTICA_TASK_ID", "MULTICA_WORKSPACE_ID"):
            with patch.dict(os.environ):
                del os.environ[key]
                self.assertTrue(self.call(skill=self.name)["isError"])
        for agent in (reader.AUDIO_AGENT, reader.REVIEW_LEAD):
            with patch.dict(os.environ, MULTICA_AGENT_ID=agent):
                self.assertTrue(self.call(skill=self.name)["isError"])
        with patch.dict(os.environ, MULTICA_TASK_ID="ffffffff-0000-0000-0000-1234567890ab"):
            self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_foreign_inactive_or_unavailable_native_run(self):
        for row, keys in ((self.card, self.card.keys()), (self.run, [*self.run, "work_dir"])):
            for key in list(keys):
                with patch.dict(row, {key: "other"}):
                    self.assertTrue(self.call(skill=self.name)["isError"])
        with patch.object(reader, "native", side_effect=OSError("offline")):
            self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_wrong_revision_or_modified_full_package_cannot_yield_review(self):
        self.bind(reader.REVIEW_LEAD)
        with patch.object(reader, "REV", "b" * 40):
            self.assertTrue(self.call(skill=self.name)["isError"])
        (self.cache / self.name / "scripts/test.py").write_bytes(b"changed")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_squad_workdir_and_out_of_scope_siblings(self):
        directory = self.run_dir.with_name("workdir")
        directory.mkdir()
        with patch.object(Path, "cwd", return_value=directory):
            result = self.call(skill=self.name)
            relative = json.loads(result["content"][0]["text"])["directory"]
            path = directory / relative
            self.assertEqual((path / "SKILL.md").read_bytes(), self.files["SKILL.md"])
            with patch.dict(os.environ, {"MULTICA_TASK_ID": "wrong-000000000000"}):
                self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(relative, "fanren-skills/" + self.name + "-full-" + reader.REV[:12])
        worker = self.call(skill=self.name)
        self.assertEqual(relative, json.loads(worker["content"][0]["text"])["directory"])
        for bad in (directory.parent, directory / "nested", directory.with_name("workdir2"),
                    self.base / "AppData/Local/MulticaReview/runs" / directory.relative_to(
                        self.base / "multica_workspaces")):
            with patch.object(Path, "cwd", return_value=bad):
                self.assertTrue(self.call(skill=self.name)["isError"])

    def test_leader_resume_requires_same_issue_agent_and_workspace(self):
        directory = self.run_dir.with_name("workdir")
        (directory / ".multica").mkdir(parents=True)
        agent = "ebe008e0-c3bf-455a-856c-453dcd34d0bd"
        ws = "e25be43b-82b6-419d-9085-bb5c5700b1af"
        owner = dict(workspace_id=ws, task_id="12345678-0000-0000-0000-1234567890ab")
        meta = dict(managed_by="multica-daemon-managed-env", workspace_id=ws, agent_id=agent, issue_id=self.issue)
        context = dict(managed_by="multica-daemon-task", agent_id=agent, issue_id=self.issue)
        files = [(directory.parent / ".task_owner", owner),
                 (directory.parent / ".managed_env.json", meta),
                 (directory / ".multica/daemon_task_context.json", context)]
        self.run["agent_id"] = agent
        self.run["id"] = "12345678-0000-0000-0000-ffffffffffff"
        for path, item in files:
            path.write_text(json.dumps(item))
        with patch.object(Path, "cwd", return_value=directory), patch.dict(os.environ, {
            "MULTICA_TASK_ID":"12345678-0000-0000-0000-ffffffffffff",
            "MULTICA_AGENT_ID":agent, "MULTICA_WORKSPACE_ID":ws}):
            self.assertEqual(reader.run_directory(), (directory, agent))
            for path, item in files:
                for key in item:
                    path.write_text(json.dumps({**item, key: "other"}))
                    self.assertTrue(self.call(skill=self.name)["isError"])
                    path.write_text(json.dumps(item))
            with patch.dict(os.environ, {"MULTICA_WORKSPACE_ID": "other"}):
                self.assertTrue(self.call(skill=self.name)["isError"])

    def test_immutable_copy_and_changed_file(self):
        receipt = self.call(skill=self.name)
        directory = self.run_dir / json.loads(receipt["content"][0]["text"])["directory"]
        self.assertEqual(self.call(skill=self.name), receipt)
        self.assertEqual((directory / "scripts/test.py").read_bytes(), self.files["scripts/test.py"])
        (directory / "SKILL.md").write_bytes(b"changed")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual((directory / "SKILL.md").read_bytes(), b"changed")

    def test_existing_directory_is_not_taken_over(self):
        dest = self.run_dir / "fanren-skills"
        dest.mkdir()
        (dest / "user.txt").write_bytes(b"untouched")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(dest.iterdir()), [dest / "user.txt"])

    def test_no_other_scope_or_corrupt_cache(self):
        for params in ({"skill": "../other"}, {"skill": self.name, "ref": "main"},
                       {"skill": self.name, "command": "push"}):
            self.assertTrue(self.call(**params)["isError"])
        for key in ("MULTICA_AGENT_ID", "MULTICA_TASK_ID"):
            with patch.dict(os.environ, {key: "wrong"}):
                self.assertTrue(self.call(skill=self.name)["isError"])
        (self.cache / self.name / "extra").write_bytes(b"extra")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_recovered_crlf_copy_is_not_used_or_rewritten(self):
        prior = self.run_dir / (self.name + "-" + reader.REV[:12])
        reader.materialize(prior, {"SKILL.md": b"old\r\n"})
        receipt = self.call(skill=self.name)
        copy = self.run_dir / json.loads(receipt["content"][0]["text"])["directory"]
        self.assertEqual((prior / "SKILL.md").read_bytes(), b"old\r\n")
        self.assertEqual((copy / "SKILL.md").read_bytes(), self.files["SKILL.md"])
        self.assertEqual((copy.parent / ".gitignore").read_bytes(), b"*\n")

    def test_stdio_public_interface(self):
        messages = [{"id":1, "method":"initialize", "params":{"protocolVersion":"2025-03-26"}},
                    {"method":"notifications/initialized"}, {"id":2, "method":"tools/list"}]
        r = subprocess.run([sys.executable, "-IBS", reader.__file__], check=True,
                           input="".join(json.dumps(m)+"\n" for m in messages),
                           text=True, capture_output=True)
        init, listing = map(json.loads, r.stdout.splitlines())
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(listing["result"]["tools"], [reader.TOOL])


if __name__ == "__main__":
    unittest.main()
