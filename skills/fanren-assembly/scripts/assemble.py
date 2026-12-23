"""Package approved originals byte-for-byte. No signing, publication or recovery writes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import wave

from PIL import Image

def file_hash(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sound(master, mp3, info):
    rate, frames = info["sample_rate_hz"], info["subtotal_frames"]
    if (info["result"] != "assembled_candidate" or info["complete"] is not True
            or info["playback_origin_frame"] != 0 or type(rate) is not int or type(frames) is not int
            or not 0 < rate <= 192000 or not 0 < frames <= 1200 * rate):
        raise ValueError("音频未齐、起点不符或时长越界")
    with wave.open(str(master), "rb") as w:
        if (w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()) != (rate, frames, 1, 2):
            raise ValueError("母带格式或长度不符")
        for start in range(0, frames, rate):
            n = min(rate, frames-start)
            if len(w.readframes(n)) != n*2:
                raise ValueError("母带截断")
    args = ["-v", "error", "-protocol_whitelist", "file", "-f", "mp3", "-i", str(mp3)]
    streams = json.loads(subprocess.check_output(["ffprobe", *args, "-select_streams", "a",
        "-show_entries", "stream=codec_name,sample_rate,channels", "-of", "json"]))["streams"]
    if len(streams) != 1 or (streams[0]["codec_name"], streams[0]["sample_rate"],
                             streams[0]["channels"]) != ("mp3", str(rate), 1):
        raise ValueError("交付编码与母带不匹配")
    # Count actual gapless decoded frames, not the padded container duration.
    with subprocess.Popen(["ffmpeg", "-nostdin", "-xerror", *args, "-map", "0:a:0",
                           "-f", "s16le", "pipe:1"], stdout=subprocess.PIPE) as proc:
        count = 0
        for block in iter(lambda: proc.stdout.read(65536), b""):
            count += len(block)
            if count > frames*2:
                proc.kill()
                raise ValueError("解码帧数超过母带")
        if proc.wait() or count != frames*2:
            raise ValueError("MP3 解码失败或与母带不同长")


def sources(selection):
    raw = selection.read_bytes()
    spec = json.loads(raw)
    base = selection.resolve().parent
    name = spec["episode"]
    if not re.fullmatch(r"[0-9]{2}-[0-9]{2}", name) or name.endswith("-00"):
        raise ValueError("完整集号应如 12-01")
    for key in ("version", "usage", "adoption"):
        if not isinstance(spec[key], str) or not spec[key].strip():
            raise ValueError(f"缺少 {key}")

    def take(folder, filename):
        path = Path(folder) / filename
        target = (base / path).resolve(strict=True)
        if path.anchor or not target.is_relative_to(base) or not target.is_file():
            raise ValueError(f"{filename} 不在本集目录内")
        return target

    receipt = take(spec["audio"], "assembly-receipt.json")
    mp3 = take(spec["audio"], "delivery.mp3")
    master = take(spec["audio"], "master.wav")
    png = take(spec["cover"], "original.png")
    cover_raw = take(spec["cover"], "manifest.json").read_bytes()
    sub_raw = take(spec["subtitle"], "subtitle.json").read_bytes()
    if (sha256(cover_raw).hexdigest() != spec["cover_manifest_sha256"]
            or sha256(sub_raw).hexdigest() != spec["subtitle_receipt_sha256"]):
        raise ValueError("封面清单或字幕回执与采用依据不符")
    cover, sub = json.loads(cover_raw), json.loads(sub_raw)
    srt = take(spec["subtitle"], "episode.srt")
    audio_raw = receipt.read_bytes()
    if sha256(audio_raw).hexdigest() != spec["receipt_sha256"]:
        raise ValueError("音频回执与采用依据不符")
    info = json.loads(audio_raw)
    files = {"mp3": mp3, "srt": srt, "png": png}
    if any(x["episode_id"] != name for x in (cover, sub, info)):
        raise ValueError("集号不一致")
    pins = {"mp3": info["mp3"]["sha256"], "srt": sub["srt_sha256"],
            "png": cover["files"]["original.png"]["sha256"]}
    for ext, path in files.items():
        if file_hash(path) != pins[ext] or pins[ext] != spec[ext+"_sha256"]:
            raise ValueError(f"{ext} 与交件或原卡选版不符")
    if (not srt.stat().st_size or sub["result"] != "technical_only" or
            any(not re.fullmatch(r"[a-f0-9]{64}", sub[k]) for k in ("spoken_sha256", "cues_sha256"))):
        raise ValueError("缺字幕或有效的校时依据")
    if (sub["mp3_sha256"] != pins["mp3"] or sub["timeline_sha256"] != spec["receipt_sha256"]
            or sub["frames"] != info["subtotal_frames"] or sub["sample_rate_hz"] != info["sample_rate_hz"]):
        raise ValueError("字幕所用音轨或时轴不匹配")
    if file_hash(master) != info["master"]["sha256"]:
        raise ValueError("母带或音频回执已变更")
    sound(master, mp3, info)
    with Image.open(png) as image:
        if image.format != "PNG" or image.is_animated or image.width != image.height or image.width < 320:
            raise ValueError("需要高清方形单帧 PNG")
        image.load()
    index = dict(selection_sha256=sha256(raw).hexdigest(), selection=spec,
                 sample_rate=info["sample_rate_hz"], frames=info["subtotal_frames"],
                 master_sha256=info["master"]["sha256"], spoken_sha256=sub["spoken_sha256"],
                 cues_sha256=sub["cues_sha256"], cover_version=cover["artifact_version"],
                 script_version=info["script_version"], status="technical_check_only",
                 delivery={name+"."+ext: pins[ext] for ext in files})
    return {name+"."+ext: path for ext, path in files.items()}, index


def assemble(mode, selection, out):
    files, index = sources(selection)
    delivery = out / "delivery"
    manifest = out / "recovery.json"
    if mode == "build":
        out.mkdir()
        delivery.mkdir()
        for name, src in files.items():
            with src.open("rb") as source, (delivery / name).open("xb") as dest:
                shutil.copyfileobj(source, dest)
    elif mode != "check":
        raise ValueError("未知操作")
    if out.is_symlink() or delivery.is_symlink() or set(delivery.iterdir()) != {delivery / n for n in files}:
        raise ValueError("交付目录应仅含同名三件")
    for name, expected in index["delivery"].items():
        dst = delivery / name
        if not dst.is_file() or dst.is_symlink() or file_hash(dst) != expected:
            raise ValueError(f"交付文件与选版不符 {name}")
    if mode == "build":
        with manifest.open("x", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)
    if manifest.is_symlink() or json.loads(manifest.read_bytes()) != index:
        raise ValueError("恢复索引与选版不符")
    return index["delivery"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "check"))
    parser.add_argument("selection", type=Path)
    parser.add_argument("out", type=Path)
    try:
        print(json.dumps(assemble(**vars(parser.parse_args())), ensure_ascii=False))
    except (KeyError, TypeError, ValueError, OSError, wave.Error, EOFError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
