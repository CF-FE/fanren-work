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
            args = tool.command(Path(mode+".wav"), mode)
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
