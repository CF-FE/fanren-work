"""Single authorized Windows playback or offline evidence review. No recording."""
import argparse
import re
from pathlib import Path
import ctypes as c
import datetime
import hashlib
import json
import os
import subprocess
import time
import uuid


P = c.c_void_p
U = c.c_uint32
records = []


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def event(kind, **kw):
    records.append(dict(kind=kind, utc=stamp(), mono_ns=time.perf_counter_ns(), **kw))


def guid(s):
    return (c.c_ubyte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


def check(hr):
    if hr < 0:
        raise OSError("HRESULT 0x%08X" % (hr & 0xFFFFFFFF))


def invoke(p, i, types, *args):
    table = c.cast(p, c.POINTER(c.POINTER(P)))[0]
    check(c.WINFUNCTYPE(c.c_long, P, *types)(table[i])(p, *args))


def release(p):
    if p:
        c.WINFUNCTYPE(U, P)(c.cast(p, c.POINTER(c.POINTER(P)))[0][2])(p)


def read(obj, i, t):
    x = t()
    invoke(obj, i, [P], c.byref(x))
    return x.value


def sessions(dev):
    mgr = P()
    en = P()
    out = []
    try:
        invoke(dev, 3, [P, U, P, P], guid("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f"), 23, None, c.byref(mgr))
        invoke(mgr, 5, [P], c.byref(en))
        count = c.c_int()
        invoke(en, 3, [P], c.byref(count))
        for i in range(count.value):
            control = P()
            control2 = P()
            try:
                invoke(en, 4, [c.c_int, P], i, c.byref(control))
                state = read(control, 3, c.c_int)
                invoke(control, 0, [P, P], guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), c.byref(control2))
                pid = read(control2, 14, U)
                out.append({"pid": pid, "state": state})
            finally:
                release(control2)
                release(control)
        return out
    finally:
        release(en)
        release(mgr)


class Fmt(c.Structure):
    _fields_ = [
        ("tag", c.c_uint16),
        ("channels", c.c_uint16),
        ("rate", U),
        ("avg", U),
        ("align", c.c_uint16),
        ("bits", c.c_uint16),
        ("extra", c.c_uint16),
    ]


class Header(c.Structure):
    _fields_ = [
        ("data", P),
        ("length", U),
        ("recorded", U),
        ("user", c.c_size_t),
        ("flags", U),
        ("loops", U),
        ("next", P),
        ("reserved", c.c_size_t),
    ]


class MMUnion(c.Union):
    _fields_ = [("sample", U), ("padding", c.c_ubyte * 8)]


class MMTime(c.Structure):
    _fields_ = [("type", U), ("u", MMUnion)]


