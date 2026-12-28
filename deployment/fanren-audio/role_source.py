"""Read the two approved role contracts as data, without invoking any episode program."""
import csv
from hashlib import sha256
import json

# Compare archived request metadata only. These identifiers never select runnable code.
HISTORICAL = {"11-07":"c91cf7ec9b71292df30698963f7da8000c2d48a368f03abcd6d1a7d61c60bded",
              "11-08":"1ea97a641c404c3f8362567ef3565efb7acead9edd44fade7a218aeb184861e3"}
FIRST = {"11-07":"8e998bbd3d382988a771139e9b10482d3850fe7797c1c891fe496b412f740ccc",
         "11-08":"a8c0ec17dc0f782688d19275365c6f2c7a932b679987f1f87ead09e7a20f22fd"}
ROLES = {
    "11-07":{"青元子":dict(character_id="C139", instruct="中文角色对白。苍老沉稳的男声，吐字清楚，气息稳健，音色厚实略带沙哑，语速舒缓自然。")},
    "11-08":{"青元子":dict(character_id="C139", instruct="苍老沉稳、厚实略沙哑；以正常连续语速说完，句内短停，不拖词尾。"),
             "虚灵":dict(character_id="CLOU123-XULING", instruct="老者，举止强势；登门时锋利外露，私谈时转为冷静，不作怪叫。")},
}


def source_slot(turn, row, start, end):
    return dict(id=f"T{turn}_{start:03}_{end:03}", turn=turn, start=start, end=end, speaker=row["speaker"],
                sha256=sha256(row["spoken_text"][start:end].encode()).hexdigest())


def read_frozen(folder,issue,profile,file):
    name, version = profile["episode"], profile["version"]
    roles = ROLES[name]
    inputs = folder / "inputs"
    plan = "turns-v1.json" if name == "11-07" else "11-08-v2-production.json"
    source = file(inputs / f"{name}-{version}.tsv", profile["source_sha256"])
    manifest = json.loads(file(inputs / plan, profile["freeze_sha256"]))
    if manifest["script_sha256"] != profile["source_sha256"] or manifest.get("episode",name) != name:
        raise ValueError("wrong episode freeze")
    lines = csv.reader(source.decode().splitlines(),delimiter="\t",quoting=csv.QUOTE_NONE,strict=True)
    next(lines)
    rows, cast = {}, {}
    for n, (line,item) in enumerate(zip(lines,manifest["turns"],strict=True),1):
        key,speaker,evidence,text = line
        turn = f"{n:03}"
        if key.removeprefix("P") != turn or item != dict(turn="P"+turn, speaker=speaker,source=evidence,
                text=text,text_sha256=sha256(text.encode()).hexdigest()):
            raise ValueError("frozen turn mismatch")
        performance = "自然接话，咬清称谓" if name == "11-07" else {
            "012":"先清楚交代灵乳归属，再直接表明不容强取，连贯而不抢拍",
            "016":"直接提示韩立试放几只，简短自然",
            "032":"从封山准备转到瑶儿的顾虑，正常语速讲完，不煽情",
        }.get(turn,"按场景自然接话，咬清称谓")
        row = rows[turn] = dict(spoken_text=text,speaker=speaker,evidence=evidence,performance=performance)
        if speaker in roles:
            cast[turn] = dict(character_id=roles[speaker]["character_id"],source_slot=source_slot(turn,row,0,len(text)))
    return dict(issue_id=issue,episode=name,text_version=version,source_sha256=profile["source_sha256"],
                freeze_sha256=profile["freeze_sha256"],rows=rows,cast=cast)
