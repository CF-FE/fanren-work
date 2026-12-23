import hashlib
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
import wave

check = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/voice_sample_entry.py"))["check"]


class NewRole(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "fixture.wav"
        with wave.open(str(self.source), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", ""))
            stream.writeframes(bytes(480))
        data = self.source.read_bytes()
        self.index = dict(schema_version=1, samples=[])
        self.item = dict(role_id="C90001", role_name="模拟甲", sample_id="SIM1",
                         path="assets/voice-samples/C90001/sim-v1.wav",
                         bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                         adoption_ref="sim", source_ref="sim", permission_ref="sim",
                         adoption_scope="test", production_authorized_by_archive=False)

    def test_add_then_reuse_in_simulation_only(self):
        self.assertEqual(check(self.index, self.item, self.source), "new_candidate")
        self.assertEqual(self.index["samples"], [])
        self.index["samples"].append(self.item)
        self.assertEqual(check(self.index, self.item, self.source), "reuse")
        self.assertEqual(len(self.index["samples"]), 1)

    def test_refuse_conflicts(self):
        self.index["samples"].append(self.item)
        for patch in (dict(role_name="模拟乙"), dict(sample_id="other"), dict(role_id="C90002")):
            with self.assertRaises(ValueError):
                check(self.index, dict(self.item, **patch), self.source)

    def test_require_exact_approved_bytes_and_references(self):
        for patch in (dict(permission_ref=""), dict(adoption_ref=""), dict(source_ref=""),
                      dict(sha256="0"*64), dict(path="../bad.wav"), dict(bytes=0),
                      dict(production_authorized_by_archive=True)):
            with self.assertRaises(ValueError):
                check(self.index, dict(self.item, **patch), self.source)
