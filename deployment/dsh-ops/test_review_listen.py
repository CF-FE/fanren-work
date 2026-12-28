import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

import review_listen as tool


def clip(frames, value):
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", "PCM"))
        f.writeframes(value.to_bytes(2, "little") * frames)
    return out.getvalue()


class ListenTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root.name)
        self.pairs = []
        for i in range(1, 4):
            data = clip(240*i, i)
            name = f"{i}.wav"
            Path(name).write_bytes(data)
            self.pairs.append((name, tool.sha(data)))

    def test_blind_original_and_sequence(self):
        meta, clips = tool.prepare(self.pairs)
        self.assertEqual([x["frames"] for x in meta], [240, 480, 720])
        self.assertEqual(clips["single"], Path("2.wav").read_bytes())
        with wave.open(io.BytesIO(clips["sequence"])) as w:
            self.assertEqual(w.getnframes(), 1440)
            for i in range(1, 4):
                self.assertEqual(w.readframes(240*i), i.to_bytes(2, "little") * (240*i))
        for mode in clips:
            args = tool.command(Path(mode+".wav"), mode, dict(cli="cli", model="model", projector="projector"))
            self.assertIn("--offline", args)
            self.assertIn("--no-mmproj-offload", args)
            self.assertEqual(args[args.index("-ngl")+1], "0")
            self.assertEqual(args[args.index("--audio")+1], mode+".wav")
            self.assertNotIn("血灵", args[-1])

    def test_single_without_neighbors(self):
        target = self.pairs[1:2]
        _, clips = tool.prepare(target, single_only=True)
        self.assertEqual(clips, {"single": Path("2.wav").read_bytes()})
        for pairs in (self.pairs, [], [("2.wav", "0"*64)]):
            with self.assertRaises(ValueError):
                tool.prepare(pairs, single_only=True)
        with self.assertRaises(ValueError):
            tool.prepare(target, voice_only=True, single_only=True)

    def test_bad_digest_or_foreign_file_cannot_acquire_resources(self):
        with patch.object(tool, "controls") as controls:
            for invalid in (self.pairs[:2], [("../1.wav", self.pairs[0][1]), *self.pairs[1:]],
                            [self.pairs[0], ("2.wav", "0"*64), self.pairs[2]]):
                with self.assertRaises(ValueError):
                    tool.run(invalid)
            controls.assert_not_called()

    def test_overlength_never_silently_truncated(self):
        raw = clip(720000, 4)
        Path("2.wav").write_bytes(raw)
        self.pairs[1] = ("2.wav", tool.sha(raw))
        with self.assertRaisesRegex(ValueError, "30s"):
            tool.prepare(self.pairs)

    def test_voice_only_does_not_repeat_transcript_or_sequence(self):
        inputs, clips = tool.prepare([self.pairs[1]], voice_only=True)
        self.assertEqual(list(clips), ["voice"])
        self.assertEqual(tool.sha(clips["voice"]), self.pairs[1][1])
        self.assertEqual(inputs[0]["frames"], 480)
        self.assertNotIn("Dylan", tool.PROMPTS["voice"])
        with self.assertRaises(ValueError):
            tool.prepare(self.pairs, voice_only=True)

    def test_pair_review_keeps_complete_pcm_and_runs_only_its_prompt(self):
        for mode, pairs, values in (("join", self.pairs[1:], (2, 3)),
                                    ("compare", self.pairs[::2], (1, 3))):
            with self.subTest(mode=mode):
                inputs, clips = tool.prepare(pairs, **{mode + "_only": True})
                self.assertEqual(list(clips), [mode])
                self.assertEqual([entry["sha256"] for entry in inputs], [digest for _, digest in pairs])
                with wave.open(io.BytesIO(clips[mode])) as result:
                    self.assertEqual(result.getnframes(), 240 * sum(values))
                    for value in values:
                        self.assertEqual(result.readframes(240 * value),
                                         value.to_bytes(2, "little") * (240 * value))

    def test_pair_review_rejects_replays_and_invalid_audio_before_resource_use(self):
        raw = clip(720000, 4)
        Path("long.wav").write_bytes(raw)
        for mode in ("join", "compare"):
            with self.subTest(mode=mode), patch.object(tool, "controls") as controls:
                flags = {mode + "_only": True}
                with self.assertRaisesRegex(ValueError, "distinct source"):
                    tool.run([self.pairs[0]] * 2, **flags)
                with self.assertRaisesRegex(ValueError, "30s"):
                    tool.run([("long.wav", tool.sha(raw)), self.pairs[0]], **flags)
                with self.assertRaisesRegex(ValueError, "choose one mode"):
                    tool.run(self.pairs[:2], single_only=True, **flags)
                with self.assertRaisesRegex(ValueError, "wrong clip count"):
                    tool.run(self.pairs, **flags)
                digest = tool.sha(b"".join(bytes.fromhex(value) for _, value in self.pairs[:2]))
                Path(mode + "-" + digest).mkdir()
                with self.assertRaisesRegex(ValueError, "existing attempt"):
                    tool.run(self.pairs[:2], **flags)
                controls.assert_not_called()

    def test_unknown_attempt_is_not_resubmitted(self):
        folder = "listen-" + tool.sha(b"".join(bytes.fromhex(x[1]) for x in self.pairs))
        Path(folder).mkdir()
        with patch.object(tool, "controls") as controls, self.assertRaisesRegex(ValueError,"existing attempt"):
            tool.run(self.pairs)
        controls.assert_not_called()

    def staged(self):
        import json
        import sys
        root = Path.cwd() / "trusted"
        root.mkdir()
        raw = (tool.HERE / "review_listen.assets.json").read_bytes()
        self.assertEqual(tool.sha(raw.replace(b"\r\n",b"\n")), tool.ASSET_SHA)
        assets = json.loads(raw)
        (root / "review_listen.assets.json").write_bytes(raw)
        install = root / "tools"
        install.mkdir()
        for item in assets["files"].values():
            (install / item["name"]).write_bytes(b"synthetic")
        interpreter = install / "python.exe"
        interpreter.touch()
        nvml = install / "nvml.dll"
        nvml.touch()
        host = dict(version=assets["version"], python=str(interpreter), nvml=str(nvml),
                    models=str(install), runtime=str(install))
        self.enterContext(patch.object(sys, "executable", str(interpreter)))
        self.enterContext(patch.object(tool, "HERE", root))
        (root / "review_listen.host.json").write_text(json.dumps(host))
        return assets, host

    def test_only_trusted_versioned_mapping_and_original_pins(self):
        import json
        assets, host = self.staged()
        Path("review_listen.host.json").write_text("{}")
        loaded, files, nvml = tool.resources()
        self.assertEqual(loaded, assets)
        self.assertEqual(Path(nvml["path"]), Path(host["nvml"]))
        self.assertEqual(set(files), {"cli", "model", "projector", "mtmd", "llama"})
        self.assertEqual(files["model"].name, "Qwen2.5-Omni-7B-Q4_K_M.gguf")
        with patch.object(tool, "controls") as controls:
            for change in ({"version":"other"}, {"models":"."}, {"runtime":"missing"},
                           {"control":"caller.py"}, {"python":host["nvml"]}):
                (tool.HERE / "review_listen.host.json").write_text(json.dumps(dict(host, **change)))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    tool.run(self.pairs)
            controls.assert_not_called()
        self.assertFalse(list(Path.cwd().glob("listen-*")))

    def test_missing_drive_or_manifest_change_refuses_before_lock(self):
        assets, host = self.staged()
        model = Path(host["models"]) / assets["files"]["model"]["name"]
        model.unlink()
        with patch.object(tool, "controls") as controls:
            with self.assertRaisesRegex(ValueError, "missing"):
                tool.run(self.pairs)
            (tool.HERE / "review_listen.assets.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "manifest drift"):
                tool.run(self.pairs)
            controls.assert_not_called()

    def test_controls_are_loaded_from_verified_bytes_only(self):
        assets, _ = self.staged()
        control = tool.HERE / assets["control"]["name"]
        control.write_bytes(b'fixture = 1\n')
        with self.assertRaisesRegex(ValueError, "controls drift"):
            tool.controls(assets["control"])
        metadata = dict(assets["control"], sha256=tool.sha(control.read_bytes()))
        self.assertEqual(tool.controls(metadata).fixture, 1)

    def test_lock_and_original_asset_hashes_before_first_attempt(self):
        from unittest.mock import Mock
        assets, _ = self.staged()
        c = Mock()
        c.observe.return_value = {"RAM":{"available":21*1024**3}, "GPU":{"free":1024**3},
                                  "volume_free_bytes":21*1024**3}
        held = [Mock() for _ in assets["files"]]
        c.HeldInput.side_effect = held
        held[-1].hash.side_effect = ValueError("hash mismatch")
        with patch.object(tool, "controls", return_value=c), self.assertRaisesRegex(ValueError, "hash mismatch"):
            tool.run(self.pairs)
        c.Mutex.assert_called_once_with(c.token_session.return_value)
        self.assertLess([x[0] for x in c.mock_calls].index("Mutex"), [x[0] for x in c.mock_calls].index("HeldInput"))
        c.Mutex.return_value.close.assert_called_once()
        c.NVML.return_value.close.assert_called_once()
        c.supervise.assert_not_called()
        for handle, asset in zip(held, assets["files"].values()):
            handle.hash.assert_called_once_with(dict(bytes=9, sha256=asset["sha256"]))
            handle.close.assert_called_once()
        self.assertFalse(list(Path.cwd().glob("listen-*")))

    def test_resource_floor_uses_runtime_volume_before_first_observation(self):
        from unittest.mock import Mock
        _, host = self.staged()
        c = Mock()
        c.UNIT = tool.HERE.parent

        def observe(nvml, watch_dirs):
            self.assertEqual(c.UNIT, Path(host["runtime"]))
            return {"RAM": {"available": 21*1024**3}, "GPU": {"free": 1024**3},
                    "volume_free_bytes": 19*1024**3}

        c.observe.side_effect = observe
        with patch.object(tool, "controls", return_value=c), self.assertRaisesRegex(ValueError, "resource floor"):
            tool.run(self.pairs)
        c.observe.assert_called_once_with(c.NVML.return_value, watch_dirs=[])
        c.HeldInput.assert_not_called()
        c.supervise.assert_not_called()
        c.Mutex.return_value.close.assert_called_once()
        c.NVML.return_value.close.assert_called_once()
        self.assertFalse(list(Path.cwd().glob("listen-*")))
