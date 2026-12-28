"""One local entry point for an independently installed audio assignment."""
from contextlib import ExitStack
from pathlib import Path
import argparse
import hashlib
import json
import os
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = Path("C:/ProgramData/FanrenAudioLocal")


def produce(h, claim, audio, dry=False):
    """Do all non-consuming checks first. Never repeat a claim or a take."""
    b, st = h.b, h.st
    op = b.qa.identifier(b.SELECTION["operation"])
    n = b.SELECTION["slot"]
    import monitor
    record = b.qa.continuation(n,op)
    if record:
        spec = h.continue_pending(record)
    else:
        st.need(not (h.ROOT/f"{n}.claim").exists() and not (h.ROOT/str(n)).exists())
        spec = claim.reserve(h, op, check_only=True)
    request = dict(spec.binding["request"])
    turn = dict(request["turns"][0])
    turn.pop("variant")
    request["turns"] = [turn]
    audio.check_hash(audio.CLIENT[0], audio.CLIENT[1])
    b.checked(b.HERE/"qa416.py", b.qa.digest(__import__("qa_client").RELEASE[1]))
    # Hold the same 13 model files during the precheck. No model inference.
    with ExitStack() as held:
        ctx = b.voice.load_context([spec.unit], hashlib.sha256((b.HERE/"qa416.py").read_bytes()).hexdigest(), held)
        st.need(ctx.customvoice_files_verified == 13 and ctx.base is None)
        nvml = ctx.controls.NVML(b.voice.NVML)
        held.callback(nvml.close)
        b.voice.resources(ctx.controls, nvml)
    st.need(spec.key["expires"] > time.time())
    if dry:
        return dict(state="ready", slot=n, operation=op, generated=False)
    if record:
        cid = record["claim"]
        st.save(h.ROOT/"resume.run",spec.key["run"])
    else:
        cid = claim.reserve(h, op)
    receipt = monitor.run(spec,lambda:audio.invoke_client(request))
    st.need(receipt["operation"] == op and receipt["result"] == "receipt_only")
    wave = spec.work / turn["turn_id"] / (turn["turn_id"]+".wav")
    proof = st.read(h.OWNER/f"{n}.process")
    info = b.voice.wave_info(st, wave)
    st.need(proof["processes_after"] == 0 and proof["identity"] == spec.key and
            proof["wav_sha256"] == info["sha256"] and proof["execution"] == op)
    return dict(state="submitted", claim=cid, operation=op, wav=str(wave), sha256=info["sha256"],
                receipt=receipt["receipt_ref"], slot=n, listening="pending")


def execute(args):
    if not (os.name == "nt" and sys.flags.isolated and sys.dont_write_bytecode and
            HERE == ROOT/"skill"/"scripts" and HERE.resolve() == HERE):
        raise PermissionError("not installed")
    sys.path[:0] = [str(ROOT/"program"), str(HERE)]
    import host416 as h
    import effective416
    import runtime_local
    import audio
    st, b = h.st, h.b
    runtime_local.check()
    b.qa.current()
    if args.action in ("produce", "status"):
        import claim416
        st.need(os.getenv("MULTICA_AGENT_ID")==h.S["agent"] and Path(sys.executable)==b.INT4)
        b.qa.identifier(os.environ["MULTICA_TASK_ID"])
        effective416.writer(ROOT, h.HOME, preflight=True)
        state = st.verify(h.HOME)
        n = b.SELECTION["slot"]
        carry = b.qa.continuation(n,b.SELECTION["operation"])
        if state["stopped"] or (not carry and (state["unresolved"] or state["attempts"]!=n or
                                                (h.ROOT/f"{n}.claim").exists())):
            return dict(state="reconcile", slot=n, generated=False, retry_permitted=False)
        op = b.qa.identifier(b.SELECTION["operation"])
        try:
            return produce(h,claim416,audio,dry=args.action=="status")
        except Exception as exc:
            exc.station_operation = op
            raise
    import delivery
    inputs = h.HOME/"inputs"
    accepted = []
    for n in range(len(b.qa.ITEMS)):
        st.accepted(h.HOME,n)
        accepted.append(st.read(inputs/f"{n}.accepted.json"))
    manifest = st.read(inputs/("ready-"+accepted[0]["execution"])/"manifest.json")
    profile = dict(b.qa.PROFILE, slots=manifest["slots"], script_review_ref=manifest["script_review_ref"])
    output = h.ROOT/"delivery"
    if args.action=="verify":
        return delivery.verify(profile, inputs/"script.json",accepted,output,args.mp3_sha256)
    st.need(os.getenv("MULTICA_AGENT_ID")==h.S["agent"] and Path.cwd()==h.ROOT)
    return delivery.deliver(h.ROOT, profile,inputs/"script.json",accepted,output)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status","produce","deliver","verify"))
    parser.add_argument("--mp3-sha256")
    args=parser.parse_args()
    if (args.action=="verify") != bool(args.mp3_sha256):
        parser.error("verify requires the independently received MP3 digest")
    try:
        row=execute(args)
        print(json.dumps(row,ensure_ascii=True))
        return int(row.get("state")=="reconcile")
    except Exception as exc:
        # Record only the failing stage. Never print token, environment or SID values.
        trace=exc.__traceback__
        steps=[]
        while trace:
            if Path(trace.tb_frame.f_code.co_filename).parent in (HERE, ROOT/"program"):
                steps.append(trace.tb_frame.f_code.co_name+"@"+str(trace.tb_lineno))
            trace=trace.tb_next
        report = dict(state="stopped", retry_permitted=False, error=type(exc).__name__, stages=steps[-5:])
        if hasattr(exc, "station_operation"):
            report["operation"] = exc.station_operation
        for key in ("client", "monitor_error", "monitor_detail", "stop_error"):
            if hasattr(exc, key):
                report[key] = getattr(exc, key)
        print(json.dumps(report))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
