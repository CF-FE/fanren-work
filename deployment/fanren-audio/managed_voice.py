"""One managed mono utterance. No CLI, episode imports, retry or multi-slot generation."""
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import random
import runpy
import secrets
import shutil
import sys
from types import ModuleType, SimpleNamespace
from uuid import UUID
import wave

PREP = Path("D:/fanren-work/_preparation")
RUNTIME = PREP / "qwen3-tts-rebuild-20261123"
ENTRY = RUNTIME / "qwen_int4_accept.py"
ENTRY_SHA = "c2b10d6a3b148ed153c8663192ab85d24e7cc89d837baccf1f3ecef4024adf4f"
SPEC_SHA = "fdd880d43e52a99d7cacbf85fa8d48146fa57f0c28c626869b1fcbb026a65999"
BASE_ID = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
BASE_REVISION = "fd4b254389122332181a7c3db7f27e918eec64e3"
MODEL_ID = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
MODEL_REVISION = "0c0e3051f131929182e2c023b9537f8b1c68adfe"
MANIFEST_SHA = "cb8764bcf3f25b12aa544f2803778dddeb3e92424405c4d745f77956dbd6c9f2"
NVML = dict(path="C:\\Windows\\System32\\nvml.dll", bytes=1555688,
            sha256="0b8a01f48e22d0bafd285ef9191389491b9039db4b6163cf245cee82a1942b9c")
MUTEX = r"Global\fanren-work.qwen-tts.gpu0"
WALL_SECONDS, PRIVATE_LIMIT, RATE = 180, 12 << 30, 24000
MAX_WAV_BYTES = 2 << 20


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def pin(controls, path, expected):
    controls.plain(path)
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, "input digest changed: " + path.name)
    return raw


def write_new(path, record):
    with path.open("x", encoding="ascii") as stream:
        print(json.dumps(record, ensure_ascii=True), file=stream)
        stream.flush()
        os.fsync(stream.fileno())


def read_object(controls, path):
    controls.plain(path)
    raw = path.read_bytes()
    value = json.loads(raw)
    require(isinstance(value, dict), "invalid receipt")
    return value, sha256(raw).hexdigest()


