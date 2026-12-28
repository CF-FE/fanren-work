"""Offline, one-shot DSH listening aid. No transcript or acceptance decision."""
import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import wave

HERE = Path(__file__).absolute().parent
ASSET_SHA = "ea3807234ca271850ce010520bf4aceec5e7c448fa67b861bca3c12e82416a0a"
PROMPTS = {
    "voice": "只描述这段录音的声音表现，不转写台词，不概括内容。分三项简短回答：一、发声者听感的性别、年龄段、音高和音色；二、句末升降、语气和情绪，是否有提问的听感；三、开头和末尾是否生硬截断，是否有明显噪声、爆音或异常颤动。听不清或不能判断要明确说，不推测人物身份。",
    "single": "请用中文盲听整段真实录音。先逐字写出听到的原话，不确定处标问号。再描述说话人的大致年龄感、音色、情绪、句尾语气、语速停连，指出有无截词、吞尾、噪声和突变。不猜身份或台本。只报实际听感和不确定处。",
    "sequence": "请用中文盲听三个顺序直连的语音片段。列出每段听到的关键词，重点描述中段内容和说话语气，分别评价前到中、中到后的接话，是否有截断、异常停顿、音量跳变。只根据听到的声音回答，听不清处标问号。",
    "join": "请用中文听两个按原顺序直连的完整语音片段，只评价它们之间的一处接话。描述前段句尾到后段起句是否清楚，有无急接、过长停顿、截音、音量或音色突变。不重做逐字转写，不推测人物身份。定位不了接点或听不清就明确说明。",
    "compare": "请用中文比较先听到的完整参考片段和后听到的完整待核片段。只描述年龄感、音高、音色、情绪和语气的相似处及差异，说明情境变化可能带来的差别。不要转写、评价两段接话、推测角色身份或鉴定是否同一个人。分辨不了就明确说明。",
}


def check(value, reason):
    if not value:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())


def prepare(pairs, voice_only=False, single_only=False, *, join_only=False, compare_only=False):
    check(sum((voice_only, single_only, join_only, compare_only)) <= 1, "choose one mode")
    pair_task = "join" if join_only else "compare" if compare_only else None
    expected_count = 1 if voice_only or single_only else 2 if pair_task else 3
    check(len(pairs) == expected_count, "wrong clip count for review mode")
    if pair_task:
        check(pairs[0][1] != pairs[1][1], "two distinct source clips required")
    inputs, chunks = [], []
    for name, expected in pairs:
        check(Path(name).name == name and name.lower().endswith(".wav"), "workspace WAV basename required")
        path = Path.cwd() / name
        check(path.resolve() == path and path.is_file() and path.stat().st_size < 3_000_000, "invalid WAV path")
        raw = path.read_bytes()
        check(sha(raw) == expected, "original audio SHA mismatch")
        with wave.open(io.BytesIO(raw)) as source:
            check(source.getparams()[:3] == (1, 2, 24000) and source.getcomptype() == "NONE", "requires mono PCM16 24k")
            n = source.getnframes()
            pcm = source.readframes(n)
            check(n and len(pcm) == 2*n, "empty or truncated WAV")
        inputs.append(dict(sha256=expected, frames=n, seconds=n/24000))
        chunks.append(pcm)
        if len(inputs) == 2:
            single = raw
    check(sum(x["frames"] for x in inputs) <= 30*24000, "over 30s: select an authorized shorter context")
    if single_only:
        return inputs, {"single":raw}
    if voice_only:
        return inputs, {"voice":raw}
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", "PCM"))
        out.writeframes(b"".join(chunks))
    if pair_task:
        return inputs, {pair_task:buf.getvalue()}
    return inputs, {"single":single, "sequence":buf.getvalue()}


def command(audio, task, files):
    return [str(files["cli"]), "-m", str(files["model"]), "--mmproj", str(files["projector"]), "--offline", "--no-mmproj-offload",
            "-ngl", "0", "-t", "8", "-tb", "8", "-c", "4096", "-n", "260", "--no-warmup",
            "--temp", "0", "--seed", "8502", "--audio", str(audio), "-p", PROMPTS[task]]


def installed(path):
    check(path.is_absolute() and path.is_file() and path.resolve(strict=True) == path,
          "missing or redirected resource: " + path.name)
    if os.name == "nt":
        check(len(path.drive) == 2 and path.drive.endswith(":"), "local resources only")
    return path


def resources():
    """Read only from the installation, never from task arguments or the environment."""
    raw = installed(HERE / "review_listen.assets.json").read_bytes().replace(b"\r\n", b"\n")
    check(sha(raw) == ASSET_SHA, "listening manifest drift")
    assets = json.loads(raw)
    host = json.loads(installed(HERE / "review_listen.host.json").read_bytes())
    check(set(host) == {"version", "runtime", "models", "python", "nvml"} and
          host["version"] == assets["version"], "incompatible listening host")
    check(installed(Path(host["python"])) == Path(sys.executable), "wrong listening interpreter")
    files = {}
    for role, info in assets["files"].items():
        base = host["models" if role in ("model", "projector") else "runtime"]
        files[role] = installed(Path(base) / info["name"])
    return assets, files, dict(assets["nvml"], path=str(installed(Path(host["nvml"]))))


