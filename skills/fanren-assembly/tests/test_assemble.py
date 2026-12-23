"""Standalone assembly tests, with generated tones and flat colour only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

from PIL import Image

PROGRAM = Path(__file__).resolve().parents[1] / "scripts/assemble.py"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AssemblyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        audio, cover, subs = [root / n for n in ("audio", "cover", "subs")]
        for folder in (audio, cover, subs):
            folder.mkdir()
        wav, mp3, receipt = [audio / n for n in ("master.wav", "delivery.mp3", "assembly-receipt.json")]
        with wave.open(str(wav), "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", ""))
            w.writeframes((b"\x00\x10"*24 + b"\x00\xf0"*24)*500)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame",
                        str(mp3)], check=True)
        meta = dict(episode_id="12-01", sample_rate_hz=24000, subtotal_frames=24000,
                    complete=True, playback_origin_frame=0, script_version="demo",
                    result="assembled_candidate", mp3={"sha256": sha(mp3)}, master={"sha256": sha(wav)})
        receipt.write_text(json.dumps(meta))
        png = cover / "original.png"
        Image.new("RGB", (480, 480), "red").save(png)
        (cover / "manifest.json").write_text(json.dumps(dict(episode_id="12-01", artifact_version="r1",
                                               files={"original.png": {"sha256":sha(png)}})))
        self.srt = subs / "episode.srt"
        self.srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nTEST\n")
        self.sub = subs / "subtitle.json"
        self.sub.write_text(json.dumps(dict(episode_id="12-01", frames=24000, sample_rate_hz=24000,
            spoken_sha256="b"*64, cues_sha256="c"*64, timeline_sha256=sha(receipt),
            mp3_sha256=sha(mp3), srt_sha256=sha(self.srt), result="technical_only")))
        self.spec = root / "selection.json"
        self.spec.write_text(json.dumps(dict(episode="12-01", audio="audio", cover="cover", subtitle="subs",
            usage="synthetic", adoption="fixture", version="r1", mp3_sha256=sha(mp3), png_sha256=sha(png),
            receipt_sha256=sha(receipt), cover_manifest_sha256=sha(cover/"manifest.json"),
            subtitle_receipt_sha256=sha(self.sub), srt_sha256=sha(self.srt))))
        self.out = root / "result"

    def invoke(self, mode="build", ok=True):
        result = subprocess.run([sys.executable, "-B", PROGRAM, mode, self.spec, self.out],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_delivery_and_recheck(self):
        self.invoke()
        self.invoke("check")
        self.invoke(ok=False)
        dest = self.out / "delivery/12-01.mp3"
        self.assertEqual(sha(dest), json.loads(self.spec.read_bytes())["mp3_sha256"])
        dest.write_bytes(b"replaced")
        self.invoke("check", ok=False)

    def test_same_files_changed_evidence(self):
        for path, key in [(self.sub, "spoken_sha256"),
                          (self.out.parent/"cover/manifest.json", "artifact_version")]:
            with self.subTest(key=key):
                original = path.read_bytes()
                data = json.loads(original)
                data[key] = "f"*64
                path.write_text(json.dumps(data))
                self.invoke(ok=False)
                self.assertFalse(self.out.exists())
                path.write_bytes(original)

    def test_incomplete_evidence_even_when_receipt_is_pinned(self):
        sub = json.loads(self.sub.read_bytes())
        spec = json.loads(self.spec.read_bytes())
        for key, value in [("spoken_sha256", ""), ("cues_sha256", "invalid")]:
            with self.subTest(key=key):
                self.sub.write_text(json.dumps({**sub, key:value}))
                spec["subtitle_receipt_sha256"] = sha(self.sub)
                self.spec.write_text(json.dumps(spec))
                self.invoke(ok=False)
                self.assertFalse(self.out.exists())

    def test_stale_timing(self):
        sub = json.loads(self.sub.read_bytes())
        sub["timeline_sha256"] = "a"*64
        self.sub.write_text(json.dumps(sub))
        spec = json.loads(self.spec.read_bytes())
        spec["subtitle_receipt_sha256"] = sha(self.sub)
        self.spec.write_text(json.dumps(spec))
        self.invoke(ok=False)
        self.assertFalse(self.out.exists())

    def test_unapproved_new_subtitle(self):
        self.srt.write_bytes(b"new")
        self.invoke(ok=False)
        self.assertFalse(self.out.exists())
