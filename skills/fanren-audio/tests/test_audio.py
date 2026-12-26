"""Synthetic-only regression. No speech models or external services."""
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
import shutil
import struct
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch
import wave
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "audio.py"
spec = importlib.util.spec_from_file_location("fanren_audio", MODULE)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)

def write_json(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
def wav(path, values, rate=24000, channels=1):
    with wave.open(str(path),"wb") as f:
        f.setnchannels(channels); f.setsampwidth(2); f.setframerate(rate)
        f.writeframes(struct.pack("<"+"h"*len(values),*values))

class AudioTests(unittest.TestCase):
    def setUp(self):
        if os.environ.get("MULTICA_TASK_ID") and os.name == "nt":
            # Sandboxed Windows runners cannot use or recursively clean private 0700 tempdirs.
            self.base = Path.cwd() / ("fixture-" + secrets.token_hex(6))
            self.base.mkdir()
        else:
            self.tmp = tempfile.TemporaryDirectory()
            self.addCleanup(self.tmp.cleanup)
            self.base = Path(self.tmp.name)
        self.sp = self.base/"script.json"
        self.mp = self.base/"manifest.json"
        self.s = {"episode_id":"TEST-01","script_version":"v1",
                  "status":"candidate_not_frozen","production_authorized":False,
                  "turns":[{"id":"T001","character_id":"NARRATOR","text":"测试。"},
                           {"id":"T002","character_id":"C001","text":"且慢！"}]}
        write_json(self.sp,self.s)
        self.pin = a.sha256(self.sp)
        self.first=[1000,-1000]*12000
        self.second=[2000,-2000]*6000
        wav(self.base/"1.wav",self.first); wav(self.base/"2.wav",self.second)
        self.m={"schema":a.SCHEMA,"episode_id":"TEST-01","script_version":"v1",
                "script_sha256":a.sha256(self.sp),"freeze_ref":"synthetic-freeze",
                "script_review_ref":"synthetic-review","scope":"synthetic-only",
                "sample_rate_hz":24000,"channels":1,"slots":[]}
        for i,t in enumerate(self.s["turns"],1):
            self.m["slots"].append({"turn_id":t["id"],"character_id":t["character_id"],
                "text_sha256":a.textsha(t["text"]),"stage":"adopted","voice_version":"synthetic",
                "artifact":f"{i}.wav","sha256":a.sha256(self.base/f"{i}.wav"),
                "source_ref":"synthetic-source","review_ref":"synthetic-review",
                "adoption_ref":"synthetic-adoption","gap_after_ms":100 if i==1 else 0})
        write_json(self.mp,self.m)

    def update(self):
        write_json(self.mp,self.m)

    def test_real_pcm_metadata_and_hash(self):
        _,s,r=a.pcm16(self.base/"1.wav",rate=24000)
        self.assertEqual(r["frames"],24000)
        self.assertEqual(r["duration_seconds"],1)
        self.assertEqual(r["peak_pcm16"],1000)
        self.assertEqual(r["sha256"],a.sha256(self.base/"1.wav"))
        self.assertEqual(len(s),24000)

    def test_wrong_format_silence_and_bad_digest(self):
        with self.assertRaises(ValueError):
            a.pcm16(self.base/"1.wav",rate=16000)
        with self.assertRaises(ValueError):
            a.pcm16(self.base/"1.wav",expected_hash="0"*64)
        wav(self.base/"silent.wav",[0]*240)
        with self.assertRaises(ValueError):
            a.pcm16(self.base/"silent.wav")

    def test_truncated_wav(self):
        p=self.base/"1.wav"
        p.write_bytes(p.read_bytes()[:-4])
        with self.assertRaisesRegex(ValueError,"truncated PCM"):
            a.pcm16(p)

    def test_pace_holds_internal_silence(self):
        p=self.base/"pace.wav"; wav(p,[0]*2400+[1000]*2400+[0]*2400+[1000]*2400+[0]*2400)
        standard={"unit":"char","reference_id":"synthetic","reference_units":3,
                  "reference_effective_frames":7200,"reference_sample_rate_hz":24000,
                  "minimum_ratio_bps":7500,"target_minimum_ratio_bps":9500,
                  "target_maximum_ratio_bps":10500,"detector":{"type":"sample_peak","threshold_pcm16":400}}
        result=a.pace(p,standard,3)
        self.assertEqual(result["effective_frames"],7200)
        self.assertEqual(result["ratio_bps"],10000)
        self.assertEqual(result["count_basis"],"text_estimate")
        self.assertFalse(result["production_authorized"])
        self.assertIsNone(result["count_matches_frozen"])
        different=a.pace(p,standard,3,verified_units=2)
        self.assertFalse(different["meets_numeric_floor"])
        self.assertFalse(different["count_matches_frozen"])

    def test_frame_detectors(self):
        p=self.base/"detectors.wav"; wav(p,[0]*480+[1000]*480+[0]*480+[1000]*480+[0]*240)
        standard={"unit":"char","reference_id":"synthetic","reference_units":3,
                  "reference_effective_frames":1440,"reference_sample_rate_hz":24000,
                  "minimum_ratio_bps":7500,"detector":{"type":"frame_peak","threshold_pcm16":400,"window_ms":20}}
        for det in ("frame_peak","frame_rms"):
            standard["detector"]["type"]=det
            r=a.pace(p,standard,3)
            self.assertEqual((r["active_start_frame"],r["active_end_frame_exclusive"]), (480,1920))
            self.assertEqual(r["window_frames"],480)
            self.assertEqual(r["ratio_bps"],10000)

    def test_levels_window_real_frames(self):
        r=a.local_levels(self.base/"1.wav",200)
        self.assertEqual(len(r["windows"]),5)
        self.assertEqual(r["windows"][-1]["end_frame_exclusive"],24000)
        self.assertEqual(r["windows"][0]["peak_pcm16"],1000)

    def test_check_complete_and_cap(self):
        r=a.inspect(self.sp,self.mp)
        self.assertTrue(r["complete"])
        self.assertEqual(r["subtotal_seconds"],1.6)
        self.assertFalse(r["production_authorized"])
        self.assertEqual(a.inspect(self.sp,self.mp,max_seconds=1)["result"],"incomplete_or_invalid")

    def test_check_missing_and_reject_assemble(self):
        self.m["slots"].pop(); self.update()
        r=a.inspect(self.sp,self.mp)
        self.assertEqual(r["missing"],["T002"])
        self.assertIsNone(r["within_duration_cap"])
        with self.assertRaises(ValueError):
            a.assemble(self.sp,self.mp,self.base/"out", turns_sha256=self.pin)
        self.assertFalse((self.base/"out").exists())

    def test_check_wrong_text_role_or_pending(self):
        for key,bad in [("text_sha256","0"*64),("character_id","C999"),("stage","candidate"),("review_ref",""),("adoption_ref","")]:
            old=self.m["slots"][0][key]
            self.m["slots"][0][key]=bad; self.update()
            r=a.inspect(self.sp,self.mp)
            self.assertEqual(r["invalid"][0]["turn_id"],"T001")
            self.m["slots"][0][key]=old

    def test_duplicate_slot_refused(self):
        self.m["slots"].append(self.m["slots"][0]); self.update()
        with self.assertRaisesRegex(ValueError,"duplicate slot"):
            a.inspect(self.sp,self.mp)

    def test_script_bytes_change_refused(self):
        self.sp.write_bytes(self.sp.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"SHA-256 mismatch"):
            a.inspect(self.sp,self.mp)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_two_tone_cli_external_selection(self):
        for i,hz in enumerate((440,660),1):
            path=self.base/f"{i}.wav"
            wav(path,[round(8000*math.sin(math.tau*hz*n/24000)) for n in range(36000)])
            self.m["slots"][i-1]["sha256"]=a.sha256(path)
        self.m["slots"][0]["gap_after_ms"]=200
        self.update()
        dest=self.base/"tones"
        inputs=["--script",self.sp,"--manifest",self.mp]
        def run(command,*args):
            return subprocess.run([sys.executable,"-B",MODULE,command,*inputs,*args],capture_output=True)
        output=["--output-dir",dest,"--mp3-bitrate","128"]
        self.assertEqual(run("assemble",*output).returncode,2)
        self.assertFalse(dest.exists())
        inputs.extend(["--turns-sha256",self.pin])
        self.assertEqual(run("check").returncode,0)
        result=run("assemble",*output)
        self.assertEqual(result.returncode,0,result.stdout)
        receipt=json.loads(result.stdout)
        self.assertEqual(receipt["subtotal_frames"],76800)
        self.assertEqual(receipt["rows"][1]["start_frame"],40800)
        verified=run("verify","--output-dir",dest,"--mp3-sha256",receipt["mp3"]["sha256"])
        self.assertEqual(verified.returncode,0,verified.stdout)
        self.assertEqual(json.loads(verified.stdout)["frames"],76800)

    def test_substituted_turns_rejected_even_with_rebound_manifest(self):
        self.s["turns"].reverse()
        self.m["slots"].reverse()
        write_json(self.sp,self.s)
        self.m["script_sha256"] = a.sha256(self.sp)
        self.update()
        out = self.base/"candidate"
        with self.assertRaisesRegex(ValueError, "independently selected"):
            a.assemble(self.sp,self.mp,out,turns_sha256=self.pin)
        self.assertFalse(out.exists())

    def test_ambiguous_turns_rejected(self):
        self.s["frozen_turns"] = self.s["turns"][::-1]
        write_json(self.sp,self.s)
        self.m["script_sha256"] = a.sha256(self.sp)
        self.update()
        with self.assertRaisesRegex(ValueError, "ambiguous turn source"):
            a.inspect(self.sp,self.mp)

    def test_failed_encoding_retains_master_without_success_receipt(self):
        out = self.base/"interrupted"
        with patch.object(shutil, "which", return_value="mock"), \
                patch.object(a, "ffmpeg", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(PermissionError, "denied"):
                a.assemble(self.sp,self.mp,out,mp3_bitrate=128,turns_sha256=self.pin)
        self.assertEqual(list(out.iterdir()),[out/"master.wav"])
        with self.assertRaisesRegex(ValueError, "already exists"):
            a.assemble(self.sp,self.mp,out,turns_sha256=self.pin)

    def test_path_traversal_refused(self):
        self.m["slots"][0]["artifact"]="../1.wav"; self.update()
        r=a.inspect(self.sp,self.mp)
        self.assertEqual(r["invalid"][0]["turn_id"],"T001")

    def test_exact_assembly_order_gap_and_receipt(self):
        dest=self.base/"out"
        old_script=self.sp.read_bytes()
        r=a.assemble(self.sp,self.mp,dest,draft_srt=True, turns_sha256=self.pin)
        expected=struct.pack("<"+"h"*len(self.first),*self.first)+b"\0"*4800+struct.pack("<"+"h"*len(self.second),*self.second)
        with wave.open(str(dest/"master.wav"),"rb") as f:
            self.assertEqual(f.readframes(f.getnframes()),expected)
        self.assertEqual(r["master"]["pcm_sha256"],hashlib.sha256(expected).hexdigest())
        self.assertEqual(r["rows"][1]["start_frame"],26400)
        self.assertEqual(r["subtitle_draft"]["cue_count"],2)
        self.assertIn("00:00:01,100 --> 00:00:01,600",(dest/"turn-timeline.draft.srt").read_text(encoding="utf-8"))
        self.assertEqual(self.sp.read_bytes(),old_script)
        self.assertFalse(json.loads((dest/"assembly-receipt.json").read_text(encoding="utf-8"))["production_authorized"])
        with self.assertRaisesRegex(ValueError,"already exists"):
            a.assemble(self.sp,self.mp,dest, turns_sha256=self.pin)
        self.assertEqual(a.sha256(dest/"master.wav"),r["master"]["sha256"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"optional FFmpeg not present")
    def test_encoder_rate_mismatch_and_false_receipt(self):
        dest=self.base/"rate"
        result=a.assemble(self.sp,self.mp,dest,mp3_bitrate=128,turns_sha256=self.pin)
        self.assertEqual(result["mp3"]["bitrate_kbps"],128)
        result["mp3"]["bitrate_kbps"]=192
        write_json(dest/"assembly-receipt.json",result)
        with self.assertRaisesRegex(ValueError,"MP3 differs"):
            a.verify(self.sp,self.mp,dest,result["mp3"]["sha256"],turns_sha256=self.pin)
        mismatch=self.base/"rate-mismatch"
        real_probe=a.probe_mp3
        def different(*args, **kwargs):
            return {**real_probe(*args, **kwargs), "bitrate_kbps":160}
        with patch.object(a,"probe_mp3",side_effect=different):
            with self.assertRaisesRegex(ValueError,"requested 192 kb/s, measured 160"):
                a.assemble(self.sp,self.mp,mismatch,mp3_bitrate=192,turns_sha256=self.pin)
        self.assertFalse((mismatch/"assembly-receipt.json").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_mp3_encode_probe_and_decode(self):
        dest=self.base/"mp3out"
        r=a.assemble(self.sp,self.mp,dest,mp3_bitrate=128, turns_sha256=self.pin)
        self.assertNotIn("subtitle_draft",r)
        self.assertFalse((dest/"turn-timeline.draft.srt").exists())
        self.assertTrue(r["mp3"]["full_decode"])
        self.assertGreater(r["mp3"]["duration_seconds"],1.5)
        self.assertTrue(r["mp3"]["within_episode_cap"])
        self.assertEqual(a.probe_mp3(dest/"delivery.mp3")["sha256"],r["mp3"]["sha256"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_verify_external_and_timeline(self):
        dest = self.base / "candidate"
        receipt = a.assemble(self.sp, self.mp, dest, mp3_bitrate=128, turns_sha256=self.pin)
        args = (self.sp, self.mp, dest)
        digest = receipt["mp3"]["sha256"]
        original = {p: p.read_bytes() for p in dest.iterdir()}
        self.assertEqual(a.verify(*args, digest, turns_sha256=self.pin)["result"], "verified_files")
        self.assertEqual({p: p.read_bytes() for p in dest.iterdir()}, original)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            a.verify(*args, "0" * 64, turns_sha256=self.pin)
        with self.assertRaisesRegex(ValueError, "independently selected"):
            a.verify(*args, digest, turns_sha256="0"*64)
        with self.assertRaisesRegex(ValueError, "decoded length"):
            a.probe_mp3(dest / "delivery.mp3", expected_frames=1)
        receipt["rows"][1]["start_frame"] -= 1
        write_json(dest / "assembly-receipt.json", receipt)
        with self.assertRaisesRegex(ValueError, "timeline"):
            a.verify(*args, digest, turns_sha256=self.pin)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_optional_draft_verify(self):
        dest = self.base/"draft"
        r = a.assemble(self.sp,self.mp,dest,mp3_bitrate=128,draft_srt=True, turns_sha256=self.pin)
        a.verify(self.sp,self.mp,dest,r["mp3"]["sha256"], turns_sha256=self.pin)
        (dest/"turn-timeline.draft.srt").write_bytes(b"another version")
        with self.assertRaisesRegex(ValueError, "draft"):
            a.verify(self.sp,self.mp,dest,r["mp3"]["sha256"], turns_sha256=self.pin)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_verify_rewritten_master_hash(self):
        dest = self.base / "candidate"
        receipt = a.assemble(self.sp, self.mp, dest, mp3_bitrate=128, turns_sha256=self.pin)
        master = dest / "master.wav"
        wav(master, [-1000, 1000] * 12000 + [0] * 2400 + self.second)
        raw, _, info = a.pcm16(master)
        receipt["master"] = dict(info, path=master.name, pcm_sha256=hashlib.sha256(raw).hexdigest())
        write_json(dest / "assembly-receipt.json", receipt)
        with self.assertRaisesRegex(ValueError, "master differs"):
            a.verify(self.sp, self.mp, dest, receipt["mp3"]["sha256"], turns_sha256=self.pin)

    def station_cli(self, action, *extra, manifest=None, ok=True):
        manifest = manifest or self.mp
        run = subprocess.run([sys.executable, "-B", "-I", str(MODULE), action,
                              "--script", str(self.sp), "--turns-sha256", self.pin,
                              "--manifest", str(manifest), "--manifest-sha256", a.sha256(manifest),
                              *map(str, extra)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0 if ok else 1, run.stderr + run.stdout)
        return json.loads(run.stdout)

    def test_separate_qa_and_client_pin(self):
        from types import SimpleNamespace
        args = SimpleNamespace(turn=["QA101"], operation="synthetic", action="first", acceptance=True)
        report = dict(plan=[dict(turn_id="QA101")], missing=["QA101"])
        with patch.object(a, "QA_CLIENT", None), patch.object(a, "MANAGED_CLIENT", (str(MODULE), "0"*64)), patch.object(a.subprocess, "run") as run:
            with self.assertRaises(PermissionError):
                a.managed(args, report, {"QA101": {}})
            args.acceptance = False
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                a.managed(args, report, {"QA101": {}})
            run.assert_not_called()
        with self.assertRaisesRegex(ValueError, "mixed"):
            a.qa_inventory(self.m, report["plan"], None)

    def test_disabled_and_recovery(self):
        for slot in self.m["slots"]:
            slot["contract_sha256"] = "a"*64
        del self.m["slots"][1]["artifact"]
        self.update()
        self.assertEqual(self.station_cli("recover")["missing"], ["T002"])
        for verb, turn in (("first","T002"), ("batch","T002"), ("revise","T001")):
            result = self.station_cli(verb, "--operation", "fixture", "--turn", turn, ok=False)
            self.assertIn("disabled", result["error"])
        self.station_cli("first", "--operation", "fixture", "--turn", "T001", ok=False)
        self.m["slots"][1]["character_id"] = "wrong"
        self.update()
        self.station_cli("recover", ok=False)

    def test_replace_export_handoff(self):
        for slot in self.m["slots"]:
            slot["contract_sha256"] = "a"*64
        self.update()
        original = a.sha256(self.mp)
        wav(self.base/"3.wav", [1200,-1200]*8000)
        new = dict(self.m["slots"][1], artifact="3.wav", sha256=a.sha256(self.base/"3.wav"),
                   adoption_ref="a2", source_ref="s2", review_ref="r2")
        replacement = self.base/"slot.json"
        write_json(replacement,new)
        revised = self.base/"rev.json"
        options = ("--turn","T002","--replacement",replacement,"--replacement-sha256",
                   a.sha256(replacement),"--new-manifest",revised)
        self.station_cli("replace", *options)
        self.station_cli("replace", *options, ok=False)
        self.assertEqual(a.sha256(self.mp), original)
        self.assertEqual(a.read_json(revised)["slots"][0], self.m["slots"][0])
        self.assertTrue(self.station_cli("recover", manifest=revised)["complete"])
        out = self.base/"candidate"
        r = a.assemble(self.sp,revised,out,mp3_bitrate=128,turns_sha256=self.pin)
        opts = ("--output-dir",out,"--mp3-sha256",r["mp3"]["sha256"])
        result = self.station_cli("handoff", *opts, manifest=revised)
        self.assertEqual(result["master_sha256"],r["master"]["sha256"])
        self.assertTrue(math.isfinite(float(result["stream_start_seconds"])))
        self.station_cli("handoff", *opts, ok=False)

if __name__ == "__main__":
    unittest.main()
