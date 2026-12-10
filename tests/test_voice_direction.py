import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

script = (
    Path(__file__).resolve().parents[1]
    / "skills/qwen-tts-skill/scripts/voice_direction.py"
)
spec = importlib.util.spec_from_file_location("voice_direction", script)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


class DirectionTests(unittest.TestCase):
    def setUp(self):
        self.turn = {
            "id": "a1",
            "character_id": "A",
            "text": "谁在门外？",
            "emotion_key": "neutral",
            "scene_intent": "门内问话",
        }

    def test_one_voice_two_scenes(self):
        first = v.prepare_turn(self.turn, "沉声", None, "收全")
        other = v.prepare_turn(self.turn, "喝问", "短顿", "收全")
        self.assertEqual(first, v.prepare_turn(self.turn, "沉声", None, "收全"))
        self.assertNotEqual(
            first["performance"]["instruct"], other["performance"]["instruct"]
        )
        self.assertEqual({k: other[k] for k in self.turn}, self.turn)
        self.assertEqual(
            other["performance"]["source_text_sha256"],
            hashlib.sha256(self.turn["text"].encode()).hexdigest(),
        )

    def test_bound_drafts(self):
        entry = {
            "id": "e",
            "canonical_id": "A",
            "annotation_span_id": "span",
            "text_sha256": "a" * 64,
            "dialogue_turn_id": "t",
            "scene_intent": "问话",
        }
        result = v.prepare_turn(entry, None, None, "收全")
        self.assertEqual(result, dict(entry, scene_intent="问话\n收尾：收全"))
        self.assertEqual(result, v.prepare_turn(result, None, None, "收全"))
        for bad in [
            dict(self.turn, character_id="NARRATOR"),
            dict(self.turn, performance={}),
            dict(self.turn, annotation_span_id="child"),
        ]:
            with self.assertRaises(ValueError):
                v.prepare_turn(bad, "沉声", None, None)

    def test_preview_effective_not_only_requested(self):
        draft = v.prepare_turn(self.turn, "沉声", None, None)
        req = dict(
            id="a1",
            canonical_id="A",
            text=self.turn["text"],
            performance=draft["performance"],
            voice={"mode": "preset"},
            instruct="成熟。门内问话。力度：沉声",
        )
        plan = {"segments": [req]}
        self.assertEqual(
            v.preview(plan, "a1", draft, {"base_instruct": "成熟"})["stage"], "plan"
        )
        for changes in [
            dict(instruct="只有场景"),
            dict(voice={"mode": "clone"}),
            dict(canonical_id="B"),
        ]:
            with self.assertRaises(ValueError):
                v.preview({"segments": [dict(req, **changes)]}, "a1", draft)

    def test_readback_and_counterexamples(self):
        raw = b"fixture raw"
        processed = b"fixture processed"
        req = {
            "id": "a1",
            "canonical_id": "A",
            "voice": {"mode": "preset"},
            "text": self.turn["text"],
            "source_text_sha256": hashlib.sha256(
                self.turn["text"].encode()
            ).hexdigest(),
            "instruct": "沉声",
        }
        settings = {
            "instruct": "沉声",
            "mode": "preset",
            "speaker": "speaker-A",
            "language": "Chinese",
            "revision": "test",
            "model_sha256": "fixture",
            "generation": {"seed": 1},
        }
        backend = {"backend": "qwen", "settings": settings}
        payload = {
            "request": {k: value for k, value in req.items() if k != "id"},
            "backend": backend,
        }
        key = v.digest(payload)
        plan = {"resolved_requests": [req], "keys": [key]}
        meta = {
            "key": key,
            "payload": payload,
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "audio_sha256": hashlib.sha256(processed).hexdigest(),
            "generation": {
                "backend": "qwen",
                "mock": False,
                "speech": True,
                "instruction_applied": True,
                "model_sha256": "fixture",
                "generation_seed": 1,
            },
        }
        manifest = {
            "run_id": "local-fixture",
            "plan_hash": v.digest(plan),
            "completed": [
                {
                    "id": "a1",
                    "canonical_id": "A",
                    "cache_key": key,
                    "cache_hit": True,
                    "audio_sha256": meta["audio_sha256"],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / key
            entry.mkdir()
            for name, data in [("plan", plan), ("manifest", manifest)]:
                (root / (name + ".json")).write_text(json.dumps(data))
            (entry / "raw.wav").write_bytes(raw)
            (entry / "processed.wav").write_bytes(processed)
            (entry / "cache.json").write_text(json.dumps(meta))
            actual = v.receipt(root, root, "a1")
            self.assertEqual((actual["instruct"], actual["cache_hit"]), ("沉声", True))
            for changes in [
                {"mock": True},
                {"generation_seed": 2},
                {"instruction_applied": False},
            ]:
                bad = copy.deepcopy(meta)
                bad["generation"].update(changes)
                (entry / "cache.json").write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    v.receipt(root, root, "a1")
            (entry / "cache.json").write_text(json.dumps(meta))
            (entry / "raw.wav").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                v.receipt(root, root, "a1")
