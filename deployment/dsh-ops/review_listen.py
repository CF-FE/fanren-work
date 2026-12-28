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

PREP = Path("D:/fanren-work/_preparation")
BASE = PREP / "issue2-listening-local-20261104-1323"
CONTROL = PREP / "codex-episode08-01-20261103-1/narrator-batch02/tools/controls.owner4.v1.py"
CONTROL_SHA = "3a82b28593c6ed7f5dc3e5b53369d0dd28e17a10867024a7bcd13985aaed5972"
NVML = dict(path=r"C:\Windows\System32\nvml.dll", bytes=1555688,
            sha256="0b8a01f48e22d0bafd285ef9191389491b9039db4b6163cf245cee82a1942b9c")
CLI = BASE / "runtime/llama-mtmd-cli.exe"
MODEL = BASE / "models/Qwen2.5-Omni-7B-Q4_K_M.gguf"
PROJ = BASE / "models/mmproj-F16.gguf"
PINS = {
    CLI: "826fcf2dbf4eb8cf90f1319e4852c9ca5b79b8e361c5eb17ccdf6392618a797b",
    MODEL: "2fdcb8b6952eeb79beeaf2294651d46ae039d579c88cf7e702a0ef05f766f6a4",
    PROJ: "a2de3b1d6d4f72c9f86782fbeb95d206370342797c4fcffb30d132a7e6f209d3",
    BASE/"runtime/mtmd.dll": "8024621fcc396cefc6b828a2b7e26427b4d9e59d0acdc718b9881cbfebad571a",
    BASE/"runtime/llama.dll": "41f606b7c36914e28454417db373e7e6f4788ace326a0022f4feadb304868598",
}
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


def command(audio, task):
    return [str(CLI), "-m", str(MODEL), "--mmproj", str(PROJ), "--offline", "--no-mmproj-offload",
            "-ngl", "0", "-t", "8", "-tb", "8", "-c", "4096", "-n", "260", "--no-warmup",
            "--temp", "0", "--seed", "8502", "--audio", str(audio), "-p", PROMPTS[task]]


def controls():
    check(sha(CONTROL.read_bytes()) == CONTROL_SHA, "resource controls drift")
    spec = importlib.util.spec_from_file_location("review_controls", CONTROL)
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    return c


def run(pairs, voice_only=False, single_only=False, *, join_only=False, compare_only=False):
    inputs, clips = prepare(pairs, voice_only, single_only, join_only=join_only, compare_only=compare_only)
    prefix = next(iter(clips)) + "-" if voice_only or join_only or compare_only else "listen-"
    root = Path.cwd() / (prefix + sha(b"".join(bytes.fromhex(x["sha256"]) for x in inputs)))
    check(not root.is_symlink() and root.resolve() == root, "invalid output")
    if root.exists():
        raise ValueError("existing attempt: read its original files, do not resubmit")
    c = controls()
    with ExitStack() as stack:
        mutex = c.Mutex(c.token_session())
        stack.callback(mutex.close)
        nvml = c.NVML(NVML)
        stack.callback(nvml.close)
        before = c.observe(nvml, watch_dirs=[])
        check(before["RAM"]["available"] >= 20*1024**3 and before["GPU"]["free"] >= 512*1024**2
              and before["volume_free_bytes"] >= 20*1024**3, "resource floor unavailable")
        for path, digest in PINS.items():
            held = c.HeldInput(path)
            stack.callback(held.close)
            held.hash({"bytes":path.stat().st_size, "sha256":digest})
        root.mkdir()
        save(root/"inputs.json", dict(inputs=inputs, model=MODEL.name, pins={k.name:v for k,v in PINS.items()},
                                      prompt_text={k:PROMPTS[k] for k in clips}, version=sha(Path(__file__).read_bytes()),
                                      assembly="original only" if voice_only else "source order only, no mix or added silence",
                                      started=c.utc()))
        env = {k.upper():v for k,v in os.environ.items() if k.upper() in
               ("SYSTEMROOT","WINDIR","SYSTEMDRIVE","USERPROFILE","LOCALAPPDATA","APPDATA","PROCESSOR_ARCHITECTURE")}
        env.update(PATH=str(CLI.parent)+";"+env["SYSTEMROOT"]+"\\System32" if "SYSTEMROOT" in env else str(CLI.parent),
                   HF_HUB_OFFLINE="1", LLAMA_CACHE=str(root), TEMP=str(root), TMP=str(root))
        for task, raw in clips.items():
            wav = root/(task+".wav")
            wav.write_bytes(raw)
            with ExitStack() as sample:
                locked = c.HeldInput(wav)
                sample.callback(locked.close)
                locked.hash(dict(bytes=len(raw), sha256=sha(raw)))
                save(root/(task+".begin.json"), dict(utc=c.utc(), sha256=sha(raw)))
                job = c.supervise(command(wav,task),env,root,root,[root],nvml,480,12*1024**3,root/"stop.request",task)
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
