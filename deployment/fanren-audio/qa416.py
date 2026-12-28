"""Managed voice bridge. Installed beside pinned managed_voice and client contract."""
from contextlib import ExitStack, contextmanager, closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import managed_voice as voice
import qa_contract as qa
import guard_writer as guard
from job_observer import JobObserver

RELEASE = None  # independent host module SHA256, never supplied by the client
SELECTION = qa.activate(HERE.parent) if (HERE.parent/"active.json").is_file() else None
INPUT = qa.PROFILE.get("inputs")
S = qa.SCOPE
require = qa.require

def digest(obj):
    return sha256(guard.canonical(obj)).hexdigest()


def checked(path, pin):
    require(path.is_absolute() and path.resolve(strict=True) == path)
    data = path.read_bytes()
    require(sha256(data).hexdigest() == pin)
    return data


def provider():
    require(RELEASE is not None)
    path = HERE/"host416.py"
    checked(path, RELEASE)
    return runpy.run_path(str(path))["connect"]()


@contextmanager
def exclusive(root):
    path = root/"gate.sqlite3"
    require(path.is_absolute() and path.resolve(strict=True) == path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=20)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        require(db.execute("SELECT issue FROM gate").fetchall() == [(S["issue"],)])
        yield


def stop(host, operation):
    try:
        with exclusive(host.root):
            if not (host.root/"STOP").exists():
                voice.write_new(host.root/"STOP", dict(operation=operation, status="UNKNOWN"))
    finally:
        host.stop_and_reconcile(operation)


def observe(identity, handles, pid, read_evidence):
    """Called by the in-process Win monitor before resume, then after Job drains."""
    return JobObserver(identity, *handles, pid, read_evidence)


def material(binding):
    request = binding["request"]
    n = qa.parse(request)
    require(request["operation"] not in (guard.T001_EXECUTION, "26fc3545-3233-57d6-b6f6-716004b6a751"))
    item = json.loads(checked(qa.HOME/"inputs"/"content.json", INPUT))["items"][n]
    data = item["input"]
    require(item["input_sha256"] == digest(data) and binding["scope"] == S
            and binding["direction"] == data["direction"] and binding["action"] == data["action"]
            and request["action"] == data["command"] and data["model"] == voice.MODEL_REVISION
            and sha256(data["text"].encode()).hexdigest() == qa.ITEMS[n]["text_sha256"]
            and data["issue"]==S["issue"] and data["script_sha256"]==qa.SCRIPT
            and data["plan_sha256"]==qa.PLAN and data["turn"]==data["id"]==qa.ITEMS[n]["turn_id"]
            and data["preset_candidate"]==qa.ITEMS[n]["voice_version"]
            and data["character_id"]==qa.ITEMS[n]["character_id"]
            and data["language"]==S["language"]=="中文"
            and data["prior_required"] is (qa.ITEMS[n]["prior"] is not None)
            and data["variant"]==qa.ITEMS[n]["variant"] and data["max_uses"]==1)
    row, = request["turns"]
    settings = qa.PROFILE["generation"]
    voice.check_base_generation(settings)
    for prefix in ("","subtalker_"):
        require(type(settings[prefix+"top_k"]) is int and 0<settings[prefix+"top_k"]<=100
                and 0<settings[prefix+"temperature"]<=2 and 0<settings[prefix+"top_p"]<=1)
    source = dict(id=data["id"], sha256=data["text_sha256"])
    unit = dict(source_slot=source, spoken_text=data["text"], character_id=data["character_id"],
                phrases=[dict(source_slot=source, spoken_text=data["text"])],
                preset=data["preset_candidate"], language="Chinese", instruct=data["direction"],
                seed=qa.ITEMS[n]["seed"], generation=settings.copy(), variant=data["variant"],
                input_sha256=item["input_sha256"], contract_sha256=row["contract_sha256"],
                prior_sha256=row["prior_sha256"], manifest_sha256=request["manifest_sha256"])
    return n, unit