def controls(info):
    path = installed(HERE / info["name"])
    raw = path.read_bytes()
    check(sha(raw) == info["sha256"], "resource controls drift")
    # Execute the verified bytes, without re-opening the module or using cached bytecode.
    spec = importlib.util.spec_from_file_location("review_controls", path)
    c = importlib.util.module_from_spec(spec)
    exec(compile(raw, str(path), "exec"), vars(c))
    return c


def run(pairs, voice_only=False, single_only=False, *, join_only=False, compare_only=False):
    inputs, clips = prepare(pairs, voice_only, single_only, join_only=join_only, compare_only=compare_only)
    prefix = next(iter(clips)) + "-" if voice_only or join_only or compare_only else "listen-"
    root = Path.cwd() / (prefix + sha(b"".join(bytes.fromhex(x["sha256"]) for x in inputs)))
    check(not root.is_symlink() and root.resolve() == root, "invalid output")
    if root.exists():
        raise ValueError("existing attempt: read its original files, do not resubmit")
    assets, files, nvml_info = resources()
    c = controls(assets["control"])
    # The relocated controls module defaults to its own installation volume.
    # Keep both the preflight and job monitor on the verified runtime volume.
    c.UNIT = files["cli"].parent
    with ExitStack() as stack:
        mutex = c.Mutex(c.token_session())
        stack.callback(mutex.close)
        nvml = c.NVML(nvml_info)
        stack.callback(nvml.close)
        before = c.observe(nvml, watch_dirs=[])
        check(before["RAM"]["available"] >= 20*1024**3 and before["GPU"]["free"] >= 512*1024**2
              and before["volume_free_bytes"] >= 20*1024**3, "resource floor unavailable")
        for role, path in files.items():
            digest = assets["files"][role]["sha256"]
            held = c.HeldInput(path)
            stack.callback(held.close)
            held.hash({"bytes":path.stat().st_size, "sha256":digest})
        root.mkdir()
        save(root/"inputs.json", dict(inputs=inputs, model=files["model"].name,
                                      manifest=ASSET_SHA, bundle=assets["version"],
                                      pins={v["name"]:v["sha256"] for v in assets["files"].values()},
                                      prompt_text={k:PROMPTS[k] for k in clips}, version=sha(Path(__file__).read_bytes()),
                                      assembly="original only" if voice_only else "source order only, no mix or added silence",
                                      started=c.utc()))
        env = {k.upper():v for k,v in os.environ.items() if k.upper() in
               ("SYSTEMROOT","WINDIR","SYSTEMDRIVE","USERPROFILE","LOCALAPPDATA","APPDATA","PROCESSOR_ARCHITECTURE")}
        env.update(PATH=str(files["cli"].parent)+";"+env["SYSTEMROOT"]+"\\System32" if "SYSTEMROOT" in env else str(files["cli"].parent),
                   HF_HUB_OFFLINE="1", LLAMA_CACHE=str(root), TEMP=str(root), TMP=str(root))
        for task, raw in clips.items():
            wav = root/(task+".wav")
            wav.write_bytes(raw)
            with ExitStack() as sample:
                locked = c.HeldInput(wav)
                sample.callback(locked.close)
                locked.hash(dict(bytes=len(raw), sha256=sha(raw)))
                save(root/(task+".begin.json"), dict(utc=c.utc(), sha256=sha(raw)))
                job = c.supervise(command(wav, task, files),env,root,root,[root],nvml,480,12*1024**3,root/"stop.request",task)
                save(root/(task+".job.json"), job)
                check(job["actual_exit_code"] == 0 and job["own_job_active_processes_after"] == 0
                      and not job.get("stop_reason"), "review failed; inspect job evidence")
                raw_reply = (root/(task+".stdout.txt")).read_bytes()
                error_log = (root/(task+".stderr.txt")).read_bytes()
                check(raw_reply.strip() and b"init_audio:" in error_log
                      and b"mtmd batch encoding done" in error_log, "verify audio decode and original logs")
                save(root/(task+".return.json"), dict(utc=c.utc(), sha256=sha(raw), stdout_sha256=sha(raw_reply),
                    stderr_sha256=sha(error_log), response=raw_reply.decode("utf-8").strip()))
                print(task, "returned", flush=True)
    print(root.name)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--single-only", action="store_true", help="Blind target only, no sequence claim")
    modes.add_argument("--voice-only", action="store_true", help="One missing voice assessment; no transcript or sequence replay")
    modes.add_argument("--join-only", action="store_true", help="Review only the join between two complete neighboring clips")
    modes.add_argument("--compare-only", action="store_true", help="Compare two complete clips, reference first and target second")
    parser.add_argument("--clip", nargs=2, action="append", required=True, metavar=("FILE","SHA256"))
    args=parser.parse_args()
    run(args.clip, args.voice_only, args.single_only, join_only=args.join_only, compare_only=args.compare_only)
