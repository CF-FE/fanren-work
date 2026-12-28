import argparse
import io
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

import locate
import test_subtitle


def wav(rate=24000, length=24000):
    data = io.BytesIO()
    with wave.open(data, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"\x00\x40" * (length // 2) + b"\x00\x00" * (length // 2))
    return data.getvalue()


class Locate(unittest.TestCase):
    def setUp(self):
        f = test_subtitle.Sync()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.sheet["turns"]["T1"] = [[0, 12000, "走"], [12000, 24000, "吧。"]]
        receipt = f.base / "subtitle.json"
        receipt.write_text(json.dumps(f.check()))
        self.args = argparse.Namespace(spoken=f.source, audio=f.base, cues=f.cues,
             srt=f.srt, subtitle_receipt=receipt, mp3_sha256=f.info["mp3"]["sha256"],
             mode="tone", ffmpeg="ffmpeg", **f.pins)

    def test_speech(self):
        model = Mock()
        stream = model.OfflineRecognizer.from_sense_voice.return_value.create_stream.return_value
        stream.result = SimpleNamespace(tokens=["走", "吧"], timestamps=[0.1, 0.4])
        args = self.args
        args.mode = "speech"
        args.mtmd = args.model = args.mmproj = args.sense_model = args.tokens = "mock"
        args.timeout = 10
        with patch.dict(sys.modules, sherpa_onnx=model), patch("locate.run", side_effect=[wav(), "走啊".encode()]):
            report = locate.locate(args)
        self.assertTrue(report["qwen_diff"])
        turn = report
        self.assertFalse(turn["sense_diff"])
        self.assertEqual(turn["windows"][1], dict(text="吧。", display=[12000, 24000],
                         anchors=[9600], flags=["anchor_outside", "quiet"]))
        self.assertEqual(stream.accept_waveform.call_args.args, (24000, [0.5]*12000+[0.0]*12000))

    def test_bad_times(self):
        r = Mock()
        for times in ([], [0, 1], [0.4, 0.3]):
            r.create_stream.return_value.result = SimpleNamespace(tokens=["走", "吧"], timestamps=times)
            with self.assertRaises(ValueError):
                locate.recognize(r, [0]*24000)

    def test_tone(self):
        with patch("locate.run", return_value=wav()) as run:
            turn = locate.locate(self.args)
            run.assert_called_once()
            self.assertEqual(turn["active_dbfs"], dict.fromkeys((-50, -40, -30), [[0, 12000]]))

    def test_check_no_model(self):
        self.args.mode = "check"
        with patch("locate.run") as run:
            self.assertEqual(locate.locate(self.args)["frames"], 24000)
            self.args.subtitle_receipt.write_text("{}")
            with self.assertRaises(ValueError):
                locate.locate(self.args)
            run.assert_not_called()

    def test_reject(self):
        for data in (wav(rate=16000), wav(length=12000)):
            with patch("locate.run", return_value=data), self.assertRaises(ValueError):
                locate.locate(self.args)
        self.args.mp3_sha256 = "0"*64
        with patch("locate.run") as run, self.assertRaises(ValueError):
            locate.locate(self.args)
        run.assert_not_called()
