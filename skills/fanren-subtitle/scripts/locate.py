"""Read-only phrase evidence. All coordinates are absolute 24 kHz frames."""
import argparse
from array import array
from difflib import SequenceMatcher
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import wave

from timeline import timing, render, receipt

RATE = 24000
STEP = RATE // 100


def run(command, timeout):
    result = subprocess.run(command, stdout=subprocess.PIPE, timeout=timeout, check=True,
                            stdin=subprocess.DEVNULL)
    return result.stdout


def decode(ffmpeg, path):
    data = run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                "-f", "mp3", "-i", str(path),
                "-map", "0:a:0", "-t", "1201", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"], 120)
    with wave.open(io.BytesIO(data)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError("需要原生 24 kHz 单声道")
        samples = array("h", wav.readframes(len(data) // 2))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def clean(text):
    return "".join(c.lower() for c in text if c.isalnum())


def recognize(recognizer, pcm):
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, [v / 32768 for v in pcm])
    recognizer.decode_stream(stream)
    result = stream.result
    if not result.tokens or len(result.tokens) != len(result.timestamps):
        raise ValueError("整轨缺 token 或时间戳不匹配")
    anchors = []
    for token, seconds in zip(result.tokens, result.timestamps):
        frame = round(seconds * RATE)
        if not 0 <= frame < len(pcm) or (anchors and frame < anchors[-1][1]):
            raise ValueError(f"整轨 token 时间越界或倒序")
        anchors.append([token, frame])
    return anchors


def activity(pcm, left, right):
    # 10 ms RMS, merge adjacent active bins only. Ranges are half-open.
    bands = {db: [] for db in (-50, -40, -30)}
    for a in range(left, right, STEP):
        b = min(a + STEP, right)
        rms = math.sqrt(sum(v*v for v in pcm[a:b]) / (b-a)) / 32768
        for db, spans in bands.items():
            if rms >= 10 ** (db / 20):
                if spans and spans[-1][1] == a:
                    spans[-1][1] = b
                else:
                    spans.append([a, b])
    return bands


def evidence(parts, anchors, pcm):
    expected = "".join(clean(text) for _, _, text in parts)
    observed = "".join(clean(token) for token, _ in anchors)
    frames = [frame for token, frame in anchors for _ in clean(token)]
    if not observed:
        raise ValueError(f"整轨 无可核对 token")
    aligned = [None] * len(expected)
    for i, j, size in SequenceMatcher(None, expected, observed, autojunk=False).get_matching_blocks():
        aligned[i:i+size] = frames[j:j+size]
    windows = []
    offset = 0
    bands = activity(pcm, 0, len(pcm))
    for a, b, text in parts:
        length = len(clean(text))
        matched = aligned[offset:offset+length]
        offset += length
        flags = []
        if not matched or None in matched:
            flags.append("unmatched")
        if any(t is not None and not a <= t < b for t in matched):
            flags.append("anchor_outside")
        if not any(x < b and y > a for x, y in bands[-50]):
            flags.append("quiet")
        windows.append(dict(text=text, display=[a, b], anchors=matched, flags=flags))
    return dict(tokens=anchors, active_dbfs=bands, windows=windows, sense_diff=expected != observed)


def locate(args):
    source = args.spoken.read_bytes()
    info, sheet = timing(source, args.audio, spoken_sha256=args.spoken_sha256,
                         receipt_sha256=args.receipt_sha256)
    path = (args.audio / "delivery.mp3").resolve()
    if (args.mode != "check" and info["sample_rate_hz"] != RATE) or info["mp3"]["sha256"] != args.mp3_sha256:
        raise ValueError("原卡 MP3 摘要或采样率不符")
    raw = args.cues.read_bytes()
    edited = json.loads(raw)
    srt = render(source, info, sheet, edited)
    if args.srt and args.srt.read_bytes() != srt:
        raise ValueError("SRT 与本版口播和校时表不一致")

    report = dict(spoken_sha256=args.spoken_sha256, receipt_sha256=args.receipt_sha256,
                  mp3_sha256=args.mp3_sha256, cues_sha256=sha256(raw).hexdigest(),
                  sample_rate_hz=info["sample_rate_hz"], frames=info["subtotal_frames"], mode=args.mode)
    if args.srt:
        report["srt_sha256"] = sha256(srt).hexdigest()
        check = receipt(info, args.spoken_sha256, args.receipt_sha256, raw, srt)
        if json.loads(args.subtitle_receipt.read_bytes()) != check:
            raise ValueError("字幕回执与重算结果不符")
    if args.mode == "check":
        return report
    pcm = decode(args.ffmpeg, path)
    if len(pcm) != report["frames"]:
        raise ValueError(f"解码帧数 {len(pcm)} 与回执 {report['frames']} 不符")
    parts = [part for key in sheet["turns"] for part in edited["turns"][key]]
    if args.mode == "speech":
        import sherpa_onnx
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=args.sense_model, tokens=args.tokens, language="zh", use_itn=False,
            num_threads=1, provider="cpu")
        qwen = run([args.mtmd, "-m", args.model, "--mmproj", args.mmproj,
                    "--no-mmproj-offload", "-ngl", "0", "-t", "6", "-c", "2048",
                    "-n", "320", "--temp", "0", "--audio", str(path),
                    "-p", "请逐字转写整段中文语音，仅输出转写正文。"], args.timeout).decode().strip()
        if not clean(qwen):
            raise ValueError("Qwen 无有效输出")
        report.update(qwen_stdout=qwen, qwen_diff=clean(qwen) != clean(source.decode("utf-8-sig")))
        report.update(evidence(parts, recognize(recognizer, pcm), pcm))
    else:
        report.update(active_dbfs=activity(pcm, 0, len(pcm)), display=parts)
    report["turn_ids"] = [k for k in sheet["turns"] for _ in edited["turns"][k]]
    if sha256(path.read_bytes()).hexdigest() != args.mp3_sha256:
        raise ValueError("取证期间音轨变化")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("spoken", "audio", "cues"):
        p.add_argument(name, type=Path)
    for name in ("spoken", "receipt", "mp3"):
        p.add_argument("--" + name + "-sha256", type=str.lower, required=True)
    p.add_argument("--ffmpeg")
    p.add_argument("--mode", choices=("speech", "tone", "check"), default="speech")
    p.add_argument("--timeout", type=int, default=600, help="Qwen timeout in seconds")
    for name in ("mtmd", "model", "mmproj", "sense-model", "tokens"):
        p.add_argument("--" + name)
    p.add_argument("--srt", type=Path)
    p.add_argument("--subtitle-receipt", type=Path)
    args = p.parse_args()
    if args.mode == "check" and not args.srt:
        p.error("check requires --srt and --subtitle-receipt")
    if args.mode != "check" and not args.ffmpeg:
        p.error("speech and tone require --ffmpeg")
    if bool(args.srt) != bool(args.subtitle_receipt):
        p.error("--srt and --subtitle-receipt must be supplied together")
    if args.mode == "speech" and not all((args.mtmd, args.model, args.mmproj, args.sense_model, args.tokens)):
        p.error("speech requires --mtmd --model --mmproj --sense-model --tokens")
    print(json.dumps(locate(args)))


if __name__ == "__main__":
    main()
