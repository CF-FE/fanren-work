"""Offline builder for a side-by-side Win release. No service or Guard calls."""
import json
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import re
import sys
from uuid import UUID

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import install_host416 as package
from state416 import need, plain, save, read

ROOT = PureWindowsPath("C:/ProgramData/FanrenAudioLocal")
INT4 = "C:/ProgramData/FanrenAudioRuntime416/venv/Scripts/python.exe"
SKILL = "8061a7396b47c217ffd1d1a735704d003c5e079fa58bbceb1d241923f35fda2e"
CONTRACT = "3a3a7a3ad780328d95f37df08cee2d32cea154157deb634ec3871720b35c4242"


def digest(path):
    return sha256(plain(path).read_bytes()).hexdigest()


def inventory(root):
    return {p.relative_to(root).as_posix():digest(p) for p in sorted(root.rglob("*")) if p.is_file()}


def skill_pin(root):
    h=sha256()
    for key,value in sorted(inventory(root).items()):
        h.update(key.encode()+bytes(1)+bytes.fromhex(value))
    return h.hexdigest()


def replace(path,old,new):
    raw=path.read_text(encoding="utf8")
    need(raw.count(old)==1)
    path.write_bytes(raw.replace(old,new).encode())


# A new qualification must not select, resume or replace a previous task.
PROFILES = {
    "416": (ROOT, CONTRACT),
    "427": (PureWindowsPath("C:/ProgramData/FanrenAudioQA427"),
            "f9c99c955046bc170458f1b97173d254f787668ba21380ff80aabfa6948f49ac"),
    "426": (PureWindowsPath("C:/ProgramData/FanrenAudioQA426"),
            "16e21a977310fc05cd50b80175504003edaec602d097c0a4463e28c341cc2884"),
}


def build(skill,site,output,pin,*,assignment="416"):
    target, contract_pin = PROFILES[assignment]
    profile_file = HERE/"profiles"/(assignment+".json")
    need(skill_pin(skill)==SKILL and output.resolve()==output.absolute())
    cfg=read(site/"site.json",pin)
    profile=read(profile_file,contract_pin)
    scope=profile["scope"]
    principals=cfg["principals"]
    need(set(principals)=={"writer"})
    for sid in principals.values():
        need(re.fullmatch(r"S-1-5-21-\d+-\d+-\d+-\d+",sid))
    supervisor=cfg["supervisor"]
    need(str(UUID(supervisor))==supervisor and supervisor not in
         (scope["agent"],scope["reviewer"],profile["lead"]))
    need(cfg["launcher"]==INT4 and cfg["bridge_python"]==cfg["interpreter"])
    need(PureWindowsPath(cfg["interpreter"]).is_absolute())
    for name in ("launcher","interpreter","bridge_python"):
        need(re.fullmatch("[a-f0-9]{64}",cfg["pins"][name]))
    output.mkdir(mode=0o700)
    program=output/"program"
    package.stage(program,skill/"scripts/qa_client.py",package.aggregate(package.package()))
    save(output/"principals.json",principals)
    for name in ("cert.pem","endpoint.json","quant_factory.py"):
        path=site/name
        need(digest(path)==cfg["pins"][name])
        (program/name).write_bytes(path.read_bytes())
    for name in ("native_qualification.py","policy.py","reply_client.py"):
        (program/name).write_bytes(package.install416.guard_bytes(name))
    for name in ("local_task.py","runtime_local.py"):
        if not (program/name).exists():
            (program/name).write_bytes((HERE/name).read_bytes())
    # Only the protected copy is runnable. Keep the upstream templates unchanged.
    original="D:/fanren-work/_preparation/qwen-quant-1p7b-20261030-1/venv/Scripts/python.exe"
    for name in ("runtime_local.py", "qa416.py"):
        replace(program/name, original, INT4)
    replace(program/"managed_voice.py", "    controls, _, versions = runtime.check_environment(full=False)",
            f"    runtime.PYTHON = Path({INT4!r})\n    controls, _, versions = runtime.check_environment(full=False)")
    if target != ROOT:
        replace(program/"state416.py", ROOT.as_posix(), target.as_posix())
        replace(program/"acl416.ps1", str(ROOT), str(target))
        replace(program/"local_task.py", CONTRACT, contract_pin)
    pins={k:v for k,v in inventory(output).items() if "/" not in k}
    pins.update({k:v for k,v in inventory(program).items() if k not in ("host416.py","qa416.py")})
    pins.update({k:cfg["pins"][k] for k in ("launcher","interpreter","bridge_python")})
    release=dict(workspace=scope["workspace"],project=scope["project"],supervisor=supervisor,
                 launcher=str(PureWindowsPath(INT4)),interpreter=cfg["interpreter"],bridge_python=cfg["bridge_python"],pins=pins)
    save(output/"release.json",release)
    replace(program/"host416.py","DEPLOYMENT = None","DEPLOYMENT = "+repr(digest(output/"release.json")))
    replace(program/"qa416.py","RELEASE = None","RELEASE = "+repr(digest(program/"host416.py")))
    # Preserve the upstream bytes separately. Only derived files change.
    scripts=output/"skill"/"scripts"
    scripts.mkdir(parents=True)
    for name in inventory(skill):
        dst=output/"skill"/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes((skill/name).read_bytes())
    (scripts/"claim416.py").write_bytes(plain(HERE/"claim416.py").read_bytes())
    client=scripts/"qa_client.py"
    if target != ROOT:
        replace(scripts/"station.py", ROOT.as_posix(), target.as_posix())
    bridge=((target/"program"/"qa416.py").as_posix(),digest(program/"qa416.py"))
    replace(client,"RELEASE = None","RELEASE = "+repr(bridge))
    replace(client,'[sys.executable, "-B", "-I", "-S", str(program)]',
            f'[{INT4!r}, "-B", "-I", str(program)]')
    replace(client,'    wire = json.dumps',f'    require(hashlib.sha256(protected(Path({INT4!r}))).hexdigest()=={pins["launcher"]!r})\n    wire = json.dumps')
    replace(client,'else 15, check=True','else 90, check=True')
    replace(scripts/"audio.py",digest(program/"qa_contract.py"),digest(client))
    (output/"contract.json").write_bytes(profile_file.read_bytes())
    (output/"maintain.ps1").write_bytes((HERE/"maintain.ps1").read_bytes())
    if target != ROOT:
        replace(output/"maintain.ps1", str(ROOT), str(target))
    files=inventory(output)
    save(output/"manifest.json",files)
    return verify(output,digest(output/"manifest.json"))


def verify(root,pin):
    files=read(root/"manifest.json",pin)
    actual=inventory(root)
    actual.pop("manifest.json")
    need(actual==files)
    return dict(manifest=pin,skill=skill_pin(root/"skill"),files=files,enabled=False)


if __name__=="__main__":
    if sys.argv[1]=="build-assignment":
        _,_,assignment,skill,site,out,pin=sys.argv
        result=build(Path(skill),Path(site),Path(out),pin,assignment=assignment)
    elif sys.argv[1]=="build":
        _,_,skill,site,out,pin=sys.argv
        result=build(Path(skill),Path(site),Path(out),pin)
    else:
        _,mode,out,pin=sys.argv
        need(mode=="verify")
        result=verify(Path(out),pin)
    print(json.dumps(result,sort_keys=True))
