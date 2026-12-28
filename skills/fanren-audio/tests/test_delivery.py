"""Synthetic PCM only. No model, platform, credential or live ledger."""
import json
import shutil
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import delivery
from delivery import audio


class TestDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.work, self.out, self.script = base / "work", base / "bundle", base / "script.json"
        turns = [dict(id="QA101", text="甲。", character_id="A"),
                 dict(id="QA102", text="乙。", character_id="B")]
        self.script.write_text(json.dumps(dict(episode_id="QA-AUDIO-01", script_version="v1",
                                               production_authorized=False, turns=turns)), encoding="utf8")
        issue = str(uuid4())
        slots = [dict(turn_id=t["id"], character_id=t["character_id"], text_sha256=audio.textsha(t["text"]),
                      voice_version=t["character_id"], contract_sha256="a" * 64) for t in turns]
        items = [dict(slots[0], variant="v1", prior=None, seed=1),
                 dict(slots[1], variant="v1", prior=None, seed=2),
                 dict(slots[1], variant="v2", prior=1, seed=2)]
        self.profile = dict(usage="qa-only", scope=dict(issue=issue, local_only=True, max_total=3),
                            items=items, slots=slots, script_review_ref=str(uuid4()), inputs="b" * 64,
                            script=audio.sha256(self.script), episode="QA-AUDIO-01", version="v1")
        self.accepted, self.pcm = [], []
        for i, item in enumerate(items):
            ident = item["turn_id"]
            path = self.work / str(i) / ident / (ident + ".wav")
            path.parent.mkdir(parents=True)
            self.pcm.append(bytes([10 + i, 2, 0, 254]) * (3000 + i * 1200))
            with wave.open(str(path), "wb") as stream:
                stream.setparams((1, 2, 24000, 0, "NONE", "NONE"))
                stream.writeframes(self.pcm[i])
            op = str(uuid4())
            self.accepted.append(dict(issue=issue, decision="accepted", identity=dict(execution=op),
                                      execution=op, receipt_verified=True, artifact_verified=True,
                                      wav_sha256=audio.sha256(path), receipt_ref="fixture/" + op,
                                      receipt_review=str(uuid4()), artifact_review=str(uuid4()),
                                      acceptance=str(uuid4())))

    def deliver(self):
        return delivery.deliver(self.work, self.profile, self.script, self.accepted, self.out)

    def verify(self, digest):
        return delivery.verify(self.profile, self.script, self.accepted, self.out, digest)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local codecs")
    def test_detached_review_and_tamper(self):
        result = self.deliver()
        with self.assertRaises(FileExistsError):
            self.deliver()
        shutil.rmtree(self.work)
        self.out = self.out.rename(self.out.parent / "detached")
        mp3 = result["mp3_sha256"]
        before = {p: audio.sha256(p) for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(self.verify(mp3), result)
        self.assertEqual(before, {p: audio.sha256(p) for p in self.out.rglob("*") if p.is_file()})
        self.assertFalse(result["production_authorized"])
        self.assertEqual(result["review_state"], "not_performed_by_tool")
        self.assertEqual([t["selected"] for t in result["takes"]], [True, False, True])
        self.assertEqual(result["frames"], (len(self.pcm[0]) + len(self.pcm[2])) // 2)
        master, _, _ = audio.pcm16(self.out / "audio/master.wav")
        self.assertEqual(master, self.pcm[0] + self.pcm[2])
        receipt = audio.read_json(self.out / "audio/assembly-receipt.json")
        self.assertEqual(receipt["rows"][1]["start_frame"], len(self.pcm[0]) // 2)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.verify("f" * 64)
        result["stream_start_seconds"] = "99"
        (self.out / "delivery.json").write_bytes(delivery._encode(result))
        with self.assertRaisesRegex(ValueError, "delivery receipt"):
            self.verify(mp3)
        shutil.copyfile(self.out / "takes/QA102-v2.wav", self.out / "takes/QA102-v1.wav")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.verify(mp3)

    def test_independent_single_turn(self):
        src=audio.read_json(self.script)
        src["turns"]=src["turns"][:1]
        src["turns"][0]["id"]="DEMO"
        self.script.write_text(json.dumps(src))
        self.profile.update(script=audio.sha256(self.script),items=self.profile["items"][:1],
                            slots=self.profile["slots"][:1])
        self.profile["scope"]["max_total"]=1
        for row in (self.profile["items"][0], self.profile["slots"][0]):
            row["turn_id"]="DEMO"
        self.accepted=self.accepted[:1]
        (self.work/"0/QA101/QA101.wav").rename(self.work/"0/QA101/DEMO.wav")
        (self.work/"0/QA101").rename(self.work/"0/DEMO")
        manifest,takes=delivery._selection(self.profile,self.script,self.accepted)
        self.assertEqual([t["turn_id"] for t in manifest["slots"]],["DEMO"])
        self.assertTrue(takes[0]["selected"])
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            row=self.deliver()
            self.assertEqual(self.verify(row["mp3_sha256"]),row)

    def test_frozen_order_after_late_rework(self):
        for key in ("items","slots"):
            for row in self.profile[key]:row["turn_id"]=row["turn_id"].replace("QA","DEMO")
        src=audio.read_json(self.script)
        for t in src["turns"]:t["id"]=t["id"].replace("QA","DEMO")
        self.script.write_text(json.dumps(src))
        self.profile["script"]=audio.sha256(self.script)
        items=self.profile["items"]
        items[2]=dict(items[0],variant="v2",prior=0)
        manifest,takes=delivery._selection(self.profile,self.script,self.accepted)
        self.assertEqual([t["turn_id"] for t in manifest["slots"]],["DEMO101","DEMO102"])
        self.assertEqual([t["selected"] for t in takes],[False,True,True])
        for change in (dict(prior=1), dict(seed=0), dict(variant="../x"), dict(prior=True)):
            items[2]=dict(items[0],**({"variant":"v2","prior":0}|change))
            with self.assertRaises(ValueError):
                delivery._selection(self.profile,self.script,self.accepted)

    def test_rejected_or_misbound(self):
        for k, value in (("decision", "pending"), ("issue", "other"), ("receipt_verified", False),
                         ("acceptance", self.accepted[2]["artifact_review"])):
            with self.subTest(k=k), self.assertRaises(ValueError):
                old = self.accepted[2]
                self.accepted[2] = dict(old, **{k: value})
                try:
                    self.deliver()
                finally:
                    self.accepted[2] = old
        self.assertFalse(self.out.exists())
        self.profile["items"][2]["voice_version"] = "A"
        with self.assertRaisesRegex(ValueError, "voice"):
            self.deliver()

    def test_no_receipt_after_swapped_sources(self):
        self.accepted[1], self.accepted[2] = self.accepted[2], self.accepted[1]
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.deliver()
        self.assertFalse((self.out / "delivery.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
