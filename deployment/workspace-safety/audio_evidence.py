"""Trusted audio evidence profile. Caller verifies the complete grant and strict input syntax."""
import csv
import hashlib
import io
import json
import re


class AudioError(ValueError):
    """Stable rule name only."""


def check(ok, reason):
    if not ok:
        raise AudioError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def keyed(rows, column):
    result = {row[column]: row for row in rows}
    check(result and len(result) == len(rows) and all(result), "empty_or_duplicate_key")
    return result


def audit(project, files):
    try:
        return verify(project, files)
    except (KeyError, TypeError, IndexError, AttributeError, csv.Error):
        raise AudioError("audio_schema") from None


def verify(project, files):
    check(len(files) == 7, "audio_count")
    docs, hashes = {}, {}
    for name, raw in files.items():
        if name.endswith(".json"):
            doc = json.loads(raw.decode("utf-8-sig"))
            matches = [k for k in ("authority", "cards", "project_id", "state")
                     if k in doc and not (k == "state" and "authority" in doc)]
            check(len(matches) == 1, "audio_shape")
            kind = matches[0]
        else:
            check(name.endswith(".tsv"), "audio_format")
            rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), delimiter="\t"))
            matches = [k for k in ("轮号", "禁用核对差异", "拟正式首槽") if k in rows[0]]
            check(len(matches) == 1, "audio_shape")
            kind = matches[0]
            check(all(x["执行"] == "禁用" for x in rows), "not_disabled")
            doc = keyed(rows, "独立角色" if kind == "拟正式首槽" else kind)
        check(kind not in docs, "duplicate_input")
        docs[kind] = doc
        if kind not in ("authority", "state"):
            hashes[name] = digest(raw)
        if kind == "拟正式首槽":
            builtin_hash = digest(raw)

    v, idx, src, hand = (docs[k] for k in ("authority", "state", "project_id", "cards"))
    table, delta, builtin = (docs[k] for k in ("轮号", "禁用核对差异", "拟正式首槽"))
    check(v["project"] == project == src["project_id"] and v["expires"] == src["expires_at"]
          and v["inputs"] == hashes and hand["base_sha256"] == builtin_hash
          and hand["input_sha256"] == src["sources"]["check_only"]["sha256"], "input_binding")
    check(v["state"] == "isolated-disabled" and v["execution_permitted"] is False
          and src["execution_permitted"] is False and v["models"]["Base"]["loaded_revision"] is None,
          "not_disabled")
    check(set(v["models"]) == {"Base", "CustomVoice"} and
          {k: val for k, val in idx.items() if k != "roles"} ==
          {k: v[k] for k in ("models", "purpose", "project", "state", "inputs")}, "index_binding")
    roles, turns = v["roles"], v["turns"]
    index, cards = keyed(idx["roles"], "key"), keyed(hand["cards"], "role")
    check(roles.keys() == delta.keys() == src["roles"].keys()
          and len(index) == len(roles) and set(index) == {x["key"] for x in roles.values()}
          and cards.keys() == builtin.keys() == {r for r in roles if roles[r]["model"] == "CustomVoice"},
          "role_coverage")
    groups = {role: [] for role in roles}
    source = keyed(src["turns"], "id")
    pilots = []
    check(list(table) == list(source) and table.keys() == turns.keys(), "turn_coverage")
    for key, row in table.items():
        orig, turn = source[key], turns[key]
        role = row["独立角色"]
        groups[role].append(key)
        check(orig["role"] == role and roles[role]["key"] == turn["role_key"]
              and row["先行"] == str(turn["pilot"]) and type(turn["pilot"]) is bool
              and row["口播起字节"] == str(orig["start_byte"]) and row["止不含"] == str(orig["end_exclusive"]),
              "turn_binding")
        if turn["pilot"]:
            pilots.append(key)
        for field, col, attr in (("text", "正文SHA256", "sha256"), ("direction", "表演SHA256", "direction_sha256")):
            check(turn[field] == row[col] == orig[attr] and re.fullmatch("[0-9a-f]{64}", turn[field]),
                  "turn_hash")
    check(pilots == src["pilot_turns"], "pilot_coverage")
    pilot_set, firsts, speakers = set(pilots), set(), set()
    references = ("audition_id", "contract_file_id", "reference_id")
    for name, role in roles.items():
        slots, prior, model = groups[name], delta[name], role["model"]
        check(slots == role["slots"] == src["roles"][name]["turns"] and slots[0] == prior["本集首个出现"]
              and prior["先行轮"] == ",".join(s for s in slots if s in pilot_set), "role_slots")
        check(role["enabled"] is False and all(role[k] is None for k in
              ("approval_id", "entry_id", "registration_revision"))
              and all(prior[k] == "" for k in ("现役LibraryID", "登记修订", "现役参考摘要", "技术批准号")),
              "active_role")
        if model == "Base":
            check(all(role[k] is None for k in references) and role["contract_sha256"] == prior["历史合同SHA256"]
                  and role["reference_sha256"] == prior["历史参考SHA256"], "base_binding")
        else:
            check(model == "CustomVoice" and all(k not in role for k in references), "custom_shape")
            rec, row = cards[name], builtin[name]
            first, speaker = rec["first"], rec["speaker"]
            check(role["recipe"] == rec and first in slots and first == row["拟正式首槽"]
                  and turns[first]["text"] == role["first_text_sha256"] == row["首槽原句SHA256待冻结"]
                  and turns[first]["direction"] == row["首槽表演SHA256"]
                  and row["反查轮号"] == ",".join(slots) and row["语言"] == role["language"]
                  and row["模型修订"] == v["models"][model]["revision"]
                  and rec["source_row_sha256"] == digest("\t".join(row.values()).encode()), "first_slot")
            check(speaker == row["builtin_presets 预置"] and set(slots) == rec["directions"].keys()
                  and all(table[s]["业务选择或候选"] == speaker and
                          digest(rec["directions"][s].encode()) == turns[s]["direction"] for s in slots),
                  "preset_binding")
            firsts.add(first)
            speakers.add(speaker)
        body = {k: val for k, val in role.items() if k != "fingerprint"}
        raw = json.dumps([project, v["purpose"], name, v["models"][model], body],
                         sort_keys=True, ensure_ascii=False, indent=2).encode()
        check(role["fingerprint"] == digest(raw) and index[role["key"]] ==
              {k: role[k] for k in ("key", "model", "slots", "fingerprint")}, "role_fingerprint")

    return dict(checks=["input_links", "bidirectional_turns", "role_fingerprints", "preset_groups",
                        "pilot_first_slots", "disabled_and_nulls"],
                roles=len(roles), turns=len(turns), pilots=len(pilots), presets=len(speakers),
                preset_roles=len(cards), first_slots=len(firsts), pilot_first_slots=len(firsts & pilot_set),
                unverified=["source_truth", "rights", "freeze", "registry", "execution", "audio", "independence"])
