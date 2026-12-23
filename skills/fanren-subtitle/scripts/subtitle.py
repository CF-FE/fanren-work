"""Build SRT from the actual selected track and audit its sample-aligned cue sheet."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from check_srt import check


def stamp(ms):
    minutes, tail = divmod(ms, 60000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{tail // 1000:02},{tail % 1000:03}"


def timing(source, track, *, spoken_sha256, receipt_sha256):
    raw = (track / "assembly-receipt.json").read_bytes()
    if sha256(source).hexdigest() != spoken_sha256 or sha256(raw).hexdigest() != receipt_sha256:
        raise ValueError("纯口播或音轨回执与定版不符")
    info = json.loads(raw)
    lines = source.decode("utf-8-sig").splitlines()
    rate, frames = info["sample_rate_hz"], info["subtotal_frames"]
    if (info["result"] != "assembled_candidate" or info["complete"] is not True
            or not lines or len(lines) != len(info["rows"]) or len(lines) != info["slot_count"]
            or type(rate) is not int or rate <= 0 or type(frames) is not int
            or not 0 < frames <= 1200 * rate or info["playback_origin_frame"] != 0):
        raise ValueError("需要完整的从零起算的合成回执和逐轮口播")
    path = track / "delivery.mp3"
    digest = sha256(path.read_bytes()).hexdigest()
    if digest != info["mp3"]["sha256"] or info["mp3"]["sample_rate_hz"] != rate:
        raise ValueError("音轨与回执不符")
    sheet = {"timeline_sha256": sha256(raw).hexdigest(), "turns": {}}
    last = 0
    for row, text in zip(info["rows"], lines):
        key = row["turn_id"]
        a, b, gap = row["start_frame"], row["end_frame_exclusive"], row["gap_after_frames"]
        if (not isinstance(key, str) or not key or key in sheet["turns"] or not text.strip()
                or sha256(text.encode()).hexdigest() != row["text_sha256"]
                or any(type(n) is not int for n in (a, b, gap))
                or gap < 0 or a != last or not a < b <= frames or b-a != row["frames"]):
            raise ValueError(f"{key} 话轮、正文或采样范围不符")
        sheet["turns"][key] = [[a, b, text]]
        last = b + gap
    if last != frames:
        raise ValueError("末轮与总帧数不符")
    return info, sheet


def render(source, info, original, edited):
    if (edited["timeline_sha256"] != original["timeline_sha256"]
            or set(edited["turns"]) != set(original["turns"])):
        raise ValueError("校时表已换轨或话轮集合不同")
    rate = info["sample_rate_hz"]
    cues = []
    for key, ((left, right, spoken),) in original["turns"].items():
        parts = edited["turns"][key]
        if not isinstance(parts, list) or not parts:
            raise ValueError(f"{key} 缺字幕")
        joined = ""
        for start, end, text in parts:
            if (type(start) is not int or type(end) is not int or not left <= start < end <= right
                    or not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1 or "\n" in text or "\r" in text):
                raise ValueError(f"{key} 校时范围或文本无效")
            a, b = start * 1000 // rate, end * 1000 // rate
            cues.append(f"{len(cues)+1}\n{stamp(a)} --> {stamp(b)}\n{text}")
            joined += text
            left = end
        if joined != spoken:
            raise ValueError(f"{key} 正文与纯口播不符")
    srt = "\n\n".join(cues) + "\n"
    check(source.decode("utf-8-sig"), srt, info["subtotal_frames"] * 1000 // rate)
    return srt.encode("utf-8")


def verify(spoken, track, cues, srt, build=False, *, spoken_sha256, receipt_sha256):
    source = spoken.read_bytes()
    info, original = timing(source, track, spoken_sha256=spoken_sha256, receipt_sha256=receipt_sha256)
    cue_bytes = cues.read_bytes()
    data = render(source, info, original, json.loads(cue_bytes))
    if build:
        with srt.open("xb") as f:
            f.write(data)
    if srt.read_bytes() != data:
        raise ValueError("SRT 与本版口播和校时表不一致")
    return {"episode_id": info["episode_id"], "spoken_sha256": sha256(source).hexdigest(),
            "mp3_sha256": info["mp3"]["sha256"], "sample_rate_hz": info["sample_rate_hz"],
            "frames": info["subtotal_frames"], "result": "technical_only",
            "cues_sha256": sha256(cue_bytes).hexdigest(), "srt_sha256": sha256(data).hexdigest(),
            "timeline_sha256": original["timeline_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["draft", "build", "check"])
    parser.add_argument("spoken", type=Path)
    parser.add_argument("track", type=Path)
    parser.add_argument("cues", type=Path)
    parser.add_argument("srt", type=Path, nargs="?")
    parser.add_argument("--spoken-sha256", required=True, help="原卡定版纯口播原件摘要")
    parser.add_argument("--receipt-sha256", required=True, help="父级选定的音频回执原件摘要")
    parser.add_argument("--receipt", type=Path, help="build 新建字幕回执，check 只读核验")
    args = parser.parse_args()
    pins = dict(spoken_sha256=args.spoken_sha256.lower(), receipt_sha256=args.receipt_sha256.lower())
    if args.receipt and args.mode == "draft":
        parser.error("draft 不接收 --receipt")
    if (args.mode == "draft") != (args.srt is None):
        parser.error("draft 仅写校时表，build/check 还需 SRT 路径")
    try:
        if args.mode == "draft":
            _, sheet = timing(args.spoken.read_bytes(), args.track, **pins)
            with args.cues.open("x", encoding="utf-8") as f:
                json.dump(sheet, f, ensure_ascii=False, indent=2)
            print("已导出片段边界，请实听校正起止采样并按短语分行")
        else:
            if args.mode == "build" and args.receipt and (args.receipt.exists() or args.receipt.resolve() == args.srt.resolve()):
                raise ValueError("请使用独立的新回执路径")
            result = verify(args.spoken, args.track, args.cues, args.srt, args.mode == "build", **pins)
            if args.receipt and args.mode == "check":
                if json.loads(args.receipt.read_bytes()) != result:
                    raise ValueError("字幕回执与本次重算结果不一致")
            elif args.receipt:
                with args.receipt.open("x", encoding="utf-8") as f:
                    json.dump(result, f, indent=2)
            print(json.dumps(result))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
