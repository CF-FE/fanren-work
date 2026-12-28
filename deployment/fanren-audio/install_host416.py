"""Build an immutable disabled package. Initialization is separate and one-shot."""
from hashlib import sha256
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
import install416
import state416 as state

EXTRA = ("effective416.py","host416.py","state416.py","acl416.ps1",
         "trusted_take.py","monitor.py","first_episode.py","role_source.py")
BRIDGE = "14bcbf0d5f586c60eb46352dd1db8c557487e8d8ebe60e376b4bf1aca47d0c8a"


def inventory(path):
    return {p.name:sha256(state.plain(p).read_bytes()).hexdigest() for p in path.iterdir()}


def pins():
    return {name:sha256(state.plain(BASE/name).read_bytes()).hexdigest() for name in EXTRA}


def package():
    return dict(install416.PINS, **{"qa416.py":BRIDGE}, **pins())


def aggregate(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def verify(path,pin):
    actual = inventory(state.plain(path))
    state.need(actual==package() and aggregate(actual)==pin)
    state.need(b"\nDEPLOYMENT = None " in (path/"host416.py").read_bytes())
    return actual


def stage(path,client,pin):
    state.need(aggregate(package())==pin)
    install416.stage(path,client,BRIDGE)
    for name in EXTRA:
        with (path/name).open("xb") as f:
            f.write((BASE/name).read_bytes())
    return verify(path,pin)


def rollback(home):
    state.location(home)
    if sys.platform=="win32":
        state.acl("owner")
    state.once(home/"owner"/"STOP",dict(issue=state.ISSUE))
    with state.closing(state.database(home,True)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        if not (home/"work"/"STOP").exists():
            state.save(home/"work"/"STOP",dict(status="disabled"))
    return state.verify(home)


def main(args):
    if args==["list"]:
        return dict(files=package(),sha256=aggregate(package()))
    if args[0]=="stage":
        _,target,client,pin = args
        return stage(Path(target),Path(client),pin)
    if args[0]=="verify":
        _,target,pin = args
        return verify(Path(target),pin)
    state.need(sys.platform=="win32")
    state.bind(state.BASE)
    if args==["sync"]:
        # Invoked by the existing protected handoff, never by an audio request.
        state.acl("init")
        if not (state.HOME/"once").exists():
            return state.initialize(state.HOME)
        return state.verify(state.HOME)
    if args==["init"]:
        return state.initialize(state.HOME)
    if args==["status"]:
        state.acl("verify")
        return state.verify(state.HOME)
    if args==["rollback"]:
        return rollback(state.HOME)
    raise ValueError("unknown operation")


if __name__=="__main__":
    print(json.dumps(main(sys.argv[1:]),sort_keys=True))
