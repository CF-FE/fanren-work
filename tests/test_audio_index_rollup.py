import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from unittest import TestCase
from tempfile import TemporaryDirectory

path = (
    Path(__file__).resolve().parents[1]
    / "skills/qwen-tts-skill/scripts/audio_index_rollup.py"
)
spec = spec_from_file_location("audio_index_rollup", path)
rollup = module_from_spec(spec)
spec.loader.exec_module(rollup)


class AudioIndexRollup(TestCase):
    def setUp(self):
        self.issue = {"id": "abc", "title": "11-08｜示例", "assignee_id": "owner"}
        self.first, self.second = ("0" * 35 + "1", "0" * 35 + "2")
        self.index = {
            "schema": "clou101.audio-index.v1",
            "issue_id": "abc",
            "episode": "11-08",
            "pieces": [
                {"source_slot": {"id": "P002"}, "sha256": "1" * 64, "frames": 20}
            ],
            "unresolved": [{"source_slot": "P005"}],
        }
        self.receipt = dict(
            id=self.second,
            issue_id="abc",
            author_type="agent",
            author_id="owner",
            source_task_id="run",
            revision=1,
            created_at="2026-12-10T02:00:00Z",
        )
        self.old = (
            "| ledger-snapshot | 摘要 | 完成 |  |  | 11-06 2/3；11-08 0/2。 | "
            "[11-06](https://host/issues/foo#comment-old) · [11-08](https://host/issues/abc#comment-"
            + self.first
            + ") |"
        )
        self.prev = {
            self.first: dict(issue_id="abc", created_at="2026-12-10T01:00:00Z")
        }
        self.sign()

    def sign(self):
        self.raw = json.dumps(self.index).encode()
        self.receipt.update(
            content="1/2 " + hashlib.sha256(self.raw).hexdigest(),
            attachments=[
                dict(
                    id="index",
                    issue_id="abc",
                    comment_id=self.second,
                    size_bytes=len(self.raw),
                )
            ],
        )

    def update(self, row):
        return rollup.update_row(
            row, self.issue, self.receipt, self.prev, self.raw, "index"
        )

    def test_warm_session_uses_active_task_and_ignores_stale_cold_id(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "turn.json"
            env = {"MULTICA_TASK_ENV_FILE": str(path), "MULTICA_TASK_ID": "old"}
            path.write_text(
                json.dumps({"active": True, "env": {"MULTICA_TASK_ID": "live"}})
            )
            self.assertEqual(rollup.current_run(env), "live")
            path.write_text(json.dumps({"active": False}))
            self.assertIsNone(rollup.current_run(env))

    def test_only_accepted_slots_and_replay(self):
        _, new, n = self.update(self.old)
        self.assertEqual(n, "1/2")
        self.assertIn("本行合计 3/5", new)
        self.assertIn("11-06 2/3", new)
        self.assertIn("abc#comment-" + self.second, new)
        self.assertEqual(self.update(new), (new, new, n))

    def test_stale_or_wrong_source_cannot_replace_progress(self):
        self.prev[self.first]["created_at"] = "2026-12-11T01:00:00Z"
        with self.assertRaisesRegex(ValueError, "stale"):
            self.update(self.old)
        self.receipt["author_id"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "owner"):
            self.update(self.old)

    def test_unknown_or_conflicting_evidence_cannot_increment(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.update(self.old.replace("issues/abc", "issues/else"))
        self.raw += b" "
        with self.assertRaisesRegex(ValueError, "bytes"):
            self.update(self.old)
        self.index["unresolved"][0]["source_slot"] = "P002"
        self.sign()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.update(self.old)
