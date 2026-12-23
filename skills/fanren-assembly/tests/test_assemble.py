"""Standalone assembly tests, with generated tones and flat colour only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import os
import secrets
import tempfile
import unittest
import wave
import zipfile
import warnings

from PIL import Image

PROGRAM = Path(__file__).resolve().parents[1] / "scripts/assemble.py"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AssemblyTest(unittest.TestCase):
    def setUp(self):
        if os.environ.get("MULTICA_TASK_ID") and os.name == "nt":
            # Sandboxed Windows runners cannot use or recursively clean private 0700 tempdirs.
            root = Path.cwd() / ("fixture-" + secrets.token_hex(6))
            root.mkdir()
        else:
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
        (subs / "spoken.txt").write_bytes(b"TEST")
        (subs / "cues.json").write_bytes(b"{}")
        self.sub = subs / "subtitle.json"
        self.sub.write_text(json.dumps(dict(episode_id="12-01", frames=24000, sample_rate_hz=24000,
            spoken_sha256=sha(subs / "spoken.txt"), cues_sha256=sha(subs / "cues.json"), timeline_sha256=sha(receipt),
            mp3_sha256=sha(mp3), srt_sha256=sha(self.srt), result="technical_only")))
        self.spec = root / "selection.json"
        self.spec.write_text(json.dumps(dict(episode="12-01", audio="audio", cover="cover", subtitle="subs",
            usage="synthetic", adoption="fixture", version="r1", mp3_sha256=sha(mp3), png_sha256=sha(png),
            receipt_sha256=sha(receipt), cover_manifest_sha256=sha(cover/"manifest.json"),
            subtitle_receipt_sha256=sha(self.sub), srt_sha256=sha(self.srt))))
        self.out = root / "result"
        self.pin = sha(self.spec)
        self.restore_dir = root / "restored"

    def invoke(self, mode="build", ok=True, pin=None):
        args = [self.spec, self.out] if mode != "restore" else [
            self.out / "recovery.zip", self.restore_dir, "--delivery-zip", self.out / "delivery.zip"]
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", PROGRAM, mode, *args,
                                 "--selection-sha256", pin or self.pin],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_untrue_bitrate_even_after_rebinding_receipts(self):
        receipt = self.out.parent / "audio/assembly-receipt.json"
        audio = json.loads(receipt.read_bytes())
        audio["mp3"]["bitrate_kbps"] = 192
        receipt.write_text(json.dumps(audio))
        self.sub.write_text(json.dumps(dict(json.loads(self.sub.read_bytes()), timeline_sha256=sha(receipt))))
        self.spec.write_text(json.dumps(dict(json.loads(self.spec.read_bytes()),
            receipt_sha256=sha(receipt), subtitle_receipt_sha256=sha(self.sub))))
        self.invoke(ok=False, pin=sha(self.spec))
        self.assertFalse(self.out.exists())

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
                self.invoke(ok=False, pin=sha(self.spec))
                self.assertFalse(self.out.exists())

    def test_stale_timing(self):
        sub = json.loads(self.sub.read_bytes())
        sub["timeline_sha256"] = "a"*64
        self.sub.write_text(json.dumps(sub))
        spec = json.loads(self.spec.read_bytes())
        spec["subtitle_receipt_sha256"] = sha(self.sub)
        self.spec.write_text(json.dumps(spec))
        self.invoke(ok=False, pin=sha(self.spec))
        self.assertFalse(self.out.exists())

    def test_unapproved_new_subtitle(self):
        self.srt.write_bytes(b"new")
        self.invoke(ok=False)
        self.assertFalse(self.out.exists())

    def test_selection_is_externally_pinned(self):
        self.spec.write_bytes(self.spec.read_bytes() + b" ")
        self.invoke(ok=False)
        self.assertFalse(self.out.exists())

    def test_pair_round_trip_and_exclusive_writes(self):
        original = {p: sha(p) for p in self.spec.parent.rglob("*") if p.is_file()}
        self.invoke()
        self.invoke("pack")
        self.invoke("pack", ok=False)
        self.invoke("restore", ok=False, pin="0"*64)
        self.assertFalse(self.restore_dir.exists())
        self.invoke("restore")
        self.invoke("restore", ok=False)
        for path, expected in original.items():
            self.assertEqual(sha(path), expected)
            self.assertEqual(sha(self.restore_dir / path.relative_to(self.spec.parent)), expected)
        with zipfile.ZipFile(self.out / "delivery.zip") as archive:
            self.assertEqual(set(archive.namelist()), {"12-01.mp3", "12-01.srt", "12-01.png"})
            self.assertEqual(archive.read("12-01.srt"), self.srt.read_bytes())

    def test_archive_rejects_injected_or_duplicate_files(self):
        self.invoke()
        self.invoke("pack")
        for i, name in enumerate(["../outside.txt", "selection.json", "C:/unsafe.txt"]):
            with self.subTest(name=name):
                self.restore_dir = self.spec.parent / f"restore-{i}"
                path = self.out / "recovery.zip"
                original = path.read_bytes()
                with warnings.catch_warnings(), zipfile.ZipFile(path, "a") as archive:
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(name, self.spec.read_bytes())
                self.invoke("restore", ok=False)
                self.assertFalse((self.spec.parent / "outside.txt").exists())
                path.write_bytes(original)

    def test_changed_delivery_with_correct_member_names(self):
        self.invoke()
        self.invoke("pack")
        with zipfile.ZipFile(self.out / "delivery.zip", "w") as archive:
            for item in (self.out / "delivery").iterdir():
                archive.writestr(item.name, b"changed" if item.suffix == ".srt" else item.read_bytes())
        self.invoke("restore", ok=False)

    def test_wrong_spoken_cannot_be_packed(self):
        self.invoke()
        self.srt.with_name("spoken.txt").write_bytes(b"wrong")
        self.invoke("pack", ok=False)
        self.assertFalse((self.out / "delivery.zip").exists())
