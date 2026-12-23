"""Package approved originals byte-for-byte. No signing, network access or publication."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import wave
import stat
import zipfile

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
        "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate", "-of", "json"]))["streams"]
    if len(streams) != 1 or (streams[0]["codec_name"], streams[0]["sample_rate"],
                             streams[0]["channels"]) != ("mp3", str(rate), 1):
        raise ValueError("交付编码与母带不匹配")
    if "bitrate_kbps" in info["mp3"]:
        measured = int(streams[0].get("bit_rate", 0))
        if measured <= 0 or info["mp3"]["bitrate_kbps"] != measured / 1000:
            raise ValueError("音频回执码率与实测不符")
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


def read_selection(selection, pin):
    raw = selection.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("选版文件与父级定版摘要不符")
    spec = json.loads(raw)
    name = spec["episode"]
    if not re.fullmatch(r"[0-9]{2}-[0-9]{2}", name) or name.endswith("-00"):
        raise ValueError("完整集号应如 12-01")
    for key in ("version", "usage", "adoption"):
        if not isinstance(spec[key], str) or not spec[key].strip():
            raise ValueError(f"缺少 {key}")

    return raw, spec


def sources(selection, pin):
    raw, spec = read_selection(selection, pin)
    base = selection.resolve().parent
    name = spec["episode"]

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


def assemble(mode, selection, out, pin):
    files, index = sources(selection, pin)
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


# Only these known relative paths are portable between producers and reviewers.
# Files outside this set (including logs, scripts and private assets) never travel.
INPUTS = ("audio/master.wav", "audio/delivery.mp3", "audio/assembly-receipt.json",
          "subs/episode.srt", "subs/subtitle.json", "subs/spoken.txt", "subs/cues.json",
          "cover/original.png", "cover/manifest.json")


def bundle_paths(base, out, names):
    delivery = {name: out / "delivery" / name for name in names}
    recovery = {name: base / name for name in INPUTS}
    recovery["package/recovery.json"] = out / "recovery.json"
    recovery.update({"package/delivery/" + name: path for name, path in delivery.items()})
    return delivery, recovery


def validate_members(archive, expected):
    members = archive.infolist()
    if len(members) != len(expected) or {m.orig_filename for m in members} != set(expected):
        raise ValueError("ZIP 成员缺失、重名或超出交付范围")
    for m in members:
        if (m.filename != m.orig_filename or m.flag_bits & 1
                or stat.S_IFMT(m.external_attr >> 16) not in (0, stat.S_IFREG)
                or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError("不支持的 ZIP 条目")
    if sum(m.file_size for m in members) > 2 * 1024**3:
        raise ValueError("ZIP 展开超过 2 GiB，请核实后改用原生附件集")


def compare_archive(archive, files):
    validate_members(archive, files)
    for name, path in files.items():
        with archive.open(name) as source, path.open("rb") as expected:
            while True:
                data = source.read(1024 * 1024)
                if data != expected.read(1024 * 1024):
                    raise ValueError(f"ZIP 成员字节与原件不符 {name}")
                if not data:
                    break


def portable(selection, pin):
    spec = read_selection(selection, pin)[1]
    if (spec["audio"], spec["subtitle"], spec["cover"]) != ("audio", "subs", "cover"):
        raise ValueError("双包要求选版路径为 audio、subs、cover")
    return [spec["episode"] + ext for ext in (".mp3", ".srt", ".png")]


def check_text(base, out):
    index = json.loads((out / "recovery.json").read_bytes())
    for name, key in (("spoken.txt", "spoken_sha256"), ("cues.json", "cues_sha256")):
        if file_hash(base / "subs" / name) != index[key]:
            raise ValueError(f"{name} 与已审字幕依据不符")


def pack(selection, out, pin):
    names = portable(selection, pin)
    assemble("check", selection, out, pin)
    base = selection.resolve().parent
    delivery, recovery = bundle_paths(base, out, names)
    recovery["selection.json"] = selection
    for name in INPUTS:
        path = base / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"恢复原件缺失或存在链接 {name}")
    check_text(base, out)
    result = {}
    for label, files in (("delivery.zip", delivery), ("recovery.zip", recovery)):
        path = out / label
        with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as archive:
            for name, src in files.items():
                archive.write(src, name)
        with zipfile.ZipFile(path) as archive:
            compare_archive(archive, files)
        result[label] = file_hash(path)
    return result


def restore(recovery_zip, delivery_zip, dest, pin):
    # Never extract to supplied member paths. Rebuild the approved tree exclusively.
    with zipfile.ZipFile(recovery_zip) as archive, zipfile.ZipFile(delivery_zip) as final:
        entry = archive.getinfo("selection.json")
        if entry.file_size > 1024 * 1024:
            raise ValueError("选版文件超过 1 MiB")
        raw = archive.read(entry)
        if sha256(raw).hexdigest() != pin:
            raise ValueError("恢复包与父级选版不符")
        dest.mkdir()
        selection = dest / "selection.json"
        with selection.open("xb") as stream:
            stream.write(raw)
        names = portable(selection, pin)
        out = dest / "package"
        delivery, recovery = bundle_paths(dest, out, names)
        validate_members(archive, [*recovery, "selection.json"])
        validate_members(final, delivery)
        for folder in ("audio", "subs", "cover", "package", "package/delivery"):
            (dest / folder).mkdir()
        for name, path in recovery.items():
            with archive.open(name) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
        compare_archive(final, delivery)
        result = assemble("check", selection, out, pin)
        check_text(dest, out)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "check", "pack", "restore"))
    parser.add_argument("selection", type=Path, help="选版文件，restore 时为 recovery.zip")
    parser.add_argument("out", type=Path, help="装配目录，restore 时为全新还原目录")
    parser.add_argument("--selection-sha256", required=True, type=str.lower,
                        help="独立取自父级已确定的 selection.json 原字节摘要")
    parser.add_argument("--delivery-zip", type=Path, help="restore 时指定 delivery.zip")
    args = parser.parse_args()
    if (args.mode == "restore") != bool(args.delivery_zip):
        parser.error("仅 restore 必须提供 --delivery-zip")
    try:
        if args.mode == "restore":
            result = restore(args.selection, args.delivery_zip, args.out, args.selection_sha256)
        elif args.mode == "pack":
            result = pack(args.selection, args.out, args.selection_sha256)
        else:
            result = assemble(args.mode, args.selection, args.out, args.selection_sha256)
        print(json.dumps(result, ensure_ascii=False))
    except (KeyError, TypeError, ValueError, OSError, wave.Error, EOFError, zipfile.BadZipFile,
            subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
