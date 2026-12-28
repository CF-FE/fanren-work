"""Build SRT from the actual selected track and audit its sample-aligned cue sheet."""
import argparse
import json
from pathlib import Path

from timeline import timing, render, receipt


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
    return receipt(info, spoken_sha256, receipt_sha256, cue_bytes, data)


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
