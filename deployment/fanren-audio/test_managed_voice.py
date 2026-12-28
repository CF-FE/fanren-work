"""No model loads, no job launches and no business writes."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import managed_voice as voice


class Managed(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.output = root / "slot"
        (root / "guard_writer.py").touch()
        self.enterContext(patch.object(voice, "__file__", str(root/"managed_voice.py")))
        self.ctx = SimpleNamespace(customvoice_files_verified=13, units={"slot":dict(spoken_text="原件")},
                                   controls=SimpleNamespace(token_session=lambda:dict(Windows_session_id=7)))
        self.coords = dict(issue_id="i",workspace_id="w",project_id="p",grant_id="g")
        self.job = voice.Job(self.ctx,episode=SimpleNamespace(SCOPE=dict(self.coords,source_sha256="a",
                             freeze_sha256="b"),FIRST_SHA="first"),entry=root/"role_cast.py",output=self.output,
                             trigger="trigger",nonce_env="TEST_NONCE",budget_env="TEST_BUDGET",action_key="operation",
                             extra={},ticket=self.coords,action="recording.rework",
                             claim_subject=dict(self.coords,resource="slot",version="claim"))
        self.receipt = dict(status="writer_returned",task="run",execution="id",action="recording.claim",
                            decision="decision",scope="grant")
        actor = dict(task="run",issue="i",workspace="w",project="p",agent="a")
        rule = dict(id="grant",decision_id="decision",action="recording.claim",executions=["id"])
        self.calls = []
        self.grant = dict(actor,id="generation",decision_id="d",action="recording.rework",executions=["gen"],
                          adapter="external_effect", review_ref={"id":"review"}, candidate="c",purpose="test",policy="p",
                          level=2,max_uses=1)
        def exchange(token, req):
            if req["mode"]=="receipt":
                return self.receipt
            self.calls.append(req)
            raise PermissionError("no generation authority")
        self.guard = dict(resolve=lambda a:(actor,"fixture",[rule if a=="recording.claim" else self.grant]),
                          operation=lambda action,*args:"id" if action=="recording.claim" else "gen",
                          request=exchange,valid_hash=lambda x:x=="v", valid_uuid=lambda x:x=="ticket")
        self.enterContext(patch.object(voice.runpy, "run_path",return_value=self.guard))

    def worker(self):
        request = dict(nonce_sha256=sha256(b"x").hexdigest(), session=7)
        with patch.dict("os.environ", TEST_NONCE="x", TEST_BUDGET="1"), \
                patch.object(self.job, "read_request", return_value=(request,"digest")):
            self.job.worker("slot",lambda:None)

    def test_stage_in_memory_then_publish_original(self):
        import json
        request=dict(phrase="test")
        self.ctx.controls.plain=lambda _:None
        self.ctx.controls.utc=lambda:"now"
        self.ctx.runtime=SimpleNamespace(digest=lambda p:sha256(p.read_bytes()).hexdigest())
        with patch.object(self.job,"request_binding",return_value=request),patch.dict(
                voice.os.environ,MULTICA_TASK_ENV_FILE="fixture",MULTICA_TOKEN="fixture"):
            frozen,env=self.job.prepare_local(self.ctx,"slot","run",7,
                             dict(budget_bytes=50,gpu=dict(used=1)),dict(agent="a",task="run"))
            self.assertNotIn("MULTICA_TOKEN",env)
            self.assertEqual(sha256(env["TEST_NONCE"].encode()).hexdigest(),json.loads(frozen)["nonce_sha256"])
            self.assertEqual(env["TEST_BUDGET"],"50")
            with patch.dict(request,phrase="changed"),self.assertRaises(ValueError):
                self.job.publish_local(self.ctx,"slot",frozen)
            self.assertFalse(self.output.exists())
            self.job.publish_local(self.ctx,"slot",frozen)
            self.assertEqual(json.loads((self.output/"request.json").read_bytes()),dict(json.loads(frozen),utc="now"))
            with self.assertRaises(FileExistsError):
                self.job.publish_local(self.ctx,"slot",frozen)

    def test_no_cross_run_carry(self):
        with patch.dict(self.job.ticket,previous_claim="historical"),self.assertRaises(ValueError):
            self.job.parent("slot")

    def test_no_direct_launch_or_worker_without_confirmed_parent(self):
        for field in self.receipt:
            with self.subTest(field=field), patch.dict(self.receipt,{field:"other"}):
                with self.assertRaises(ValueError):
                    self.job.launch(self.ctx,"slot","run",7,None,{})
                with self.assertRaises(ValueError):
                    self.worker()
                self.assertFalse(self.output.exists())
        self.assertEqual(self.calls,[])

    def test_worker_rechecks_before_model_and_preserves_operation(self):
        # The host imports the GPU stack before requesting a short-lived ticket.
        from unittest.mock import Mock
        modules = {name: Mock() for name in (
            "bitsandbytes", "quant_factory", "numpy", "torch", "qwen_tts",
            "qwen_tts.core.models.modeling_qwen3_tts", "qwen_tts.inference.qwen3_tts_tokenizer",
            "transformers", "transformers.generation.utils")}
        with patch.dict("sys.modules", modules):
            for _ in range(2):
                with self.assertRaisesRegex(PermissionError, "no generation authority"):
                    self.worker()
        modules["torch"].cuda.init.assert_not_called()
        self.assertEqual(self.calls[0],self.calls[1])
        self.assertEqual(self.calls[0]["mode"],"prepare")
        self.assertEqual(self.calls[0]["execution"],"gen")
        subject = self.job.subject("slot")
        self.assertEqual(subject["operation_id"],"operation")
        self.ctx.units["slot"]["spoken_text"]="换版"
        self.assertNotEqual(self.job.subject("slot"),subject)
        self.assertFalse(self.output.exists())

    def test_verify_only_is_not_a_job(self):
        for change in (dict(verify_only=True),dict(scope={"verify_only":True}),dict(execution_permitted=False),
                       dict(mode="verify_only")):
            with patch.dict(self.coords,change), self.assertRaises(ValueError):
                self.worker()
        self.assertEqual(self.calls,[])

    def test_consumption_rechecks_exact_ticket_and_identity(self):
        context = self.job.preflight("slot")
        reply = dict(mode="prepare", result="prepared", reasons=[], execution="gen",
                     references={"review":self.grant["review_ref"]},scope="generation",decision="d",
                     action="recording.rework",candidate="c",policy="p",purpose="test",level=2,
                     actor=context[1],version="v",ticket="ticket",remaining=1)
        calls = []
        def read(token, request):
            calls.append(request)
            return reply
        self.guard["request"] = read
        prepared = self.job.exchange("slot",context)
        reply.update(mode="consume", result="committed",ticket=None,remaining=0)
        for change in (dict(actor=dict(reply["actor"],task="changed")),dict(result="blocked"),
                       dict(version="different"),dict(scope="other"),dict(ticket="ticket")):
            with patch.dict(reply,change), self.assertRaises(ValueError):
                self.job.exchange("slot",context,prepared)
        self.job.exchange("slot",context,prepared)
        self.assertEqual(calls[-1],dict(calls[0],mode="consume",ticket="ticket",version="v"))

    def test_complete_worker_with_isolated_model_and_real_wav(self):
        import json
        try:
            import numpy as np
        except ModuleNotFoundError:
            self.skipTest("worker PCM path requires NumPy, run in the audio environment")
        from uuid import uuid4
        from unittest.mock import Mock
        ctx, job = self.ctx, self.job
        events = []
        ctx.runtime = SimpleNamespace(CURRENT_CONTROLS_SHA="fixture", TOOLS=self.output)
        ctx.model_path = self.output / "synthetic"
        ctx.adapter_sha256 = "test"
        ctx.versions = {}
        ctx.controls.plain = lambda path: None
        ctx.controls.utc = lambda: "fixture"
        ctx.controls.load = lambda name, path: SimpleNamespace(
            ControlInputRoute=lambda *a: SimpleNamespace(close=lambda:events.append("closed")))
        slot = dict(id="slot")
        settings = dict(subtalker_dosample=True,subtalker_top_k=10,subtalker_top_p=0.9,subtalker_temperature=1)
        ctx.units["slot"].update(source_slot=slot, phrases=[dict(source_slot=slot,spoken_text="原件")],
                                 preset="Ryan",language="Chinese",generation=settings,instruct="清楚",seed=12)
        job.scope.update(episode="test",text_version="v1")
        job.extra["purpose"] = "test"
        self.output.mkdir()
        request = job.request_binding(ctx,"slot",self.output)
        request.update(nonce_sha256=sha256(b"x").hexdigest(),session=7,api_action="operation",run_id=str(uuid4()))
        voice.write_new(self.output/"request.json",request)
        actor = self.guard["resolve"]("recording.claim")[0]

        def exchange(token, req):
            mode = req["mode"]
            events.append(mode)
            if mode == "receipt":
                return self.receipt
            self.assertEqual(req["execution"],"gen")
            if mode == "report":
                self.assertTrue((self.output/"wave.json").exists())
                return dict(execution="gen",status="writer_returned")
            self.assertEqual(req["ticket"],"ticket" if mode=="consume" else None)
            return dict(mode=mode, result="prepared" if mode=="prepare" else "committed", reasons=[],
                        execution="gen", references=req["references"],scope="generation",decision="d",
                        action="recording.rework",candidate="c",policy="p",purpose="test",level=2,
                        actor=actor,version="v",ticket="ticket" if mode=="prepare" else None,remaining=int(mode=="prepare"))
        self.guard["request"] = exchange

        def generate(*, text, speaker, language, instruct, **params):
            self.assertEqual((text,speaker,language,instruct,params),("原件","Ryan","Chinese","清楚",settings))
            self.assertTrue((self.output/"generate-begin.json").exists())
            events.append("infer")
            return [[0.25,-0.25,0.5]], 24000
        model = Mock()
        model.get_supported_speakers.return_value = ["ryan"]
        model.get_supported_languages.return_value = ["chinese"]
        model.generate_custom_voice = generate
        factory = Mock()
        factory.local_factory.return_value = lambda path, **kwargs: events.append("load") or model
        torch = Mock()
        torch.cuda.device_count.return_value = 1
        torch.cuda.mem_get_info.return_value = (6,8)
        torch.version.cuda = "12.8"
        modules = {"torch":torch, "quant_factory":factory, "bitsandbytes":Mock(), "qwen_tts":Mock(),
                   "qwen_tts.core.models.modeling_qwen3_tts":Mock(), "qwen_tts.inference.qwen3_tts_tokenizer":Mock(),
                   "transformers":Mock(), "transformers.generation.utils":Mock()}
        with patch.dict("sys.modules",modules), patch.dict("os.environ",TEST_NONCE="x",TEST_BUDGET="4"), \
             patch.object(voice.random,"seed"), patch.object(np.random,"seed"):
            job.worker("slot",lambda:None)
        torch.cuda.set_per_process_memory_fraction.assert_called_once_with(0.5,0)
        self.assertEqual(events,["receipt","prepare","load","receipt","consume","infer","closed","report"])
        receipt = json.loads((self.output/"wave.json").read_bytes())
        self.assertEqual(receipt["sha256"],sha256((self.output/"slot.wav").read_bytes()).hexdigest())
        self.assertEqual((receipt["readback"],receipt["frames"]),("exact_pcm",3))
