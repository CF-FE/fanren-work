"""Read-only check for plain UTF-8 Chinese SRT against the spoken text."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys


def millis(value):
    match = re.fullmatch(r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})", value)
    if not match:
        raise ValueError(f"非法时码 {value!r}")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def check(spoken, srt, limit, start_ms=0):
    expected = "".join(spoken.splitlines())
    if not expected.strip() or not srt.strip() or not 0 <= start_ms < limit:
        raise ValueError("正文、字幕不能为空，须满足 0 ≤ 起点 < 终点")
    last_id = last_end = offset = 0
    issues = []
    blocks = re.split(r"\n[ \t]*\n(?:[ \t]*\n)*", srt.replace("\r\n", "\n").strip("\n"))
    for pos, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if len(lines) < 3 or not re.fullmatch("[0-9]+", lines[0]) or not "".join(lines[2:]).strip():
            raise ValueError(f"第 {pos} 块缺编号、时码或正文")
        number = int(lines[0])
        try:
            start, end = map(millis, re.split(r"[ \t]+-->[ \t]+", lines[1]))
        except ValueError as exc:
            raise ValueError(f"字幕 {number} 时码错误 {lines[1]!r}") from exc
        if number <= last_id:
            issues.append(f"字幕 {number} 编号未递增")
        if not start_ms <= start < end <= limit:
            issues.append(f"字幕 {number} 起止倒置、零时长或越界")
        if start < last_end:
            issues.append(f"字幕 {number} 重叠或逆序，核原约定")
        text = "".join(lines[2:])
        if not expected.startswith(text, offset):
            raise ValueError(f"字幕 {number} 正文不符，核纯口播第 {offset+1} 字起的对应句")
        offset += len(text)
        last_id, last_end = number, end
    if offset != len(expected):
        issues.append(f"片尾缺 {len(expected)-offset} 个字符")
    if issues:
        raise ValueError("\n".join(issues))
    return len(blocks), last_end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spoken", type=Path)
    parser.add_argument("srt", type=Path)
    parser.add_argument("end_ms", type=int)
    parser.add_argument("--start-ms", type=int, default=0, help="允许区间的起始毫秒")
    args = parser.parse_args()
    try:
        source, subs = args.spoken.read_bytes(), args.srt.read_bytes()
        count, end = check(source.decode("utf-8-sig"), subs.decode("utf-8-sig"), args.end_ms, args.start_ms)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"正文与时序检查 {count} 条，末条结束 {end} ms。范围 {args.start_ms}–{args.end_ms} ms。未核实际音轨同步或听感。")
    print("spoken SHA-256", sha256(source).hexdigest())
    print("SRT SHA-256", sha256(subs).hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main())