class Job(voice.Job):
    def parent(self,slot):
        if RELEASE and qa.continuation(qa.parse(self.binding["request"]),self.identity["execution"]):
            require(slot==self.slot and self.claim_subject==self.host.spec.claim)
            return self.host.confirm_parent(self.identity)
        return super().parent(slot)

    def current(self):
        require(not (self.root/"STOP").exists() and time.time() < self.identity["expires"] <= qa.DEADLINE)
        checked(self.contract, self.ctx.units[self.slot]["contract_sha256"])
        checked(self.manifest, self.binding["request"]["manifest_sha256"])
        j = qa.ITEMS[int(self.folder.name)]["prior"]
        if j is not None:
            checked(self.root/str(j)/self.slot/(self.slot+".wav"), self.ctx.units[self.slot]["prior_sha256"])
        require(self.host.current(self.identity) is True)

    def read_request(self, ctx, slot, directory):
        request, pin = super().read_request(ctx, slot, directory)
        require(request["run_id"] == self.identity["run"])
        return request, pin

    def preflight(self, slot):
        self.current()
        ctx = super().preflight(slot)
        _, actor, _, rule, subject, op = ctx
        # Native resolve exposes coordinates, not the full enrollment.
        # host.snapshot/current independently joins the enrollment to route_check.
        if "subjects" not in rule:
            origin = self.host.spec.origin
            require(origin["id"] == rule["id"] and origin["executions"] == rule["executions"]
                    and origin["subjects"] == [subject] and origin["auto_bound"] is True)
            for key in ("subjects","auto_bound","valid_until"):
                rule[key] = origin[key]
        require(op == self.identity["execution"] and digest(subject) == self.identity["subject_sha256"]
                and all(actor[k] == S[k] for k in ("workspace","project","agent","issue"))
                and actor["task"] == self.ticket["run_id"] and rule["executions"] == [op]
                and rule["subjects"] == [subject] and rule["auto_bound"] is True
                and rule["purpose"] == S["purpose"] and rule["review_ref"] and rule["decision_id"]
                and type(rule["max_uses"]) is int and rule["max_uses"] == 1
                and self.identity["expires"] <= datetime.fromisoformat(rule["valid_until"]).timestamp())
        return ctx

    def exchange(self, slot, context, prepared=None):
        with exclusive(self.root):
            require(self.record("launch") == self.binding)
            require(self.host.admitted(self.identity) is True)
            fresh = self.preflight(slot)
            require(fresh[1:] == context[1:])
            phase = "consume" if prepared else "prepare"
            if prepared:
                require(self.record("prepare") == self.binding)
            self.current()
            require(self.host.admitted(self.identity) is True)
            # fsync intent before the external effect. Never roll it back on lost ACK.
            voice.write_new(self.folder/phase, self.binding)
            return super().exchange(slot, fresh, prepared)

    def record(self, name):
        return json.loads((self.folder/name).read_bytes())