def render(decoded):
    samples = memoryview(decoded).cast("h")
    pcm = (c.c_char * len(decoded)).from_buffer_copy(decoded)
    ole = c.windll.ole32
    win = c.windll.winmm
    win.waveOutOpen.argtypes = [c.POINTER(P), U, c.POINTER(Fmt), c.c_size_t, c.c_size_t, U]
    win.waveOutOpen.restype = U
    win.waveOutPrepareHeader.argtypes = [P, c.POINTER(Header), U]
    win.waveOutPrepareHeader.restype = U
    win.waveOutWrite.argtypes = [P, c.POINTER(Header), U]
    win.waveOutWrite.restype = U
    win.waveOutGetPosition.argtypes = [P, c.POINTER(MMTime), U]
    win.waveOutGetPosition.restype = U
    win.waveOutUnprepareHeader.argtypes = [P, c.POINTER(Header), U]
    win.waveOutUnprepareHeader.restype = U
    win.waveOutClose.argtypes = [P]
    win.waveOutClose.restype = U
    win.waveOutReset.argtypes = [P]
    win.waveOutReset.restype = U
    win.waveOutGetID.argtypes = [P, c.POINTER(U)]
    win.waveOutGetID.restype = U

    def must(rc, label):
        event("api", name=label, rc=rc)
        if rc:
            raise OSError("%s MMRESULT %s" % (label, rc))

    obj = []
    handle = P()
    prepared = False
    wrote = False
    done = False
    initialized = False
    try:
        check(ole.CoInitializeEx(None, 0))
        initialized = True
        enum = P()
        dev = P()
        ole.CoCreateInstance.argtypes = [P, P, U, P, P]
        ole.CoCreateInstance.restype = c.c_long
        check(
            ole.CoCreateInstance(
                guid("bcde0395-e52f-467c-8e3d-c4579291692e"),
                None,
                23,
                guid("a95664d2-9614-4f35-a746-de8db63617e6"),
                c.byref(enum),
            )
        )
        obj.append(enum)
        invoke(enum, 4, [U, U, P], 0, 1, c.byref(dev))
        obj.append(dev)
        name = c.c_wchar_p()
        state = U()
        invoke(dev, 5, [P], c.byref(name))
        invoke(dev, 6, [P], c.byref(state))
        device_id = name.value
        ole.CoTaskMemFree(c.cast(name, P))

        def activate(s):
            p = P()
            invoke(dev, 3, [P, U, P, P], guid(s), 23, None, c.byref(p))
            obj.append(p)
            return p

        meter = activate("c02216f6-8c67-4b5b-9d00-d008e73e0064")
        volume = activate("5cdf2c82-841e-4546-9722-0cf74078229a")
        mute = read(volume, 15, U)
        level = read(volume, 9, c.c_float)
        event("endpoint", id=device_id, state=state.value, mute=mute, volume=level, pid=os.getpid())
        if state.value != 1 or mute or level <= 0:
            raise RuntimeError("endpoint not active/unmuted/audible")
        s = sessions(dev)
        event("sessions_before", sessions=s)
        if any(x["state"] == 1 and x["pid"] != os.getpid() for x in s):
            raise RuntimeError("concurrent active audio session")
        for _ in range(20):
            peak = read(meter, 3, c.c_float)
            event("background", peak=peak)
            time.sleep(0.02)
            if peak > 1e-6:
                raise RuntimeError("nonzero background peak")
        fmt = Fmt(1, 1, 24000, 48000, 2, 16, 0)
        header = Header(c.cast(pcm, P), len(decoded), 0, 0, 0, 0, None, 0)
        must(win.waveOutOpen(c.byref(handle), 0xFFFFFFFF, c.byref(fmt), 0, 0, 0), "waveOutOpen")
        did = U()
        rc = win.waveOutGetID(handle, c.byref(did))
        event("waveOutGetID", rc=rc, device_id=did.value)
        if rc:
            raise OSError("waveOutGetID failed")
        must(win.waveOutPrepareHeader(handle, c.byref(header), c.sizeof(header)), "waveOutPrepareHeader")
        prepared = True
        must(win.waveOutWrite(handle, c.byref(header), c.sizeof(header)), "waveOutWrite")
        wrote = True
        start = time.perf_counter()
        queried = False
        while time.perf_counter() - start < len(samples) / 24000 + 5:
            pos = MMTime()
            pos.type = 2
            rc = win.waveOutGetPosition(handle, c.byref(pos), c.sizeof(pos))
            peak = read(meter, 3, c.c_float)
            flags = header.flags
            event("sample", rc=rc, position_type=pos.type, position=pos.u.sample, flags=flags, peak=peak)
            if rc or pos.type != 2:
                raise RuntimeError("position query failed or returned non-sample type")
            if not queried and pos.u.sample >= len(samples) // 3:
                try:
                    event("sessions_during", sessions=sessions(dev))
                except Exception as e:
                    event("sessions_during_error", error=repr(e))
                queried = True
            if flags & 1:
                done = True
                break
            time.sleep(0.015)
        if not done:
            raise TimeoutError("WHDR_DONE not observed")
        for _ in range(60):
            event("after", peak=read(meter, 3, c.c_float))
            time.sleep(0.015)
        try:
            event("sessions_after", sessions=sessions(dev))
        except Exception as e:
            event("sessions_after_error", error=repr(e))
    finally:
        if handle:
            if wrote and not done:
                event("api", name="waveOutReset", rc=win.waveOutReset(handle))
            if prepared:
                event(
                    "api",
                    name="waveOutUnprepareHeader",
                    rc=win.waveOutUnprepareHeader(handle, c.byref(header), c.sizeof(header)),
                )
            event("api", name="waveOutClose", rc=win.waveOutClose(handle))
        for p in reversed(obj):
            release(p)
        if initialized:
            ole.CoUninitialize()
        event("end", completed=done)


