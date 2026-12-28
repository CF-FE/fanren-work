"""Local maintenance only. Immutable inputs and no native write or generation."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
import os
import sys
import time
from uuid import UUID, uuid4

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import state416 as st
from state416 import need, read, plain, save

PROFILE="3a3a7a3ad780328d95f37df08cee2d32cea154157deb634ec3871720b35c4242"


def select(base,source,pin,*,prepare=False):
    profile=read(base/"contract.json",PROFILE)
    issue=profile["scope"]["issue"]
    home=base/"tasks"/issue
    index=read(source/"index.json",pin)
    n=index["slot"]
    op=index["operation"]
    need(index["issue"]==issue and str(UUID(op))==op and type(n) is int and
         0<=n<len(profile["items"]) and time.time()<profile["deadline"])
    need(not st.stopped(home))
    common={"script.json":profile["script"],"plan.json":profile["plan"],"content.json":profile["inputs"]}
    names={"origin.json","claim.json","ticket.json","review.json","license.json","contract","manifest.json"}
    need(set(index["files"])==names)
    data={}
    for name,digest in {**common,**index["files"]}.items():
        raw=plain(source/name).read_bytes()
        need(sha256(raw).hexdigest()==digest)
        data[name]=raw
    ticket=json.loads(data["ticket.json"])
    origin=json.loads(data["origin.json"])
    need(ticket["slot"]==n and ticket["issue"]==issue and ticket["agent"]==profile["scope"]["agent"]
         and ticket["expires"]>time.time() and origin["executions"]==[op]
         and origin["action"]==profile["items"][n]["action"] and origin["issue"]==issue)
    if (home/"once").exists():
        st.bind(base)
        status=st.verify(home)
        need(not status["stopped"] and not status["unresolved"] and status["attempts"]==n)
        for i in range(n):
            st.accepted(home,i)
    else:
        need(n==0)
    if not (home/"contract.json").exists():
        (home/"contract.json").write_bytes((base/"contract.json").read_bytes())
    read(home/"contract.json",PROFILE)
    if prepare:
        # Parent freezes the business input only. No Run, writer ticket or prior claim is imported.
        need("run" not in ticket and ticket["job"]==str(UUID(ticket["job"]))
             and ticket["job"]!="41ac005d-1262-42b7-9876-720dc3e00c49"
             and ticket["expires"]<=profile["deadline"]
             and not (home/"work"/f"{n}.claim").exists()
             and not (home/"work/monitor"/f"{n}.intent").exists()
             and not (home/"work"/str(n)).exists())
    folder=home/"inputs"/(("ready-"+op) if prepare else op)
    folder.mkdir()
    for name,raw in data.items():
        path=(folder if name in names else home/"inputs")/name
        if path.exists():
            need(plain(path).read_bytes()==raw)
        else:
            with path.open("xb") as dst:
                dst.write(raw)
    temp=base/(op+".selection")
    save(temp,dict(issue=issue,contract=PROFILE,operation=op,slot=n))
    temp.replace(base/"active.json")
    st.bind(base)
    if not (home/"once").exists():
        st.initialize(home)
    return st.verify(home)


def rollback(base):
    st.bind(base)
    selection=read(base/"active.json")
    st.once(st.HOME/"inputs"/"REVOKED",dict(issue=st.ISSUE))
    op=selection["operation"]
    prior=st.HOME/"work/monitor"/(op+".unknown")
    intent=st.HOME/"work/monitor"/(str(selection["slot"])+".intent")
    key=read(prior)["identity"] if prior.exists() else (read(intent) if intent.exists() else dict(execution=op,issue=st.ISSUE))
    need(key["execution"]==op)
    st.seal(st.HOME,key)
    return st.verify(st.HOME)


def accept(base,source,pin):
    item=read(source,pin)
    st.bind(base)
    home=st.HOME
    with closing(st.database(home,True)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        status=st.verify(home)
        n=status["attempts"]-1
        need(n>=0 and not status["stopped"] and not status["unresolved"])
        selection=read(base/"active.json")
        need(selection==dict(issue=st.ISSUE,contract=PROFILE,slot=n,operation=item["execution"]))
        st.validate_acceptance(home,n,item)
        row=db.execute("SELECT operation,wav,receipt FROM attempts WHERE slot=?",(n,)).fetchone()
        need(row==(item["execution"],item["wav_sha256"],item["receipt_ref"]))
        dest=home/"inputs"/f"{n}.accepted.json"
        temp=dest.with_name(uuid4().hex+".pending")
        save(temp,item)
        try:
            need(not st.stopped(home))
            try:
                if os.name=="nt":
                    temp.rename(dest)  # Windows refuses an existing destination.
                else:
                    os.link(temp,dest)  # No replacing rename in the offline harness.
            except FileExistsError:
                need(read(dest)==item)
        finally:
            temp.unlink(missing_ok=True)
        st.accepted(home,n)
        return dict(accepted_slot=n,execution=item["execution"])


def main():
    need(os.name=="nt" and HERE==st.BASE/"program")
    import ctypes
    need(ctypes.windll.shell32.IsUserAnAdmin())
    cmd=sys.argv[1]
    if cmd=="prepare":
        return select(st.BASE,Path(sys.argv[2]),sys.argv[3],prepare=True)
    st.bind(st.BASE)
    if cmd=="rollback":
        return rollback(st.BASE)
    st.acl("verify")
    if cmd=="accept":
        return accept(st.BASE,Path(sys.argv[2]),sys.argv[3])
    need(cmd=="status")
    return st.verify(st.HOME)


if __name__=="__main__":
    print(json.dumps(main()))