def resources(controls, nvml):
    gpu = nvml.memory()
    budget = min(3 * gpu["total"] // 4, gpu["free"])
    ram, disk = controls.ram()["available"], shutil.disk_usage(RUNTIME).free
    require(budget > 0 and min(ram, disk) >= 20 << 30, "insufficient GPU, RAM or disk")
    return dict(gpu=gpu, budget_bytes=budget, ram_free_bytes=ram, disk_free_bytes=disk)


SAMPLE_KEYS = ("temperature", "top_p", "top_k", "subtalker_temperature",
               "subtalker_top_p", "subtalker_top_k")
BASE_KEYS = {*SAMPLE_KEYS, "max_new_tokens", "do_sample", "subtalker_dosample"}
BASE_OPTIONS = {"repetition_penalty", "non_streaming_mode"}


def check_base_generation(settings):
    """Preserve the nine-field profile. Extended profiles must pin both options."""
    require(isinstance(settings, dict) and set(settings) in (BASE_KEYS, BASE_KEYS | BASE_OPTIONS)
            and settings["do_sample"] is settings["subtalker_dosample"] is True
            and type(settings["max_new_tokens"]) is int and 0 < settings["max_new_tokens"] <= 2048,
            "unsupported Base generation")
    if "repetition_penalty" in settings:
        penalty = settings["repetition_penalty"]
        require(type(penalty) in (int, float) and math.isfinite(penalty) and penalty > 0
                and settings["non_streaming_mode"] is True, "unsupported Base options")


def base_binding(base, unit):
    # Never serialize reference PCM or its transcript in requests or Guard subjects.
    require((base["model"], base["model_revision"], base["model_manifest_sha256"]) ==
            (BASE_ID, BASE_REVISION, MANIFEST_SHA), "unknown Base model")
    require(base["approved"] is True and base["purpose"] == "internal_episode"
            and "P"+unit["source_slot"]["turn"] in base["turns"]
            and base["speaker"] == unit["source_slot"]["speaker"]
            and unit["identity_note"] == base["role"] == base["character_id"] and unit["preset"] == "base_fixed_reference"
            and unit["language"] == "Chinese" and unit["instruct"] == ""
            and type(unit["seed"]) is int and unit["seed"] == base["seed"]
            and str(UUID(base["approval_id"])) == base["approval_id"] and UUID(base["approval_id"]).int,
            "Base role or seed changed")
    wav, text = base["reference_bytes"], base["reference_text"]
    require(type(wav) is bytes and sha256(wav).hexdigest() == base["reference"]["sha256"] == base["wav_sha"]
            and len(wav) == 44 + 2 * base["frames"] and text.strip()
            and sha256(text.encode()).hexdigest() == base["text_sha256"] == base["text_sha"], "Base reference changed")
    settings = unit["generation"]
    approved = base["generation"]
    check_base_generation(approved)
    check_base_generation(settings)
    require(set(base["sampling"]) == set(SAMPLE_KEYS) and settings.keys() == approved.keys()
            and settings["max_new_tokens"] <= approved["max_new_tokens"]
            and all(type(settings[k]) is type(approved[k]) and settings[k] == approved[k]
                    for k in settings if k != "max_new_tokens")
            and all(type(settings[k]) is type(base["sampling"][k]) and settings[k] == base["sampling"][k]
                    for k in SAMPLE_KEYS), "Base sampling changed")
    return dict(reference_sha256=base["reference"]["sha256"], reference_text_sha256=base["text_sha256"],
                original_sha256=base["original"]["sha256"], approval_id=base["approval_id"])


def load_context(rows, adapter_sha256, held=None, *, base=None):
    require(sys.flags.isolated and sys.dont_write_bytecode, "isolated interpreter required")
    raw = ENTRY.read_bytes()
    require(ENTRY.resolve() == ENTRY and sha256(raw).hexdigest() == ENTRY_SHA, "runtime changed")
    runtime = ModuleType("managed_runtime")
    runtime.__file__ = str(ENTRY)
    exec(compile(raw, str(ENTRY), "exec"), vars(runtime))
    spec = PREP / "qwen-quant-1p7b-20261030-1/runtime-spec.json"
    require(runtime.digest(spec) == SPEC_SHA, "runtime spec changed")
    controls, _, versions = runtime.check_environment(full=False)
    for path in (ENTRY, spec, RUNTIME / "python-cache"):
        controls.plain(path)
    kind, model_id, revision = ("custom_voice", MODEL_ID, MODEL_REVISION) if base is None else (
        "base", BASE_ID, BASE_REVISION)
    model_path = runtime.MODEL_ROOT / kind
    manifest = runtime.MODEL_ROOT.parent / "source-plan/model-preparation-source-manifest.json"
    model, = [x for x in json.loads(pin(controls, manifest, MANIFEST_SHA))["models"] if x["id"] == kind]
    files = {x["path"]: x for x in model["files"]}
    require((model["repo"], model["project_huggingface_revision"]) == (model_id, revision)
            and len(files) == len(model["files"]) and (base is not None or len(files) == 13),
            "unexpected model")
    if base is not None:
        # The pinned manifest defines the exact Base inventory. Reject unpinned
        # sidecars or alternate weights before loading through Transformers.
        require(any(k.endswith(".safetensors") for k in files)
                and set(files) == {p.relative_to(model_path).as_posix() for p in model_path.rglob("*") if p.is_file()},
                "unexpected Base inventory")
    for name, item in files.items():
        path = model_path / name
        controls.plain(path)
        require(path.is_file() and path.stat().st_size == item["bytes"], "model file drift")
        if held is not None:
            handle = controls.HeldInput(path)
            held.callback(handle.close)
            require(handle.before["bytes"] == item["bytes"] and runtime.digest(path) == item["sha256"]
                    and handle.info() == handle.before, "model bytes changed")
    config = json.loads(pin(controls, model_path / "config.json", files["config.json"]["sha256"]))
    pin(controls, model_path / "README.md", files["README.md"]["sha256"])
    require((config["tts_model_type"], config["tts_model_size"], config["tokenizer_type"]) ==
            (kind, "1b7", "qwen3_tts_tokenizer_12hz")
            and "chinese" in config["talker_config"]["codec_language_id"], "unsupported speech model")
    return SimpleNamespace(core=sys.modules[__name__], controls=controls, versions=versions,
                           runtime=runtime, rows=rows, adapter_sha256=adapter_sha256,
                           model_path=model_path, model_id=model_id, model_revision=revision, base=base,
                           base_files_verified=base is not None and held is not None,
                           customvoice_files_verified=len(files) if held is not None and base is None else 0)


def wave_info(controls, path, expected=None):
    controls.plain(path)
    require(44 < path.stat().st_size <= MAX_WAV_BYTES, "invalid mono WAV size")
    raw = path.read_bytes()
    with wave.open(io.BytesIO(raw), "rb") as stream:
        frames = stream.getnframes()
        require(stream.getparams()[:3] == (1, 2, RATE) and stream.getcomptype() == "NONE"
                and len(raw) == frames * 2 + 44, "invalid mono WAV format")
        pcm = stream.readframes(frames)
        require(len(pcm) == frames * 2 and any(pcm) and (expected is None or pcm == expected), "PCM mismatch")
    return dict(path=str(path), sha256=sha256(raw).hexdigest(), frames=frames, bytes=len(raw),
                sample_rate=RATE, channels=1, bits=16, seconds=frames / RATE)


def require_execution(ticket):
    require(ticket.get("verify_only",False) is False
            and ticket.get("execution_permitted",True) is True
            and ticket.get("scope",{}).get("verify_only",False) is False
            and ticket.get("mode") not in ("verify_only", "check", "probe"),
            "verification cannot launch a generation")


class Job:
    def __init__(self, ctx, *, episode, entry, output, trigger, nonce_env, budget_env, action_key, extra, ticket, action, claim_subject):
        require_execution(ticket)
        require(action in ("recording.produce", "recording.rework"), "unknown voice action")
        self.ticket, self.operation, self.claim_subject = ticket, action, claim_subject
        self.ctx, self.entry, self.output = ctx, Path(entry), Path(output)
        self.nonce_env, self.budget_env, self.action = nonce_env, budget_env, action_key
        self.extra = extra
        self.scope, self.first_sha, self.trigger = episode.SCOPE, episode.FIRST_SHA, trigger

    def request_binding(self, ctx, slot, directory):
        require(ctx is self.ctx and directory == self.output and directory.name == slot
                and list(ctx.units) == [slot], "unexpected job coordinates")
        unit = ctx.units[slot]
        require(unit["source_slot"]["id"] == slot and unit["phrases"] ==
                [dict(source_slot=unit["source_slot"], spoken_text=unit["spoken_text"])], "single slot required")
        base = getattr(ctx, "base", None)
        extra = {}
        if base is not None:
            scope = base["episode_scope"]
            require(scope["issue_id"] == self.scope["issue_id"] and scope["episode"] == self.scope["episode"]
                    and scope["version"] == self.scope["text_version"]
                    and all(scope[k] == self.ticket[k] for k in ("workspace_id", "project_id", "issue_id")),
                    "Base scope changed")
            extra["base_binding"] = base_binding(base, unit)
        else:
            require(unit.get("preset") != "base_fixed_reference", "missing Base inputs")
        return {**unit, **self.extra, **extra, **{k:self.scope[k] for k in
                ("issue_id", "episode", "text_version", "source_sha256", "freeze_sha256")},
                "trigger_comment_id":self.trigger, "first_pieces_sha256":self.first_sha,
                "model":BASE_ID if base is not None else MODEL_ID,
                "model_revision":BASE_REVISION if base is not None else MODEL_REVISION, "model_manifest_sha256":MANIFEST_SHA,
                "model_path":str(ctx.model_path), "adapter_sha256":ctx.adapter_sha256,
                "runtime_entry_sha256":ENTRY_SHA, "runtime_spec_sha256":SPEC_SHA,
                "gpu_controls_sha256":ctx.runtime.CURRENT_CONTROLS_SHA, "nvml_sha256":NVML["sha256"],
                "versions":ctx.versions, "method":"generate_voice_clone" if base is not None else "generate_custom_voice", "max_generation_calls":1,
                "output":str(directory / (slot + ".wav"))}

    def read_request(self, ctx, slot, directory):
        expected = self.request_binding(ctx, slot, directory)
        request, digest = read_object(ctx.controls, directory / "request.json")
        if getattr(ctx, "base", None) is not None:
            require(base_binding(ctx.base, request) == expected["base_binding"], "Base request drift")
        require(all(request[k] == v for k,v in expected.items()) and request["api_action"] == self.action
                and str(UUID(request["run_id"])) == request["run_id"], "request scope drift")
        return request, digest

    def read_slot(self, ctx, slot, directory):
        try:
            request, digest = self.read_request(ctx, slot, directory)
            terminal, begin, returned, receipt = [
                read_object(ctx.controls, directory / (name + ".json"))[0]
                for name in ("run","generate-begin","generate-return","wave")]
            job, mutex = terminal["job"], terminal["mutex"]
            require(terminal["request_sha256"] == digest and terminal["run_id"] == request["run_id"]
                    and mutex["name"] == MUTEX and mutex["released"] is True and mutex["closed"] is True
                    and mutex["session_id"] == request["session"] and job["suspended_before_job_assignment"] is True
                    and job["requested_private_limit"] == job["limit_readback"]["process_private"] ==
                    job["limit_readback"]["total_private"] == PRIVATE_LIMIT and job["time_limit_seconds"] == WALL_SECONDS
                    and all(type(job[k]) is int and job[k] == 0 for k in ("actual_exit_code","own_job_active_processes_after"))
                    and job["samples"] > 0 and job["stop_reason"] is None and not job["observation_failures"]
                    and not {"supervisor_error","reclaim_error","reclaim_status"}.intersection(job)
                    and not os.path.lexists(directory / "stop.txt"), "job not reclaimed cleanly")
            source = request["source_slot"]
            require(all(r["api_action"] == self.action for r in (terminal,begin,returned,receipt))
                    and begin["phrase_slots"] == [source] and begin["count"] == returned["count"] == returned["waveform_count"] == 1
                    and returned["sample_rate"] == RATE and receipt["readback"] == "exact_pcm"
                    and receipt["purpose"] == request["purpose"], "receipt mismatch")
            info = wave_info(ctx.controls, Path(request["output"]))
            require(all(receipt[k] == v for k,v in info.items()) and receipt["phrases"] == [dict(info,source_slot=source)],
                    "wave receipt drift")
            return dict(info, request_sha256=digest, run_id=request["run_id"], api_action=self.action), None
        except (KeyError, ValueError, TypeError, OSError, RuntimeError, EOFError, wave.Error) as exc:
            return None, dict(reason=str(exc), directory=str(directory))

    def subject(self, slot):
        unit = self.ctx.units[slot]
        fixed = dict(voice=unit, model=MODEL_REVISION, source=self.scope["source_sha256"],
                     freeze=self.scope["freeze_sha256"], authority=self.claim_subject["version"])
        if getattr(self.ctx, "base", None) is not None:
            fixed.update(model=BASE_REVISION, base_binding=base_binding(self.ctx.base, unit))
        version = sha256(json.dumps(fixed, sort_keys=True, separators=(",",":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        return dict(operation_id=self.action, resource=slot, version=version,
                    **{k:self.ticket[k] for k in ("workspace_id","project_id","issue_id","grant_id")})

    def parent(self, slot):
        require_execution(self.ticket)
        path = Path(__file__).resolve().with_name("guard_writer.py")
        require(path.resolve(strict=True) == path, "redirected Guard")
        guard = runpy.run_path(str(path))
        actor, token, rules = guard["resolve"]("recording.claim")
        require(self.scope["issue_id"] == actor["issue"] and self.claim_subject["resource"] == slot
                and self.claim_subject["grant_id"] == self.ticket["grant_id"]
                and all(actor[k] == self.claim_subject[k+"_id"] == self.ticket[k+"_id"]
                        for k in ("issue", "workspace", "project")), "foreign claim")
        execution = guard["operation"]("recording.claim", self.claim_subject, actor["project"])
        grant, = [r for r in rules if r["action"] == "recording.claim" and execution in r["executions"]]
        receipt = guard["request"](token, dict(task=actor["task"], scope=grant["id"], mode="receipt",
                                               execution=execution))
        expected_task=actor["task"]
        if self.ticket.get("previous_claim") is not None:
            import t001_carry as old
            require(self.ticket["previous_claim"]==old.LINK and self.ticket["run_id"]==actor["task"]
                    and old.target(self.ticket) and slot==old.SLOT and self.operation=="recording.produce",
                    "different retained claim")
            old.check_parent(receipt,actor["task"])
            expected_task=old.RUN
        require(receipt["status"] == "writer_returned" and receipt["execution"] == execution
                and receipt["scope"] == grant["id"] and receipt["task"] == expected_task
                and receipt["action"] == "recording.claim" and receipt["decision"] == grant["decision_id"],
                "unconfirmed parent claim")
        return guard, actor

    def preflight(self, slot):
        guard, actor = self.parent(slot)
        subject = self.subject(slot)
        current, token, rules = guard["resolve"](self.operation)
        require(current == actor, "generation task differs from claim")
        execution = guard["operation"](self.operation, subject, actor["project"])
        grant, = [r for r in rules if r["action"] == self.operation and r["adapter"] == "external_effect"
                  and execution in r["executions"] and all(r[k] == actor[k] for k in ("agent","issue","project","workspace"))]
        require(grant.get("verify_only",False) is False, "verification only")
        return guard, actor, token, grant, subject, execution

    def exchange(self, slot, context, prepared=None):
        guard, actor, token, grant, subject, execution = context
        mode = "consume" if prepared else "prepare"
        require(subject == self.subject(slot), "changed generation")
        req = dict(task=actor["task"],scope=grant["id"],execution=execution,mode=mode,
                   version=prepared["version"] if prepared else None, ticket=prepared["ticket"] if prepared else None,
                   references=dict(review=grant["review_ref"]))
        reply = guard["request"](token,req)
        require(reply["mode"] == mode and reply["result"] == ("committed" if prepared else "prepared")
                and reply["reasons"] == [] and reply["execution"] == execution and reply["references"] == req["references"]
                and reply["scope"] == grant["id"] and reply["decision"] == grant["decision_id"]
                and reply["action"] == self.operation and reply["candidate"] == grant["candidate"]
                and reply["policy"] == grant["policy"] and reply["purpose"] == grant["purpose"]
                and reply["level"] == grant["level"] and type(reply["remaining"]) is int
                and 0 <= reply["remaining"] <= grant["max_uses"]
                and all(reply["actor"][k] == actor[k] for k in ("workspace","project","issue","agent","task"))
                and guard["valid_hash"](reply["version"])
                and (reply["ticket"] is None and reply["version"] == req["version"] if prepared
                     else guard["valid_uuid"](reply["ticket"]) and reply["remaining"] > 0),
                "generation not confirmed")
        return dict(version=reply["version"], ticket=reply["ticket"])

    def prepare_local(self, ctx, slot, run, session, resources, actor):
        """Freeze the same request and environment before creating the suspended launcher."""
        require(ctx.base_files_verified if getattr(ctx,"base",None) is not None else ctx.customvoice_files_verified == 13, "model handles required")
        require(actor["task"] == run and ctx.controls.token_session()["Windows_session_id"] == session,
                "different local worker")
        request = self.request_binding(ctx, slot, self.output)
        nonce = secrets.token_hex()
        budget = resources["budget_bytes"]
        require(type(budget) is int and budget > 0, "missing budget")
        cache = self.output / "cache"
        ctx.controls.GPU_ADMISSION = dict(baseline_used=resources["gpu"]["used"], B=budget)
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME=str(cache),
                   NUMBA_CACHE_DIR=str(cache/"numba"), PYTHONNOUSERSITE="1")
        env.update({self.nonce_env:nonce, self.budget_env:str(budget),
                    "MULTICA_TASK_ID":actor["task"],"MULTICA_AGENT_ID":actor["agent"]})
        if env.get("MULTICA_TASK_ENV_FILE"):
            env.pop("MULTICA_TOKEN",None)
        # Only env stays with the original native launcher, never in the request.
        body = dict(request,run_id=run,api_action=self.action,session=session,
                    nonce_sha256=sha256(nonce.encode()).hexdigest())
        return json.dumps(body,ensure_ascii=True),env

    def publish_local(self, ctx, slot, frozen):
        body = json.loads(frozen)
        expected = self.request_binding(ctx, slot, self.output)
        require(body == dict(expected,run_id=body["run_id"],api_action=self.action,
                             session=ctx.controls.token_session()["Windows_session_id"],
                             nonce_sha256=body["nonce_sha256"]), "staged input changed")
        ctx.controls.plain(self.output.parent)
        self.output.mkdir()
        path = self.output / "request.json"
        write_new(path,dict(body,utc=ctx.controls.utc()))
        (self.output / "cache").mkdir()
        return ctx.runtime.digest(path)

    def launch(self, ctx, slot, run, session, nvml, resources):
        _, actor, *_ = self.preflight(slot)
        frozen,env = self.prepare_local(ctx,slot,run,session,resources,actor)
        digest = self.publish_local(ctx,slot,frozen)
        job = ctx.controls.supervise([],env,self.entry.parent,self.output,[self.output],nvml,
                                     WALL_SECONDS,PRIVATE_LIMIT,self.output/"stop.txt","qwen")
        return self.output, dict(run_id=run, api_action=self.action, request_sha256=digest, resources=resources, job=job)

    def worker(self, slot, check_current):
        nonce = os.environ.pop(self.nonce_env, "")
        ctx = self.ctx
        request, _ = self.read_request(ctx,slot,self.output)
        require(nonce and request["nonce_sha256"] == sha256(nonce.encode()).hexdigest()
                and request["session"] == ctx.controls.token_session()["Windows_session_id"], "worker mismatch")
        admitted = int(os.environ.pop(self.budget_env))
        require(admitted > 0 and not any(os.path.lexists(self.output / name) for name in
                ("parts","cuda.json","generate-begin.json","generate-return.json","wave.json","run.json","stop.txt",slot+".wav")),
                "original attempt already started")
        context = self.preflight(slot)
        guard, actor, token, grant, subject, execution = context
        check_current()
        def produce():
            check_current()
            require(self.subject(slot) == subject and self.read_request(ctx,slot,self.output)[0] == request,
                    "frozen generation changed")
            import bitsandbytes as bnb
            import numpy as np
            import quant_factory
            import qwen_tts
            import torch
            from qwen_tts.core.models.modeling_qwen3_tts import (
                Qwen3TTSForConditionalGeneration as Model,
                Qwen3TTSTalkerCodePredictorModelForConditionalGeneration as Predictor)
            from qwen_tts.inference.qwen3_tts_tokenizer import Qwen3TTSTokenizer
            from transformers import BitsAndBytesConfig
            from transformers.generation.utils import GenerationMixin

            # Cold imports can consume the ticket lifetime. Reserve before loading weights.
            check_current()
            prepared = self.exchange(slot,context)
            torch.set_num_threads(4)
            torch.set_num_interop_threads(4)
            torch.cuda.init()
            require(torch.cuda.device_count() == 1 and torch.version.cuda == "12.8"
                    and bnb.cextension.lib.compiled_with_cuda, "verified CUDA route unavailable")
            free, total = torch.cuda.mem_get_info(0)
            budget = min(admitted, free, 3 * total // 4)
            require(budget > 0, "no available GPU budget")
            torch.cuda.set_per_process_memory_fraction(budget / total, 0)
            write_new(self.output / "cuda.json", dict(free_after_context=free, total=total, budget_bytes=budget))
            path = str(self.ctx.model_path)
            factory = quant_factory.local_factory(qwen_tts.Qwen3TTSModel,Model,Qwen3TTSTokenizer,path,torch,print)
            wrapper = factory(path, quantization_config=quant_factory.make_config(BitsAndBytesConfig,torch,"int4"),
                              device_map={"":0}, dtype=torch.bfloat16, attn_implementation="sdpa", local_files_only=True,
                              trust_remote_code=False, use_safetensors=True, weights_only=True, offload_state_dict=False)
            base = getattr(ctx, "base", None)
            require(request["language"].lower() in wrapper.get_supported_languages(), "unsupported language")
            if base is None:
                require(request["preset"].lower() in wrapper.get_supported_speakers(), "unsupported preset")
            else:
                require(wrapper.model.config.tts_model_type == "base"
                        and callable(wrapper.create_voice_clone_prompt) and callable(wrapper.generate_voice_clone),
                        "unsupported Base runtime")
            settings = request["generation"]
            nested = dict(max_new_tokens=15, do_sample=settings["subtalker_dosample"],
                          output_hidden_states=True, return_dict_in_generate=True,
                          **{k:settings["subtalker_"+k] for k in ("top_p","top_k","temperature")})
            controls = self.ctx.controls
            routes = controls.load("managed_control_route", self.ctx.runtime.TOOLS / "control_input_route.v2.py")
            route = routes.ControlInputRoute(wrapper.model.talker.code_predictor,torch,Predictor,GenerationMixin,nested,print)
            try:
                for seed in (random.seed, np.random.seed, torch.manual_seed):
                    seed(request["seed"])
                require(not os.path.lexists(self.output/"stop.txt"), "supervisor stopped generation")
                check_current()
                current = self.preflight(slot)
                require(current[1:] == context[1:] and self.read_request(ctx,slot,self.output)[0] == request,
                        "generation context changed while loading")
                self.exchange(slot,current,prepared)
                check_current()
                require(not os.path.lexists(self.output/"stop.txt"), "stop after consumption, reconcile")
                source = request["source_slot"]
                write_new(self.output/"generate-begin.json",dict(api_action=self.action,count=1,phrase_slots=[source],utc=controls.utc()))
                if base is None:
                    waves, rate = wrapper.generate_custom_voice(text=request["spoken_text"], speaker=request["preset"],
                                language=request["language"], instruct=request["instruct"], **settings)
                else:
                    require(base_binding(base, request) == request["base_binding"], "Base request drift")
                    pcm = np.frombuffer(base["reference_bytes"], dtype="<i2", offset=44).astype(np.float32) / 32768
                    prompt = wrapper.create_voice_clone_prompt(ref_audio=(pcm, RATE),
                        ref_text=base["reference_text"], x_vector_only_mode=False)
                    require(len(prompt) == 1 and not os.path.lexists(self.output/"stop.txt"), "Base prompt stopped")
                    check_current()
                    waves, rate = wrapper.generate_voice_clone(text=request["spoken_text"], language=request["language"],
                                                              voice_clone_prompt=prompt, **settings)
                write_new(self.output/"generate-return.json",dict(api_action=self.action,count=1,waveform_count=len(waves),
                                                                 sample_rate=rate,utc=controls.utc()))
            finally:
                route.close()
            require(rate == RATE and len(waves) == 1, "unexpected waveform count or rate")
            samples = np.asarray(waves[0],dtype=np.float64)
            require(samples.ndim == 1 and 0 < samples.size <= (MAX_WAV_BYTES-44)//2
                    and np.isfinite(samples).all() and np.abs(samples).max() <= 1, "invalid waveform")
            pcm = np.minimum(np.rint(samples * 32768),32767).astype("<i2").tobytes()
            require(any(pcm), "silent waveform")
            path = Path(request["output"])
            with path.open("xb") as stream:
                with wave.open(stream,"wb") as out:
                    out.setparams((1,2,RATE,0,"NONE","not compressed"))
                    out.writeframes(pcm)
                stream.flush()
                os.fsync(stream.fileno())
            info = wave_info(controls,path,pcm)
            write_new(self.output/"wave.json",dict(info,api_action=self.action,phrases=[dict(info,source_slot=source)],
                                                  purpose=request["purpose"],readback="exact_pcm",listening="PENDING"))
        produce()
        try:
            response = guard["request"](token,dict(mode="report",task=actor["task"],scope=grant["id"],execution=execution))
            require(response == dict(status="writer_returned", execution=execution), "unconfirmed writer report")
        except Exception:
            print(f"Guard report pending {execution}; reconcile by ID",file=sys.stderr)
