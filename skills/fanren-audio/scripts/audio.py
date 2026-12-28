#!/usr/bin/env python3
"""Local-only deterministic audio preparation, checks and assembly.

Managed commands require an independently bound release. No automatic retries or grants.
"""
import argparse
import array
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import wave
from fractions import Fraction
from pathlib import Path

MAX_SECONDS = 1200
SCHEMA = "fanren.episode-audio/v1"

def fail(message):
    raise ValueError(message)

def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)

def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def textsha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def require_text(v, label):
    if not isinstance(v, str) or not v.strip():
        fail(f"{label}: expected nonempty string")
    return v

def require_int(v, label, lo=0, hi=None):
    if type(v) is not int or v < lo or (hi is not None and v > hi):
        fail(f"{label}: expected integer >= {lo}" + (f" <= {hi}" if hi is not None else ""))
    return v

def require_hash(v, label):
    if not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v):
        fail(f"{label}: expected lowercase 64-digit SHA-256")
    return v

def check_hash(path, expected):
    expected = require_hash(expected, str(path))
    actual = sha256(path)
    if actual != expected:
        fail(f"SHA-256 mismatch: {path}")
    return actual

def resolve_artifact(base, path):
    # Explicit manifest-relative paths only; no traversal, globbing or discovery.
    p = Path(require_text(path, "artifact"))
    if p.is_absolute() or ".." in p.parts:
        fail("artifact must be manifest-relative and stay inside its directory")
    b = Path(base).resolve()
    p = (b / p).resolve(strict=True)
    try:
        p.relative_to(b)
    except ValueError:
        fail("artifact resolves outside manifest directory")
    if not p.is_file():
        fail("artifact is not a file")
    return p

def pcm16(path, rate=None, channels=1, expected_hash=None):
    if expected_hash is not None:
        digest = check_hash(path, expected_hash)
    else:
        digest = sha256(path)
    with wave.open(str(path), "rb") as w:
        r, c, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        if w.getcomptype() != "NONE" or width != 2 or c != channels or (rate is not None and r != rate):
            fail(f"expected PCM16 {channels} channel(s)" + (f" at {rate} Hz" if rate else "") + f": {path}")
        require_int(r, "WAV rate", 1)
        if not 0 < n <= r * MAX_SECONDS:
            fail(f"WAV frames outside allowed episode interval: {path}")
        data = w.readframes(n)
        if len(data) != n * c * 2:
            fail(f"truncated PCM: {path}")
    if sha256(path) != digest:
        fail(f"WAV changed while reading: {path}")
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(abs(v) for v in samples)
    if peak == 0:
        fail(f"all-zero PCM: {path}")
    rms = math.sqrt(sum(v * v for v in samples) / len(samples))
    return data, samples, {
        "sha256": digest, "bytes": Path(path).stat().st_size,
        "frames": n, "sample_rate_hz": r, "channels": c,
        "bits_per_sample": 16, "duration_seconds": n / r,
        "peak_pcm16": peak, "peak_dbfs": round(20 * math.log10(peak / 32768), 4),
        "rms_dbfs": round(20 * math.log10(rms / 32768), 4),
        "rail_samples": sum(v in (-32768, 32767) for v in samples),
        "audio_judgment": "not_performed",
    }

