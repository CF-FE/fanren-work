import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from subtitle import timing, verify


class Sync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "spoken.txt"
        self.source.write_bytes("走吧。\n".encode())
        self.mp3 = self.base / "delivery.mp3"
        self.mp3.write_bytes(b"synthetic-binding-only")
        row = dict(turn_id="T1", start_frame=0, end_frame_exclusive=24000, frames=24000,
                   gap_after_frames=0, text_sha256=hashlib.sha256("走吧。".encode()).hexdigest())
        self.info = dict(result="assembled_candidate", complete=True, slot_count=1,
                         episode_id="12-01", sample_rate_hz=24000, subtotal_frames=24000,
                         playback_origin_frame=0, rows=[row], mp3=dict(sample_rate_hz=24000,
                         sha256=hashlib.sha256(self.mp3.read_bytes()).hexdigest()))
        self.receipt = self.base / "assembly-receipt.json"
        self.receipt.write_text(json.dumps(self.info))
        self.cues = self.base / "cues.json"
        self.srt = self.base / "episode.srt"
        _, self.sheet = timing(self.source.read_bytes(), self.base)

    def check(self, build=True):
        self.cues.write_text(json.dumps(self.sheet))
        return verify(self.source, self.base, self.cues, self.srt, build)

    def test_phrase_and_shift(self):
        self.sheet["turns"]["T1"] = [[2400, 9600, "走"], [12000, 24000, "吧。"]]
        self.assertEqual(self.check(), self.check(False))
        self.assertIn("00:00:00,100 --> 00:00:00,400", self.srt.read_text(encoding="utf-8"))
        self.srt.write_bytes(self.srt.read_bytes().replace(b",100", b",099"))
        with self.assertRaises(ValueError):
            self.check(False)

    def test_same_length_replacement(self):
        self.mp3.write_bytes(b"X"*self.mp3.stat().st_size)
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_text_overlap_or_outside(self):
        for parts in ([[0, 24000, "走吧"]], [[0, 24001, "走吧。"]], [[0, 10, "走"], [9, 24000, "吧。"]]):
            self.sheet["turns"]["T1"] = parts
            with self.assertRaises(ValueError):
                self.check()
            self.assertFalse(self.srt.exists())