def rebuild(host, binding, evidence=False):
    n, unit = material(binding)
    request = binding["request"]
    op = request["operation"]
    raw = host.snapshot(op, evidence)
    ticket = raw["ticket"]
    run, job = qa.identifier(ticket["run_id"]), qa.identifier(ticket["job_id"])
    grant = qa.identifier(ticket["grant_id"])
    require(raw["run"] == run and raw["job"] == job and raw["execution"] == op
            and raw["supervised"] is True and raw["issue"] == S["issue"])
    require(ticket == dict(workspace_id=S["workspace"], project_id=S["project"], issue_id=S["issue"],
                           grant_id=grant, run_id=run, job_id=job, execution_permitted=True)
            and ticket["execution_permitted"] is True and digest(raw["request"]) == digest(request)
            and raw["approved"] is True and raw["independent_pass"] is True
            and raw["licensed"] is True and raw["reviewer"] == S["reviewer"]
            and raw["supervisor"] != S["agent"] and raw["actor"] == S["agent"]
            and digest(raw["params"]) == digest(unit) and type(raw["expires"]) is int
            and raw["expires"] <= qa.DEADLINE)
    checked(raw["contract"], unit["contract_sha256"])
    checked(raw["manifest"], request["manifest_sha256"])
    folder = host.root/str(n)
    j = qa.ITEMS[n]["prior"]
    if j is not None:
        prior = json.loads((host.root/str(j)/"final").read_bytes())
        require(prior["wav_sha256"] == unit["prior_sha256"]
                and prior["binding"]["request"]["turns"][0]["contract_sha256"] == unit["contract_sha256"])
        checked(host.root/str(j)/unit["source_slot"]["id"]/(unit["source_slot"]["id"]+".wav"), unit["prior_sha256"])
    claim = raw["claim"]
    slot = unit["source_slot"]["id"]
    require(claim["resource"] == slot and all(claim[k] == ticket[k] for k in
            ("workspace_id","project_id","issue_id","grant_id")))
    qa.digest(claim["version"])
    scope = dict(issue_id=S["issue"], episode=qa.PROFILE["episode"], text_version=qa.PROFILE["version"],
                 source_sha256=qa.SCRIPT, freeze_sha256=qa.PLAN)
    episode = SimpleNamespace(SCOPE=scope, FIRST_SHA=INPUT)
    result = Job(SimpleNamespace(units={slot:unit}), episode=episode, entry=HERE/"qa416.py",
                 output=folder/slot, trigger=grant, nonce_env="FANREN_AUDIO_NONCE", budget_env="FANREN_AUDIO_BUDGET",
                 action_key=f"{S['purpose']}/{slot}/{unit['variant']}/generate_custom_voice",
                 extra=dict(purpose=S["purpose"]), ticket=ticket, action=binding["action"], claim_subject=claim)
    result.contract, result.manifest = raw["contract"], raw["manifest"]
    result.identity = dict(execution=op, run=run, job=job, supervisor=qa.identifier(raw["supervisor"]),
                           expires=raw["expires"], subject_sha256=digest(result.subject(slot)))
    result.host, result.root, result.folder, result.slot = host, host.root, folder, slot
    result.binding = dict(scope=S, request=request, action=binding["action"], direction=binding["direction"],
                          **{k:v for k,v in result.identity.items() if k != "execution"})
    return result


INT4 = Path("D:/fanren-work/_preparation/qwen-quant-1p7b-20261030-1/venv/Scripts/python.exe")


def runtime(job, held):
    require(sys.flags.isolated and not sys.flags.no_site and sys.dont_write_bytecode
            and Path(sys.executable)==INT4 and Path(sys.prefix)==INT4.parent.parent)
    checked(INT4,job.host.cfg["pins"]["launcher"])
    import runtime_local
    runtime_local.check()
    units = job.ctx.units
    job.ctx = voice.load_context(list(units.values()), sha256(job.entry.read_bytes()).hexdigest(), held)
    require(Path(job.ctx.runtime.PYTHON)==INT4)
    job.ctx.units = units
    require(job.ctx.base is None and job.ctx.customvoice_files_verified == 13)


def launch(job):
    with ExitStack() as held:
        runtime(job, held)
        ctx = job.ctx
        controls = ctx.controls
        token = controls.token_session()
        mutex = controls.Mutex(token)
        try:
            nvml = controls.NVML(voice.NVML)
            held.callback(nvml.close)
            resources = voice.resources(controls, nvml)
            original = controls.supervise

            def supervise(argv, *args):
                job.current()
                cmd = [str(ctx.runtime.PYTHON), "-I", "-B", str(job.entry), "_worker"]
                require(not argv and job.host.arm(job.identity, cmd, observe) is True)
                job.host.controls = controls
                return job.host.supervise(cmd, *args)

            controls.supervise = supervise
            try:
                directory, terminal = job.launch(ctx, job.slot, job.ticket["run_id"],
                                                token["Windows_session_id"], nvml, resources)
            finally:
                controls.supervise = original
        finally:
            closed = mutex.close()
        voice.write_new(directory/"run.json", dict(terminal, mutex=closed))
        info, err = job.read_slot(ctx, job.slot, directory)
        require(not err and info["run_id"] == job.identity["run"])


