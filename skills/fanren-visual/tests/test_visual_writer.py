"""Run the real writer and Guard client. No account, sockets or live API."""
import base64
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SKILL.parents[2] / "workflow-by-multica/authorization"), str(SKILL / "scripts"), *sys.path]):
    import visual_writer as writer
    import visual_ai as ai


def fixture(mask=False):
    im = Image.new("RGBA", (1280, 1280), "white")
    if mask:
        im.putpixel((1, 1), (0, 0, 0, 0))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


class VisualWriter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.art, cls.mask = fixture(), fixture(True)

    def setUp(self):
        self.assertEqual(Path(writer.guard.__file__).resolve(), SKILL.parents[2] / "workflow-by-multica/authorization/guard_writer.py")
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(writer, "HOME", self.home))
        self.enterContext(patch.object(writer, "STATE", self.home / "receipts"))
        self.enabled = self.home / "enabled"
        self.enabled.write_text("417")
        self.enterContext(patch.object(writer, "ADMIN_UID", self.enabled.stat().st_uid))
        self.key = "sk-" + uuid4().hex
        keyfile = self.home / "openai.key"
        keyfile.write_text(self.key)
        keyfile.chmod(0o400)
        self.job = dict(card="417", revision="r1", mode="generate", prompt="山间一盏灯")
        self.task, self.token = str(uuid4()), "mat_" + "0" * 40
        self.site = ai.validate_registry(dict(schema=1, workspace=str(uuid4()), project=str(uuid4()),
                    agent=str(uuid4()), cards={"417": [str(uuid4()), "QA-VIS-01"]}))
        self.enterContext(patch.object(ai, "registry", return_value=self.site))
        self.enterContext(patch.object(writer, "registry", return_value=self.site))
        self.actor = dict(task=self.task, workspace=self.site["workspace"], project=self.site["project"],
                          issue=self.site["cards"]["417"][0], agent=self.site["agent"])
        approval = uuid4()
        scope = "native_" + approval.hex
        self.rule = dict(self.actor, action=ai.ACTION, adapter="external_effect", id=scope,
                         authorization_source=str(approval), review_ref=dict(id=str(uuid4())),
                         decision_id=scope, candidate="c", policy="p")
        self.bind()
        self.modes = []
        self.revoked = self.stop_at_commit = False
        self.enterContext(patch.object(writer.guard, "request", side_effect=self.request))
        self.counts = dict(input_tokens=3, output_tokens=7, total_tokens=10)
        self.submit = self.enterContext(patch.object(writer.image_transport, "submit",
                                                    return_value=(self.art, "req_1", self.counts)))

    def bind(self):
        subject, self.execution, _, _ = ai.freeze(self.job)
        self.assertEqual(self.execution, writer.guard.operation(ai.ACTION, subject, self.site["project"]))
        self.rule["executions"] = [self.execution]

    def request(self, token, payload):
        mode = payload["mode"]
        self.modes.append(mode)
        self.assertEqual(token, self.token)
        self.assertEqual(payload["task"], self.task)
        if mode == "resolve":
            return dict(actor=self.actor, action=ai.ACTION, bindings=[self.rule], minimum=2, path="enforced")
        self.assertEqual(payload["execution"], self.execution)
        self.assertEqual(payload["scope"], self.rule["id"])
        if mode == "report":
            return dict(execution=self.execution, status="writer_returned")
        prepared = mode == "prepare"
        if prepared:
            self.ticket = str(uuid4())
        else:
            self.assertEqual(mode, "consume")
            self.assertEqual(payload["ticket"], self.ticket)
            if self.stop_at_commit:
                self.enabled.write_text("stopped")
        return dict(payload, actor=self.actor, decision=self.rule["id"], candidate="c", policy="p",
                    action=ai.ACTION, reasons=["revoked"] if self.revoked and not prepared else [],
                    result="prepared" if prepared else "committed", version="a" * 64,
                    ticket=self.ticket if prepared else None)

    def test_registration_is_data_only(self):
        for change in (dict(cards={}), dict(schema=2), dict(enabled=True), dict(cards={"..": [str(uuid4()), "12-03"]}),
                       dict(cards={"777": [str(uuid4()), "../escape"]})):
            with self.assertRaises(ValueError):
                ai.validate_registry(dict(self.site, **change))
        with self.assertRaises(KeyError):
            ai.freeze(dict(self.job, card="777"))
        additional = dict(self.site, cards={"777": [str(uuid4()), "12-03"]})
        subject = ai.freeze(dict(self.job, card="777"), ai.validate_registry(additional))[0]
        self.assertEqual(subject["resource"], "12-03")
        self.submit.assert_not_called()

    def call(self, command="submit"):
        return writer.dispatch(command, self.task, self.token, self.job)

    def test_rebound_actor_cannot_read_old_receipts(self):
        self.call()
        other = str(uuid4())
        with patch.dict(self.actor, agent=other), patch.dict(self.site, agent=other):
            for command in ("usage", "recover"):
                with self.assertRaises(PermissionError):
                    self.call(command)
        self.assertEqual(self.submit.call_count, 1)

    def test_changed_registration_stops_send(self):
        changed = dict(self.site, project=str(uuid4()))
        with patch.object(writer, "registry", side_effect=[self.site, self.site, changed]):
            with self.assertRaises(PermissionError):
                self.call()
        self.submit.assert_not_called()

    def test_identity_before_access(self):
        for field in self.actor:
            with self.subTest(field=field), patch.dict(self.actor, {field: str(uuid4())}):
                for command in ("submit", "recover", "usage"):
                    with self.assertRaises(PermissionError):
                        self.call(command)
        self.submit.assert_not_called()
        self.assertEqual(set(self.modes), {"resolve"})

    def test_tampered_prompt_or_approval(self):
        with patch.dict(self.job, prompt="换景"), self.assertRaises(PermissionError):
            self.call()
        self.rule["authorization_source"] = str(uuid4())
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.modes, ["resolve", "resolve"])
        self.submit.assert_not_called()

    def test_revocation_between_prepare_and_commit(self):
        self.revoked = True
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.modes, ["resolve", "prepare", "consume"])
        self.submit.assert_not_called()

    def test_stop_before_and_after_commit(self):
        self.enabled.write_text("346")
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.modes, ["resolve"])
        self.enabled.write_text("417")
        self.stop_at_commit = True
        with self.assertRaises(PermissionError):
            self.call()
        self.assertEqual(self.modes[-1], "consume")
        self.submit.assert_not_called()

    def test_generate_recover_and_repeat(self):
        result = self.call()
        self.assertEqual(self.modes, ["resolve", "prepare", "consume", "report"])
        self.assertEqual(base64.b64decode(result["image"]), self.art)
        receipt = result["receipt"]
        self.assertEqual(receipt["approval"], self.rule["authorization_source"])
        self.assertEqual(receipt["review"], self.rule["review_ref"]["id"])
        self.assertEqual(receipt["sha256"], ai.digest(self.art))
        self.assertEqual(self.call("recover"), result)
        with self.assertRaises(FileExistsError):
            self.call()
        self.assertEqual(self.modes.count("consume"), 1)
        self.submit.assert_called_once_with(self.key, self.execution, self.job["prompt"])
        (writer.STATE / "417" / self.execution / "original.png").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.call("recover")

    def test_edit_and_usage(self):
        self.call()
        self.job.update(mode="edit", base=base64.b64encode(self.art).decode(),
                        mask=base64.b64encode(self.mask).decode())
        with self.assertRaises(PermissionError):
            self.call()
        self.bind()
        result = self.call()
        self.submit.assert_called_with(self.key, self.execution, self.job["prompt"], self.art, self.mask)
        self.assertEqual(result["receipt"]["frozen"]["inputs"],
                         dict(base=ai.digest(self.art), mask=ai.digest(self.mask)))
        usage = self.call("usage")
        self.assertEqual(usage["known"], {k: v * 2 for k, v in self.counts.items()})
        self.assertEqual(usage["unknown"], [])
        self.assertEqual(len(usage["records"]), 2)

    def test_lost_response_is_unknown_and_never_resubmitted(self):
        self.submit.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.call()
        result = self.call("recover")
        self.assertNotIn("image", result)
        self.assertEqual(result["receipt"]["status"], "unknown")
        self.assertEqual(self.call("usage")["unknown"], [self.execution])
        with self.assertRaises(FileExistsError):
            self.call()
        self.submit.assert_called_once()
        self.assertEqual(self.modes.count("consume"), 1)


if __name__ == "__main__":
    unittest.main()