def inputs(a):
    for path, pin in [(a.mp3, a.mp3_sha256), (a.srt, a.srt_sha256)]:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"PIN mismatch {path}")
        event("input", file=path.name, sha256=pin, size=len(data))
    # Decode seekably for gapless trim. Limit length and attenuate only in memory.
    pcm = subprocess.run(
        [
            a.ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mp3",
            "-i",
            str(a.mp3.resolve()),
            "-t",
            "1201",
            "-af",
            "volume=0.10",
            "-ac",
            "1",
            "-ar",
            "24000",
            "-f",
            "s16le",
            "pipe:1",
        ],
        timeout=120,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    if hashlib.sha256(a.mp3.read_bytes()).hexdigest() != a.mp3_sha256:
        raise ValueError("MP3 changed")
    frames = len(pcm) // 2
    if not 0 < frames <= 1200 * 24000 or not pcm.strip(b"\0"):
        raise ValueError("empty, silent or oversized")
    event("decode", frames=frames, format="s16le 24000 Hz mono", gain=0.1)

    def ms(t):
        h, m, s, f = map(int, re.fullmatch(r"(\d{2}):([0-5]\d):([0-5]\d),(\d{3})", t).groups())
        return ((h * 60 + m) * 60 + s) * 1000 + f

    windows = []
    last = 0
    for block in re.split(r"\n\s*\n", data.decode("utf-8-sig").replace("\r", "").strip()):
        idx, timing, caption = block.split("\n", 2)
        start, end = map(ms, timing.split(" --> "))
        if (
            idx != str(len(windows) + 1)
            or not caption.strip()
            or not last <= start < end
            or end * 24 > frames
        ):
            raise ValueError("invalid SRT window")
        windows.append((start, end))
        last = end
    return pcm, windows


def review(log, windows):
    if not isinstance(log, list) or not all(isinstance(e, dict) and "kind" in e for e in log):
        raise ValueError("invalid playback receipt: expected event array")

    def rows(kind):
        return [r for r in log if r["kind"] == kind]

    def one(kind):
        events = rows(kind)
        if len(events) != 1:
            raise ValueError(f"incomplete playback receipt: expected one {kind}, got {len(events)}")
        return events[0]

    if rows("error"):
        raise ValueError(f"playback failed: {rows('error')[0].get('error', 'see receipt')}")

    if [r["sha256"] for r in rows("input")] != [r["sha256"] for r in records if r["kind"] == "input"]:
        raise ValueError("receipt binding")
    frames = one("decode")["frames"]
    if frames != next(r["frames"] for r in records if r["kind"] == "decode"):
        raise ValueError("frame mismatch")
    ep = one("endpoint")
    points = rows("sample")
    before = rows("background")
    after = rows("after")
    # Gaps beyond 250 ms leave coverage unresolved, even with WHDR_DONE.
    ordered = ["waveOutWrite", "sample", "after", "waveOutUnprepareHeader", "waveOutClose", "end"]
    stages = [r["name"] if r["kind"] == "api" else r["kind"] for r in log]
    checks = dict(
        sequence=all(k in stages for k in ordered)
        and all(
            len(stages) - 1 - stages[::-1].index(x) < stages.index(y) for x, y in zip(ordered, ordered[1:])
        ),
        coverage=len(points) > 1
        and points[0]["position"] <= 6000
        and all(
            y["position"] - x["position"] <= 6000 and 0 < y["mono_ns"] - x["mono_ns"] <= 250000000
            for x, y in zip(points, points[1:])
        )
        and abs((points[-1]["mono_ns"] - points[0]["mono_ns"]) / 1e9 - frames / 24000) <= 0.5,
        lifecycle=[(r["name"], r["rc"]) for r in rows("api")]
        == [
            (n, 0)
            for n in [
                "waveOutOpen",
                "waveOutPrepareHeader",
                "waveOutWrite",
                "waveOutUnprepareHeader",
                "waveOutClose",
            ]
        ]
        and one("end")["completed"] is True,
        endpoint=ep["state"] == 1
        and ep["mute"] == 0
        and 0 < ep["volume"] <= 1
        and bool(ep["id"])
        and one("waveOutGetID")["rc"] == 0
        and one("waveOutGetID")["device_id"] >= 0,
        background=len(before) >= 20 and all(0 <= r["peak"] <= 1e-6 for r in before),
        session=len(rows("sessions_during")) == 1
        and [s["pid"] for s in one("sessions_during")["sessions"] if s["state"] == 1] == [ep["pid"]]
        and not any(s["state"] == 1 for s in one("sessions_before")["sessions"]),
        position=bool(points)
        and all(
            r["rc"] == 0
            and r["position_type"] == 2
            and 0 <= r["position"] <= frames
            and 0 <= r["peak"] <= 1
            for r in points
        )
        and all(x["position"] <= y["position"] and not x["flags"] & 1 for x, y in zip(points, points[1:]))
        and points[-1]["position"] == frames
        and bool(points[-1]["flags"] & 1),
        tail=len(after) >= 60 and after[-1]["peak"] <= 1e-6,
        chronological=all(x["mono_ns"] <= y["mono_ns"] for x, y in zip(log, log[1:])),
    )
    cursor = 0
    cues, gaps = [], []
    previous_end = 0
    for start, end in windows:
        if previous_end < start:
            gap = []
            while cursor < len(points) and points[cursor]["position"] < start * 24:
                gap.append(points[cursor]["peak"])
                cursor += 1
            gaps.append(
                dict(
                    start_ms=previous_end,
                    end_ms=start,
                    samples=len(gap),
                    min_peak=min(gap, default=None),
                    max_peak=max(gap, default=None),
                )
            )
        previous_end = end
        peaks = []
        while cursor < len(points) and points[cursor]["position"] < end * 24:
            r = points[cursor]
            if r["position"] >= start * 24:
                peaks.append(r["peak"])
            cursor += 1
        cues.append(dict(start_ms=start, end_ms=end, samples=len(peaks), peak=max(peaks, default=0)))
    checks["cue_observations"] = all(r["peak"] > 1e-6 for r in cues)
    return dict(checks=checks, cues=cues, gaps=gaps, scope="technical observations only")


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("action", choices=["preflight", "inspect", "play"])
    p.add_argument("mp3", type=Path)
    p.add_argument("srt", type=Path)
    p.add_argument("--mp3-sha256", required=True)
    p.add_argument("--srt-sha256", required=True)
    p.add_argument("--receipt", type=Path)
    p.add_argument("--ffmpeg", default="ffmpeg")
    p.add_argument("--authorized-once", action="store_true")
    a = p.parse_args()
    if (a.action == "play") != a.authorized_once or (a.action != "preflight") != bool(a.receipt):
        p.error("play requires --authorized-once and new --receipt; inspect requires --receipt only")
    pcm, windows = inputs(a)
    if a.action == "preflight":
        print(json.dumps(dict(events=records, windows_ms=windows, played=False)))
        return 0
    if a.action == "inspect":
        log = json.loads(a.receipt.read_text(encoding="utf-8-sig"))
    else:
        if os.name != "nt":
            p.error("Windows only")
        with a.receipt.open("x", encoding="utf-8") as f:
            try:
                render(pcm)
            except BaseException as exc:
                event("error", error=repr(exc))
                raise
            finally:
                json.dump(records, f, allow_nan=False)
        log = records
    report = review(log, windows)
    print(json.dumps(report))
    return 0 if all(report["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
