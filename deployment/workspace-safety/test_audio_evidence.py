"""Synthetic only. No business identifiers or input material."""
import hashlib
import json
import unittest

from audio_evidence import audit


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj).encode()


def fixture(change=None):
    base = {"loaded_revision": None}
    models = {"CustomVoice": {"revision": "rev"}, "Base": base}
    turns, roles, cards, lines, delta, builtin, orig = {}, {}, [], [], [], [], []
    for name, slot in (("one", "A"), ("two", "B"), ("three", "C")):
        text, direction = sha(slot.encode()), sha(name.encode())
        turns[slot] = dict(text=text, direction=direction, role_key=name, pilot=True)
        orig.append(dict(id=slot, role=name, start_byte=0, end_exclusive=1,
                         sha256=text, direction_sha256=direction))
        lines.append([slot, name, "True", "0", "1", text, direction, "shared", "禁用"])
        delta.append([name, slot, slot, "", "", "", "", text, direction, "禁用"])
        role = dict(key=name, slots=[slot], enabled=False, approval_id=None,
                    entry_id=None, registration_revision=None)
        if name == "three":
            role.update(model="Base", audition_id=None, contract_file_id=None, reference_id=None,
                        contract_sha256=text, reference_sha256=direction)
        else:
            row = [name, slot, text, direction, slot, "zh", "rev", "shared", "禁用"]
            builtin.append(row)
            rec = dict(first=slot, role=name, speaker="shared", directions={slot: name},
                       source_row_sha256=sha("\t".join(row).encode()))
            cards.append(rec)
            role.update(model="CustomVoice", recipe=rec, language="zh", first_text_sha256=text)
        roles[name] = role
    if change:
        change(roles, lines)
    for name, role in roles.items():
        raw = json.dumps(["test", "scope", name, models[role["model"]], role], sort_keys=True, indent=2)
        role["fingerprint"] = sha(raw.encode())

    def table(header, rows):
        return ("\t".join(header.split()).replace("preset", "builtin_presets 预置") + "\n" + "\n".join("\t".join(r) for r in rows)).encode()
    files = {
        "roles.tsv": table("禁用核对差异 本集首个出现 先行轮 现役LibraryID 登记修订 现役参考摘要 技术批准号 历史合同SHA256 历史参考SHA256 执行", delta),
        "turns.tsv": table("轮号 独立角色 先行 口播起字节 止不含 正文SHA256 表演SHA256 业务选择或候选 执行", lines),
        "first.tsv": table("独立角色 拟正式首槽 首槽原句SHA256待冻结 首槽表演SHA256 反查轮号 语言 模型修订 preset 执行", builtin),
        "source.json": encode(dict(project_id="test", expires_at="d", execution_permitted=False,
                                   roles={r["role"]: dict(turns=[r["id"]]) for r in orig},
                                   sources=dict(check_only=dict(sha256="src")), turns=orig, pilot_turns=list(turns)))}
    files["cards.json"] = encode(dict(cards=cards, input_sha256="src", base_sha256=sha(files["first.tsv"])))
    common = dict(state="isolated-disabled", project="test", purpose="scope", models=models,
                  inputs={k: sha(v) for k, v in files.items()})
    files["index.json"] = encode(dict(common, roles=[{k: r[k] for k in ("key", "slots", "model", "fingerprint")}
                                                    for r in roles.values()]))
    files["candidate.json"] = encode(dict(common, authority="test", execution_permitted=False,
                                         expires="d", roles=roles, turns=turns))
    return files


class AudioEvidence(unittest.TestCase):
    def test_shared_preset_and_last_row(self):
        result = audit("test", fixture())
        self.assertEqual((result["roles"], result["turns"], result["presets"], result["first_slots"]), (3, 3, 1, 2))
        for change in (lambda roles, rows: roles["two"].update(key="one"),
                       lambda roles, rows: roles["three"].pop("entry_id"),
                       lambda roles, rows: roles["three"].update(enabled=0),
                       lambda roles, rows: roles["two"].update(reference_id=None),
                       lambda roles, rows: rows[-1].__setitem__(5, "invalid"),
                       lambda roles, rows: rows[-1].__setitem__(-1, "active"),
                       lambda roles, rows: rows.pop()):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit("test", fixture(change))

    def test_fingerprint_and_scope(self):
        files = fixture()
        with self.assertRaisesRegex(ValueError, "input_binding"):
            audit("elsewhere", files)
        data = json.loads(files["candidate.json"])
        data["roles"]["three"]["fingerprint"] = "0"*64
        files["candidate.json"] = encode(data)
        with self.assertRaisesRegex(ValueError, "role_fingerprint"):
            audit("test", files)