def measure_intervals(samples, rate, detector):
    if not isinstance(detector, dict):
        fail("detector required")
    typ = detector.get("type")
    threshold = require_int(detector.get("threshold_pcm16"), "threshold_pcm16", 1, 32768)
    if typ == "sample_peak":
        first = next((i for i,x in enumerate(samples) if abs(x) >= threshold), None)
        if first is None:
            fail("no active samples at frozen detector threshold")
        last = len(samples) - next(i for i,x in enumerate(reversed(samples)) if abs(x) >= threshold)
        return first, last, 1
    elif typ in ("frame_peak", "frame_rms"):
        ms = require_int(detector.get("window_ms"), "window_ms", 1, 10000)
        # Window floor in integer frames, reported below.
        width = max(1, ms * rate // 1000)
    else:
        fail("detector.type must be sample_peak, frame_peak or frame_rms")
    first = last = None
    for start in range(0, len(samples), width):
        end = min(start + width, len(samples))
        block = samples[start:end]
        if typ == "frame_rms":
            active = sum(x*x for x in block) >= threshold * threshold * len(block)
        else:
            active = any(abs(x) >= threshold for x in block)
        if active:
            if first is None:
                first = start
            last = end
    if first is None:
        fail("no active samples at frozen detector threshold")
    return first, last, width

def pace(path, standard, units, verified_units=None, expected_hash=None, policy=None):
    """Use the original frozen unit count and measurement basis; no automatic speech review."""
    _, samples, info = pcm16(path, expected_hash=expected_hash)
    ref_units = require_int(standard.get("reference_units"), "reference_units", 1)
    ref_frames = require_int(standard.get("reference_effective_frames"), "reference_effective_frames", 1)
    ref_rate = require_int(standard.get("reference_sample_rate_hz"), "reference_sample_rate_hz", 1)
    require_text(standard.get("reference_id"), "reference_id")
    require_text(standard.get("unit"), "unit")
    units = require_int(units, "units", 1)
    if verified_units is not None:
        verified_units = require_int(verified_units, "verified_units", 1)
    policy = standard if policy is None else policy
    min_bps = require_int(policy.get("minimum_ratio_bps"), "minimum_ratio_bps", 1, 10000)
    target_min = policy.get("target_minimum_ratio_bps")
    target_max = policy.get("target_maximum_ratio_bps")
    if target_min is not None and target_max is not None:
        require_int(target_min, "target_minimum_ratio_bps", min_bps)
        require_int(target_max, "target_maximum_ratio_bps", target_min)
    elif target_min is not None or target_max is not None:
        fail("target bounds must be paired")
    start, end, window = measure_intervals(samples, info["sample_rate_hz"], standard.get("detector"))
    eff = end - start
    n = verified_units if verified_units is not None else units
    speed = Fraction(n * info["sample_rate_hz"], eff)
    refspeed = Fraction(ref_units * ref_rate, ref_frames)
    ratio_bps = (speed / refspeed) * 10000
    low = ratio_bps < min_bps
    words_complete = verified_units == units if verified_units is not None else None
    return {
        **info, "reference_id": standard["reference_id"], "unit": standard["unit"],
        "count_basis": "verified_performance" if verified_units is not None else "text_estimate",
        "frozen_units": units, "verified_units": verified_units,
        "count_matches_frozen": words_complete,
        "detector": standard["detector"], "window_frames": window,
        "active_start_frame": start, "active_end_frame_exclusive": end,
        "effective_frames": eff, "effective_seconds": eff / info["sample_rate_hz"],
        "units_per_second": float(speed), "reference_units_per_second": float(refspeed),
        "ratio_bps": round(float(ratio_bps), 3), "minimum_ratio_bps": min_bps,
        "meets_numeric_floor": not low,
        "outside_target": None if target_min is None else not target_min <= ratio_bps <= target_max,
        "max_effective_seconds_at_floor": float(Fraction(n, 1) / (refspeed * Fraction(min_bps, 10000))),
        "result": "below_numeric_floor" if low else "numeric_floor_met",
        "production_authorized": False,
        "note": "count and detector evidence supplied by caller; word/voice/seam/listening/adoption are separately reviewed",
    }

def local_levels(path, window_ms=200, expected_hash=None):
    """Actual RMS/peak windows, descriptive only. No automatic gain or clipping repair."""
    _, samples, info = pcm16(path, expected_hash=expected_hash)
    ms = require_int(window_ms, "window_ms", 10, 10000)
    width = max(1, info["sample_rate_hz"] * ms // 1000)
    windows = []
    for a in range(0, len(samples), width):
        b = min(a+width, len(samples))
        block = samples[a:b]
        peak = max(abs(x) for x in block)
        rms = math.sqrt(sum(x*x for x in block)/len(block))
        windows.append({"start_frame":a,"end_frame_exclusive":b,
                        "peak_pcm16":peak,
                        "rms_dbfs":round(20*math.log10(rms/32768),4) if rms else None,
                        "rail_samples":sum(x in (-32768,32767) for x in block)})
    return {**info,"window_ms":ms,"window_frames":width,"windows":windows,
            "note":"Low level windows can be silence, weak speech or intentional performance; no automatic adjustment or judgment."}

def load_inputs(script_path, manifest_path):
    s = read_json(script_path)
    m = read_json(manifest_path)
    if not isinstance(s, dict) or not isinstance(m, dict):
        fail("script and manifest must be JSON objects")
    if m.get("schema") != SCHEMA:
        fail("unsupported manifest schema")
    episode = require_text(s.get("episode_id"), "script.episode_id")
    version = require_text(s.get("script_version"), "script.script_version")
    if m.get("episode_id") != episode or m.get("script_version") != version:
        fail("episode/version mismatch")
    check_hash(script_path, m.get("script_sha256"))
    require_text(m.get("freeze_ref"), "freeze_ref")
    require_text(m.get("script_review_ref"), "script_review_ref")
    require_text(m.get("scope"), "scope")
    if "turns" in s and "frozen_turns" in s:
        fail("ambiguous turn source: supply only one turn list")
    turns = s.get("turns", s.get("frozen_turns"))
    if not isinstance(turns, list) or not turns:
        fail("script.turns is empty or invalid")
    seen = set()
    for t in turns:
        if not isinstance(t, dict):
            fail("turn must be object")
        ident = require_text(t.get("id"), "turn.id")
        if ident in seen:
            fail(f"duplicate turn id {ident}")
        seen.add(ident)
        require_text(t.get("character_id"), f"{ident}.character_id")
        require_text(t.get("text"), f"{ident}.text")
    if not isinstance(m.get("slots"), list):
        fail("manifest.slots must be a list")
    lookup = {}
    for slot in m["slots"]:
        if not isinstance(slot, dict):
            fail("slot must be object")
        ident = require_text(slot.get("turn_id"), "slot.turn_id")
        if ident in lookup:
            fail(f"duplicate slot {ident}")
        if ident not in seen:
            fail(f"unknown slot {ident}")
        lookup[ident] = slot
    rate = require_int(m.get("sample_rate_hz", 24000), "sample_rate_hz", 1, 192000)
    if m.get("channels", 1) != 1:
        fail("mono PCM16 only")
    return s, m, turns, lookup, rate

def inspect(script_path, manifest_path, max_seconds=MAX_SECONDS, *, turns_sha256=None):
    manifest_hash = sha256(manifest_path)
    s, m, turns, lookup, rate = load_inputs(script_path, manifest_path)
    if turns_sha256 is not None and m["script_sha256"] != require_hash(turns_sha256, "turns_sha256"):
        fail("script differs from independently selected turns SHA-256")
    require_int(max_seconds, "max_seconds", 1, MAX_SECONDS)
    rows, missing, invalid = [], [], []
    total = 0
    base = Path(manifest_path).resolve().parent
    for turn in turns:
        ident = turn["id"]
        slot = lookup.get(ident)
        if slot is None or not slot.get("artifact"):
            missing.append(ident)
            continue
        try:
            if slot.get("character_id") != turn["character_id"]:
                fail("role mismatch")
            if slot.get("text_sha256") != textsha(turn["text"]):
                fail("frozen turn text digest mismatch")
            if slot.get("stage") != "adopted":
                fail("not an adopted slot")
            require_text(slot.get("voice_version"), "voice_version")
            require_text(slot.get("adoption_ref"), "adoption_ref")
            require_text(slot.get("review_ref"), "review_ref")
            require_text(slot.get("source_ref"), "source_ref")
            path = resolve_artifact(base, slot.get("artifact"))
            digest = require_hash(slot.get("sha256"), "slot.sha256")
            _, samples, info = pcm16(path, rate=rate, expected_hash=digest)
            gap_ms = require_int(slot.get("gap_after_ms", 0), "gap_after_ms", 0, MAX_SECONDS * 1000)
            gap_frames = gap_ms * rate // 1000
            warning = []
            if info["rail_samples"]:
                warning.append("rail_samples: inspect source; numeric flag is not a listening verdict")
            if slot.get("gap_after_ms", 0):
                warning.append("explicit gap: independently review actual phrase/join")
            row = {
                "turn_id": ident, "character_id": turn["character_id"],
                "text_sha256": textsha(turn["text"]), "artifact": slot["artifact"],
                "voice_version": slot["voice_version"], "adoption_ref": slot["adoption_ref"],
                "review_ref": slot["review_ref"], "source_ref": slot["source_ref"],
                "start_frame": total, "end_frame_exclusive": total + info["frames"],
                "gap_after_frames": gap_frames, **info, "warnings": warning,
            }
            rows.append(row)
            total += info["frames"] + gap_frames
        except (ValueError, OSError, wave.Error, EOFError) as e:
            invalid.append({"turn_id": ident, "reason": str(e)})
    check_hash(script_path, m["script_sha256"])
    check_hash(manifest_path, manifest_hash)
    complete = not missing and not invalid
    within = total <= rate * max_seconds
    # A partial subtotal is never a projected final duration or a complete timeline.
    return {
        "schema": SCHEMA, "episode_id": s["episode_id"], "script_version": s["script_version"],
        "script_sha256": m["script_sha256"], "manifest_sha256": manifest_hash,
        "freeze_ref": m["freeze_ref"], "script_review_ref": m["script_review_ref"], "scope": m["scope"],
        "slot_count": len(turns), "structurally_matched": len(rows), "missing": missing,
        "invalid": invalid, "sample_rate_hz": rate, "subtotal_frames": total,
        "subtotal_seconds": total/rate, "complete": complete,
        "within_duration_cap": within if complete else None, "duration_cap_seconds": max_seconds,
        "result": "structural_match" if complete and within else "incomplete_or_invalid",
        "rows": rows,
        "review_state": "not_performed_by_tool",
        "production_authorized": False,
        "note": "References are supplied assertions; verify actual frozen, adoption, review and permission evidence at source. Rows of incomplete input are subtotals, not a final timeline.",
    }

def milliseconds(frame, rate):
    return frame * 1000 // rate

def srt_timestamp(ms):
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def ffmpeg(args):
    cmd = shutil.which("ffmpeg")
    if not cmd:
        fail("ffmpeg not available; do not substitute an unapproved codec/install")
    subprocess.run([cmd, "-nostdin", "-hide_banner", "-loglevel", "error", *args], check=True)

def probe_mp3(path, expected_frames=None):
    path = Path(path).resolve(strict=True)
    digest = sha256(path)
    source = ["-protocol_whitelist", "file", "-f", "mp3", "-i", str(path)]
    cmd = shutil.which("ffprobe")
    if not cmd:
        fail("ffprobe not available")
    result = subprocess.run([cmd, "-v", "error", "-select_streams", "a",
                             "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate:format=duration",
                             "-of", "json", *source], check=True, capture_output=True, text=True)
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    if len(streams) != 1 or streams[0]["codec_name"] != "mp3":
        fail("expected MP3 audio stream")
    if expected_frames is None:
        ffmpeg(["-xerror", *source, "-map", "0:a:0", "-f", "null", "-"])
    else:
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *source,
               "-map", "0:a:0", "-f", "s16le", "pipe:1"]
        size = 0
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
            for block in iter(lambda: proc.stdout.read(1024 * 1024), b""):
                size += len(block)
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, cmd)
        if size != expected_frames * 2 * streams[0]["channels"]:
            fail("MP3 decoded length disagrees with master")
    check_hash(path, digest)
    duration = float(data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        fail("invalid MP3 duration")
    bitrate = int(streams[0].get("bit_rate", 0))
    if bitrate <= 0:
        fail("missing MP3 stream bitrate")
    return {"sha256": digest, "bytes": path.stat().st_size, "duration_seconds": duration,
            "bitrate_kbps": bitrate / 1000,
            "sample_rate_hz": int(streams[0]["sample_rate"]), "channels": int(streams[0]["channels"]),
            "full_decode": True, "within_episode_cap": duration <= MAX_SECONDS,
            "auditory_quality": "not_performed"}

def assemble(script_path, manifest_path, output_dir, max_seconds=MAX_SECONDS, mp3_bitrate=None, draft_srt=False,
             *, turns_sha256):
    check = inspect(script_path, manifest_path, max_seconds,
                    turns_sha256=require_hash(turns_sha256, "turns_sha256"))
    if check["result"] != "structural_match":
        fail(f"assembly refused: {json.dumps({k:check[k] for k in ('missing','invalid','within_duration_cap')}, ensure_ascii=False)}")
    if mp3_bitrate is not None:
        require_int(mp3_bitrate, "mp3 bitrate (kb/s)", 32, 320)
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            fail("MP3 export requires ffmpeg and ffprobe")
    out = Path(output_dir).absolute()
    if out.exists() or out.is_symlink():
        fail("output directory already exists; inspect existing receipt instead of overwriting")
    if not out.parent.is_dir():
        fail("output parent must already exist")
    if sha256(script_path) != check["script_sha256"] or sha256(manifest_path) != check["manifest_sha256"]:
        fail("inputs changed during validation")
    s, m, turns, lookup, rate = load_inputs(script_path, manifest_path)
    base = Path(manifest_path).resolve().parent
    # Reserve this exact new directory. Inherit its approved parent ACL on Windows.
    # A failed run leaves evidence here, never recurses into a directory to clean up.
    out.mkdir(mode=0o777 if os.name == "nt" else 0o700, exist_ok=False)
    wav = out / "master.wav"
    cue_lines = []
    expected_pcm = hashlib.sha256()
    with wav.open("xb") as stream, wave.open(stream, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        for i, (row, turn) in enumerate(zip(check["rows"], turns), 1):
            if row["turn_id"] != turn["id"] or row["text_sha256"] != textsha(turn["text"]):
                fail("input changed during assembly")
            p = resolve_artifact(base, row["artifact"])
            data, _, info = pcm16(p, rate=rate, expected_hash=row["sha256"])
            if info["frames"] != row["frames"]:
                fail("frame count changed during assembly")
            writer.writeframesraw(data)
            expected_pcm.update(data)
            gap_bytes = b"\0" * (row["gap_after_frames"] * 2)
            writer.writeframesraw(gap_bytes)
            expected_pcm.update(gap_bytes)
            if draft_srt:
                start = milliseconds(row["start_frame"], rate)
                end = milliseconds(row["end_frame_exclusive"], rate)
                if end <= start:
                    fail("short slot not representable by whole-ms SRT")
                # Full adopted turn interval, including natural silence; draft for subtitle reviewer.
                if "\n\n" in turn["text"] or "\r" in turn["text"]:
                    fail("turn contains ambiguous SRT separator; supply reviewed subtitle line mapping")
                cue_lines.append(f"{i}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{turn['text']}\n")
    data, _, wav_info = pcm16(wav, rate=rate)
    if hashlib.sha256(data).hexdigest() != expected_pcm.hexdigest() or wav_info["frames"] != check["subtotal_frames"]:
        fail("master PCM does not match selected source PCM plus explicit gaps")
    if wav_info["duration_seconds"] > max_seconds:
        fail("master duration exceeded")
    result = {**check, "result": "assembled_candidate", "playback_origin_frame": 0,
              "master": {**wav_info, "path": "master.wav", "pcm_sha256": expected_pcm.hexdigest()}}
    if draft_srt:
        srt = out / "turn-timeline.draft.srt"
        with srt.open("xb") as stream:
            stream.write("\n".join(cue_lines).encode("utf-8"))
        result["subtitle_draft"] = dict(path=srt.name, sha256=sha256(srt), cue_count=len(turns),
            method="actual_full_turn_sample_boundaries", status="requires_sync_and_text_review")
    if mp3_bitrate is not None:
        mp3 = out / "delivery.mp3"
        ffmpeg(["-n", "-i", str(wav), "-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", f"{mp3_bitrate}k", str(mp3)])
        media = probe_mp3(mp3, expected_frames=check["subtotal_frames"])
        if media["sample_rate_hz"] != rate or media["channels"] != 1:
            fail("MP3 sample format differs from master")
        if media["duration_seconds"] > max_seconds:
            fail("actual encoded MP3 duration exceeds cap; revise authorized input, do not accelerate")
        if media["bitrate_kbps"] != mp3_bitrate:
            fail(f"MP3 bitrate mismatch: requested {mp3_bitrate} kb/s, measured "
                 f"{media['bitrate_kbps']:g} kb/s; no completion receipt")
        result["mp3"] = {**media, "path": mp3.name,
                         "timeline_note": "MP3 encoder delay/padding and delivery playback origin need review"}
    if sha256(script_path) != check["script_sha256"] or sha256(manifest_path) != check["manifest_sha256"]:
        fail("inputs changed during assembly")
    # The receipt is the last file. Recheck the delivered bytes before writing it.
    for key in ("master", "mp3", "subtitle_draft"):
        if key in result:
            check_hash(out / result[key]["path"], result[key]["sha256"])
    receipt = out / "assembly-receipt.json"
    encoded = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with receipt.open("xb") as dest:
        dest.write(encoded)
    if receipt.read_bytes() != encoded:
        fail("incomplete receipt; retain the output for reconciliation")
    return result

def verify(script_path, manifest_path, output_dir, mp3_sha256, max_seconds=MAX_SECONDS, *, turns_sha256):
    """Recompute from independent inputs without re-encoding or writing files."""
    out = Path(output_dir)
    receipt = read_json(resolve_artifact(out, "assembly-receipt.json"))
    check = inspect(script_path, manifest_path, max_seconds,
                    turns_sha256=require_hash(turns_sha256, "turns_sha256"))
    if check["result"] != "structural_match":
        fail("incomplete, invalid or overlength sources")
    check["result"] = "assembled_candidate"
    check["playback_origin_frame"] = 0
    if any(receipt.get(k) != v for k, v in check.items()):
        fail("receipt timeline or original input mismatch")
    rate = check["sample_rate_hz"]
    _, _, turns, _, _ = load_inputs(script_path, manifest_path)
    base = Path(manifest_path).resolve().parent
    master = resolve_artifact(out, "master.wav")
    raw, samples, info = pcm16(master, rate=rate)
    del samples
    if receipt["master"] != dict(info, path="master.wav", pcm_sha256=hashlib.sha256(raw).hexdigest()):
        fail("master receipt differs")
    cues = []
    offset = 0
    for number, (row, turn) in enumerate(zip(check["rows"], turns), 1):
        clip, _, _ = pcm16(resolve_artifact(base, row["artifact"]), rate, expected_hash=row["sha256"])
        end = offset + len(clip)
        if raw[offset:end] != clip:
            fail(f"master differs at {row['turn_id']}")
        offset = end + row["gap_after_frames"] * 2
        if any(raw[end:offset]):
            fail("non-silent gap")
        if "subtitle_draft" in receipt:
            begin_ms = srt_timestamp(milliseconds(row["start_frame"], rate))
            end_ms = srt_timestamp(milliseconds(row["end_frame_exclusive"], rate))
            cues.append(f"{number}\n{begin_ms} --> {end_ms}\n{turn['text']}\n")
    if offset != len(raw):
        fail("wrong master length")
    if "subtitle_draft" in receipt:
        draft = resolve_artifact(out, "turn-timeline.draft.srt")
        if (draft.read_bytes() != "\n".join(cues).encode("utf-8") or
                receipt["subtitle_draft"] != dict(path=draft.name, sha256=sha256(draft),
                    cue_count=len(turns), method="actual_full_turn_sample_boundaries",
                    status="requires_sync_and_text_review")):
            fail("draft timeline mismatch")
    elif (out / "turn-timeline.draft.srt").exists():
        fail("unlisted draft subtitle")
    mp3 = resolve_artifact(out, "delivery.mp3")
    check_hash(mp3, mp3_sha256)
    media = probe_mp3(mp3, expected_frames=check["subtotal_frames"])
    if (media["sha256"] != mp3_sha256 or media["sample_rate_hz"] != rate or media["channels"] != 1
            or media["duration_seconds"] > max_seconds or receipt["mp3"]["path"] != mp3.name
            or any(receipt["mp3"].get(k) != v for k, v in media.items())):
        fail("MP3 differs from receipt or required format")
    check_hash(script_path, check["script_sha256"])
    check_hash(manifest_path, check["manifest_sha256"])
    return {"result":"verified_files", "mp3_sha256":mp3_sha256, "master_sha256":info["sha256"],
            "frames":check["subtotal_frames"], "production_authorized":False,
            "review_state":"not_performed_by_tool"}


# Installed by the reviewed host release only. No user-selected executable,
# environment fallback or authorization in a material manifest.
CLIENT = (str(Path(__file__).resolve().with_name("qa_client.py")),
          "de5fb2da0c381ba971fe4ad7d3b3760292ad7d221f85e0d5ad0f0b8d8885fdb1")

class ClientStopped(ValueError):
    """Only bounded diagnostic fields from the pinned client are reportable."""

    def __init__(self, operation, code, diagnostic):
        super().__init__("STOP UNKNOWN: reconcile original operation "+operation+"; do not retry")
        self.client = {"exit": code}
        if not isinstance(diagnostic, dict):
            return
        kind = diagnostic.get("error")
        if kind in ("PermissionError", "ValueError", "KeyError", "TypeError", "OSError",
                    "OperationalError", "IntegrityError", "DatabaseError", "JSONDecodeError",
                    "TimeoutExpired", "CalledProcessError", "FileNotFoundError", "KeyboardInterrupt"):
            self.client["error"] = kind
        lines = diagnostic.get("lines")
        if isinstance(lines, list) and all(type(n) is int and 0 < n < 10000 for n in lines):
            self.client["lines"] = lines[-4:]
        for key in ("sqlite_errorcode", "winerror", "returncode"):
            value = diagnostic.get(key)
            if type(value) is int and -(2**31) <= value < 2**32:
                self.client[key] = value


def invoke_client(request, recovery=False):
    exe,pin = CLIENT
    check_hash(exe,pin)
    cmd = [sys.executable,"-B","-I","-S",exe]
    if recovery:
        cmd.append("--receipt")
    try:
        raw = subprocess.run(cmd,input=json.dumps(request).encode(),stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL,timeout=1800)
        try:
            reply = json.loads(raw.stdout)
        except (ValueError, UnicodeError):
            raise ClientStopped(request["operation"], raw.returncode, {"error": "JSONDecodeError"}) from None
        if raw.returncode and reply.get("state")=="disabled":
            raise PermissionError("disabled")
        if raw.returncode:
            raise ClientStopped(request["operation"], raw.returncode, reply.get("diagnostic"))
        if recovery:
            if (reply["state"]!="evidence_only" or reply["retry_permitted"] is not False
                    or reply["operation"]!=request["operation"]):
                fail("wrong receipt")
            require_hash(reply["wav_sha256"],"original WAV")
        else:
            echoed = reply["request"]
            require_text(echoed["turns"][0].pop("variant"),"variant")
            if echoed!=request or reply["state"]!="returned" or reply["pending"] is not False:
                fail("wrong response")
        receipt = require_text(reply["receipt_ref"],"original receipt")
    except ClientStopped:
        raise
    except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError,subprocess.SubprocessError,KeyboardInterrupt) as exc:
        if isinstance(exc, PermissionError) and exc.args == ("disabled",):
            raise
        raise ClientStopped(request["operation"], getattr(exc, "returncode", None),
                            {"error": type(exc).__name__, "winerror": getattr(exc,"winerror",None)}) from None
    return reply if recovery else dict(result="receipt_only",operation=request["operation"],
                                        receipt_ref=receipt,production_authorized=False)


def inventory(args):
    script, manifest = args.script, args.manifest
    check_hash(script, args.turns_sha256)
    check_hash(manifest, args.manifest_sha256)
    _, m, turns, slots, _ = load_inputs(script, manifest)
    result = inspect(script, manifest, args.max_seconds, turns_sha256=args.turns_sha256)
    if result["invalid"]:
        fail(str(result["invalid"]))
    plan = []
    for t in turns:
        ident = t["id"]
        slot = slots[ident]
        if (slot["character_id"] != t["character_id"] or
                slot["text_sha256"] != textsha(t["text"])):
            fail("wrong role or text: " + ident)
        plan.append(dict(turn_id=ident, character_id=t["character_id"],
                         text_sha256=slot["text_sha256"],
                         voice_version=require_text(slot["voice_version"], "voice_version"),
                         contract_sha256=require_hash(slot["contract_sha256"], "contract")))
    check_hash(manifest, args.manifest_sha256)

    result["plan"] = plan
    return result, m, slots


def managed(args, report, slots):
    ids = args.turn
    if len(set(ids)) != len(ids) or (args.action != "batch" and len(ids) != 1):
        fail("invalid turn selection")
    selected = [row for row in report["plan"] if row["turn_id"] in ids]
    if [row["turn_id"] for row in selected] != ids:
        fail("unknown or unordered selection")
    for row in selected:
        ident = row["turn_id"]
        if (ident in report["missing"]) == (args.action == "revise"):
            fail("record only missing turns; revise only existing audio")
        row["prior_sha256"] = slots[ident].get("sha256")
    op = require_text(args.operation, "original operation")
    if len(selected)!=1:
        fail("one independently authorized operation per turn")
    return invoke_client(dict(acceptance_sha256=sha256(args.acceptance) if args.acceptance else None,
                               schema="fanren.audio-request/v1",action=args.action,operation=op,
                               script_sha256=args.turns_sha256,manifest_sha256=args.manifest_sha256,turns=selected))


def station(args):
    report, m, slots = inventory(args)
    if args.action == "recover":
        return report
    if args.action in ("first", "batch", "revise"):
        return managed(args, report, slots)
    if args.action == "replace":
        path = Path(args.manifest)
        check_hash(args.replacement, args.replacement_sha256)
        new = read_json(args.replacement)
        check_hash(args.replacement, args.replacement_sha256)
        old = slots[args.turn]
        if args.acceptance and old.get("artifact"):
            variants = {r["variant"] for r in read_json(args.acceptance)["items"] if r["turn"]==args.turn}
            if len(variants)<2:
                fail("no revision in acceptance plan")
        for key in ("turn_id", "text_sha256", "character_id", "voice_version", "contract_sha256"):
            if new[key] != old[key]:
                fail("replacement changed " + key)
        if old.get("artifact") and (old["artifact"] == new["artifact"] or old["sha256"] == new["sha256"]):
            fail("preserve previous take")
        for key in ("source_ref", "review_ref", "adoption_ref"):
            if old.get(key) and old[key] == new[key]:
                fail("stale " + key)
        if new.get("stage") != "adopted" or not new.get("artifact"):
            fail("missing adopted replacement")
        m["slots"][m["slots"].index(old)] = new
        out = Path(args.new_manifest)
        if out.resolve().parent != path.resolve().parent:
            fail("keep manifest beside original")
        with out.open("x", encoding="utf8") as f:
            json.dump(m, f, ensure_ascii=False, indent=2)
        checked = inspect(args.script, out, args.max_seconds, turns_sha256=args.turns_sha256)
        if checked["invalid"] or args.turn in checked["missing"]:
            fail("invalid candidate; quarantine new manifest")
        return checked
    out = Path(args.output_dir)
    verified = verify(args.script, args.manifest, out, args.mp3_sha256, args.max_seconds,
                      turns_sha256=args.turns_sha256)
    mp3 = out / "delivery.mp3"
    start = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
                                     "-show_entries", "stream=start_time", "-of", "csv=p=0",
                                     str(mp3.resolve())], text=True).strip()
    if not math.isfinite(float(start)):
        fail("unknown MP3 origin")
    check_hash(mp3, args.mp3_sha256)
    check_hash(args.manifest, args.manifest_sha256)
    return dict(verified, stream_start_seconds=start, inventory=report,
                receipt_sha256=sha256(out / "assembly-receipt.json"))


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="action", required=True)
    w = subs.add_parser("wav", help="inspect actual PCM16 WAV")
    w.add_argument("path")
    w.add_argument("--rate", type=int)
    w.add_argument("--sha256")
    q = subs.add_parser("pace", help="compare actual WAV effective frames to frozen reference")
    q.add_argument("--wav", required=True); q.add_argument("--standard", required=True)
    q.add_argument("--policy"); q.add_argument("--units", type=int, required=True)
    q.add_argument("--verified-units", type=int); q.add_argument("--sha256")
    l = subs.add_parser("levels", help="measure actual local RMS/peak windows")
    l.add_argument("path"); l.add_argument("--window-ms", type=int, default=200); l.add_argument("--sha256")
    r = subs.add_parser("mp3", help="probe and fully decode an existing MP3")
    r.add_argument("path"); r.add_argument("--sha256")
    subs.add_parser("receipt").add_argument("--operation",required=True)
    actions = ("recover", "first", "batch", "revise", "replace", "handoff")
    for action in ("check", "assemble", "verify", *actions):
        x=subs.add_parser(action)
        x.add_argument("--script", required=True); x.add_argument("--manifest", required=True)
        x.add_argument("--turns-sha256", required=action != "check",
                       help="independent SHA-256 of selected script file (required for assembly and verification)")
        x.add_argument("--max-seconds", type=int, default=MAX_SECONDS)
        if action in actions:
            x.add_argument("--manifest-sha256", required=True)
            x.add_argument("--acceptance")
        if action in ("first", "batch", "revise"):
            x.add_argument("--operation", required=True)
            x.add_argument("--turn", required=True, action="append")
        if action == "replace":
            for name in ("turn", "replacement", "replacement-sha256", "new-manifest"):
                x.add_argument("--"+name, required=True)
        if action in ("assemble", "verify", "handoff"):
            x.add_argument("--output-dir", required=True)
        if action in ("verify", "handoff"):
            x.add_argument("--mp3-sha256", required=True)
        if action == "assemble":
            x.add_argument("--draft-srt", action="store_true", help="also export a provisional turn-boundary SRT")
            x.add_argument("--mp3-bitrate", type=int, help="optional, authorized local MP3 export kb/s")
    a=p.parse_args()
    try:
        if a.action=="receipt":
            v=invoke_client(dict(operation=a.operation),True)
        elif a.action in actions:
            v=station(a)
        elif a.action=="wav":
            v=pcm16(a.path,rate=a.rate,expected_hash=a.sha256)[2]
        elif a.action=="pace":
            v=pace(a.wav,read_json(a.standard),a.units,a.verified_units,a.sha256,
                   read_json(a.policy) if a.policy else None)
        elif a.action=="levels":
            v=local_levels(a.path,a.window_ms,a.sha256)
        elif a.action=="mp3":
            if a.sha256:
                check_hash(a.path,a.sha256)
            v=probe_mp3(a.path)
        elif a.action=="verify":
            v=verify(a.script,a.manifest,a.output_dir,a.mp3_sha256,a.max_seconds,turns_sha256=a.turns_sha256)
        elif a.action=="check":
            v=inspect(a.script,a.manifest,a.max_seconds,turns_sha256=a.turns_sha256)
        else:
            v=assemble(a.script,a.manifest,a.output_dir,a.max_seconds,a.mp3_bitrate,a.draft_srt,turns_sha256=a.turns_sha256)
        print(json.dumps(v,ensure_ascii=False,indent=2))
        return 1 if (a.action=="check" and v["result"]!="structural_match") or (
            a.action=="pace" and (not v["meets_numeric_floor"] or v["count_matches_frozen"] is False)) or (
            a.action=="mp3" and not v["within_episode_cap"]) else 0
    except (ValueError, OSError, TypeError, KeyError, wave.Error, EOFError, subprocess.CalledProcessError) as e:
        print(json.dumps({"result":"error","error":str(e),"production_authorized":False},ensure_ascii=False))
        return 1

if __name__ == "__main__":
    raise SystemExit(cli())