def used(value):
    # Native receipt.used is used_at (timestamptz); normalized readers may return True.
    if value is True:
        return True
    if not isinstance(value,str):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def terminal(job):
    key = job.identity
    proof = job.host.terminal(key)
    require(proof["identity"] == key and proof["supervisor_final"] is True
            and proof["pending"] is False and type(proof["processes_after"]) is int
            and proof["processes_after"] == 0 and type(proof["calls"]) is int and proof["calls"] == 1
            and type(proof["exit"]) is int and proof["exit"] == 0 and job.record("consume") == job.binding)
    checked(job.output/(job.slot+".wav"), qa.digest(proof["wav_sha256"]))
    require(proof["request_sha256"] == digest(job.binding))
    actor, token, rules = guard.resolve(job.operation)
    require(actor["task"] == key["run"] and all(actor[k] == S[k] for k in ("workspace","project","agent","issue")))
    rule, = [r for r in rules if r["executions"] == [key["execution"]]
             and (r["subjects"] if "subjects" in r else job.host.spec.origin["subjects"]) == [job.subject(job.slot)]]
    receipt = guard.request(token, dict(mode="receipt", scope=rule["id"], execution=key["execution"], task=key["run"]))
    require(receipt["status"] == "writer_returned" and used(receipt["used"])
            and receipt["decision"] == rule["decision_id"] and receipt["scope"] == rule["id"]
            and receipt["execution"] == key["execution"] and receipt["task"] == key["run"]
            and receipt["action"] == job.operation)
    return dict(binding=job.binding, state="writer_returned", used=True, pending=False,
                supervisor_final=True, processes_after=0, calls=1, wav_sha256=proof["wav_sha256"],
                receipt_ref=rule["id"]+"/"+key["execution"])


def handle(host, mode, binding):
    require(mode in ("preflight", "dispatch", "receipt", "_worker"))
    job = rebuild(host, binding, mode == "receipt")
    if mode == "preflight":
        require(set(binding) == {"scope","request","action","direction"})
        job.preflight(job.slot)
        require(not job.folder.exists())
        require(host.available(job.identity) is True)
        return dict(binding=binding, authorized=True, supervised=True, licensed=True, independent_pass=True,
                    active=True, pending=False, remaining=1, **job.identity)
    require(digest(binding) == digest(job.binding))
    if mode == "receipt":
        require(job.record("launch") == binding)
        return terminal(job)
    if mode == "_worker":
        require(job.record("launch") == binding and host.admitted(job.identity) is True)
        with ExitStack() as held:
            job.preflight(job.slot)
            runtime(job, held)
            job.worker(job.slot, job.current)
        return {}
    with exclusive(job.root):
        job.preflight(job.slot)
        require(host.available(job.identity) is True)
        n = int(job.folder.name)
        for i in range(n):
            prior = json.loads((host.root/str(i)/"final").read_bytes())
            require(host.acknowledged(prior) is True)
            require(prior["binding"]["request"]["operation"] != job.identity["execution"])
        job.folder.mkdir()
        voice.write_new(job.folder/"launch", binding)
    launch(job)
    result = terminal(job)
    with exclusive(job.root):
        job.current()
        voice.write_new(job.folder/"final", result)
    return result


def main():
    # On Windows the suspended worker can share the dispatch stdout pipe
    # even with bInheritHandles=False. Only the bridge owns that protocol.
    if sys.argv[1:] == ["_worker"]:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
    host = provider()
    op = None
    try:
        if sys.argv[1:] == ["_worker"]:
            mode, binding = "_worker", host.worker_binding()
        else:
            require(len(sys.argv) == 1)
            wire = json.loads(sys.stdin.buffer.read(131072))
            mode, binding = wire["mode"], wire["binding"]
            require(mode != "_worker")
        op = qa.identifier(binding["request"]["operation"])
        result = handle(host, mode, binding)
        if mode != "_worker":
            print(json.dumps(result), flush=True)
    except BaseException as error:
        try:
            if op and getattr(host,"spec",None) and host.spec.work.is_dir():
                import traceback
                frames = traceback.extract_tb(error.__traceback__)
                voice.write_new(host.spec.work/(mode+".failure.json"),
                                dict(error=type(error).__name__,winerror=getattr(error,"winerror",None),
                                     frames=[[Path(f.filename).name,f.name,f.lineno] for f in frames[-8:]]))
        finally:
            stop(host, op)
        raise


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print('{"state":"STOP UNKNOWN"}', file=sys.stderr)
        sys.exit(1)
