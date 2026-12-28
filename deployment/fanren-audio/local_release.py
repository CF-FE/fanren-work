"""Offline builder for a side-by-side Win release. No service or Guard calls."""
import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import re
import sys
from uuid import UUID

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import install_host416 as package
from state416 import need, plain, save, read

TEMPLATE_ROOT = PureWindowsPath("C:/ProgramData/FanrenAudioLocal")
INT4 = "C:/ProgramData/FanrenAudioRuntime416/venv/Scripts/python.exe"
SKILL = "3e83305d8480067bb9ff4e8092cb46056cf2100a2550be4302826b66a362fd65"
TEMPLATE_CONTRACT = "3a3a7a3ad780328d95f37df08cee2d32cea154157deb634ec3871720b35c4242"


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


def assignment(profile):
    # The maintainer supplies an independently pinned profile, never a path
    # to an existing workload. Use the issue UUID as the only variable part.
    policy=read(HERE/"assignment-policy.json")
    scope=profile["scope"]
    need(set(profile)=={"scope","deadline","script","plan","inputs","episode","version",
                        "usage","lead","channel","items","generation"})
    need(set(scope)==set(policy["scope"])|{"issue","purpose","max_total"})
    need(all(type(scope[k]) is type(v) and scope[k]==v for k,v in policy["scope"].items()))
    need(profile["lead"]==policy["lead"] and profile["usage"]=="qa-only")
    issue=scope["issue"]
    need(isinstance(issue,str) and re.fullmatch(r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",issue)
         and UUID(issue).int and issue not in policy["retired_issues"])
    need(type(scope["max_total"]) is int and isinstance(profile["items"],list)
         and 0<len(profile["items"])==scope["max_total"])
    need(type(profile["deadline"]) is int and profile["deadline"]>0)
    expires=datetime.fromtimestamp(profile["deadline"],timezone.utc)
    target=PureWindowsPath("C:/ProgramData")/("FanrenAudio-"+issue)
    binding={k:scope[k] for k in ("workspace","project","agent","issue")}
    binding.update(directory=(target/"tasks"/issue/"work").as_posix(),
                   expires=expires.isoformat(timespec="milliseconds").replace("+00:00","Z"))
    return target,binding


def build(skill,site,output,pin,*,profile_file,contract_pin):
    need(skill_pin(skill)==SKILL and output.resolve()==output.absolute())
    need(isinstance(contract_pin,str) and re.fullmatch("[a-f0-9]{64}",contract_pin))
    need(isinstance(pin,str) and re.fullmatch("[a-f0-9]{64}",pin))
    cfg=read(site/"site.json",pin)
    need(set(cfg)=={"pins","principals","launcher","supervisor","interpreter","bridge_python"})
    contract=plain(profile_file).read_bytes()
    need(sha256(contract).hexdigest()==contract_pin)
    profile=json.loads(contract)
    target,_=assignment(profile)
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
        data=plain(site/name).read_bytes()
        need(sha256(data).hexdigest()==cfg["pins"][name])
        (program/name).write_bytes(data)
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
    replace(program/"state416.py", TEMPLATE_ROOT.as_posix(), target.as_posix())
    replace(program/"acl416.ps1", str(TEMPLATE_ROOT), str(target))
    replace(program/"local_task.py", TEMPLATE_CONTRACT, contract_pin)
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
    replace(scripts/"station.py", TEMPLATE_ROOT.as_posix(), target.as_posix())
    bridge=((target/"program"/"qa416.py").as_posix(),digest(program/"qa416.py"))
    replace(client,"RELEASE = None","RELEASE = "+repr(bridge))
    replace(client,'[sys.executable, "-B", "-I", "-S", str(program)]',
            f'[{INT4!r}, "-B", "-I", str(program)]')
    replace(client,'    wire = json.dumps',f'    require(hashlib.sha256(protected(Path({INT4!r}))).hexdigest()=={pins["launcher"]!r})\n    wire = json.dumps')
    replace(client,'else 15, check=True','else 90, check=True')
    replace(scripts/"audio.py",digest(program/"qa_contract.py"),digest(client))
    (output/"contract.json").write_bytes(contract)
    (output/"maintain.ps1").write_bytes((HERE/"maintain.ps1").read_bytes())
    replace(output/"maintain.ps1", str(TEMPLATE_ROOT), str(target))
    files=inventory(output)
    save(output/"manifest.json",files)
    return verify(output,digest(output/"manifest.json"))


def verify(root,pin):
    need(isinstance(pin,str) and re.fullmatch("[a-f0-9]{64}",pin))
    files=read(root/"manifest.json",pin)
    actual=inventory(root)
    actual.pop("manifest.json")
    need(actual==files)
    _,binding=assignment(read(root/"contract.json",files["contract.json"]))
    return dict(manifest=pin,skill=skill_pin(root/"skill"),files=files,enabled=False,assignment=binding)


if __name__=="__main__":
    if sys.argv[1:2]==["build-assignment"] and len(sys.argv)==8:
        _,_,profile,contract_pin,skill,site,out,pin=sys.argv
        result=build(Path(skill),Path(site),Path(out),pin,
                     profile_file=Path(profile),contract_pin=contract_pin)
    elif sys.argv[1:2]==["verify"] and len(sys.argv)==4:
        _,_,out,pin=sys.argv
        result=verify(Path(out),pin)
    else:
        raise SystemExit("build-assignment PROFILE PROFILE_SHA SKILL SITE OUT SITE_SHA | verify OUT MANIFEST_SHA")
    print(json.dumps(result,sort_keys=True))
