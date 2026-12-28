"""Local token checks. No file writes, remote lookups, or token export."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import os

from state416 import need,plain,read


def writer_token(elevated,elevation_type,admin_attributes):
    need(elevated==0 and (admin_attributes is None or
         (elevation_type==3 and admin_attributes & 16 and not admin_attributes & 4)))
    # The direct Run is required: there is no approved shared task file here.
    need("MULTICA_TASK_ENV_FILE" not in os.environ and
         all(os.environ.get(k) for k in ("MULTICA_TASK_ID","MULTICA_AGENT_ID","MULTICA_TOKEN")))


def protected_mask(mask):
    # Includes delete-child, delete, owner, DACL, attributes, append and write.
    need(type(mask) is int and mask>0 and not mask & 0x500d0156)


def check_workspace(home, cwd, restricted, allowed, entries):
    work = home/"work"
    gate = work/"gate.sqlite3"
    need(cwd == work)
    need(allowed(work,6))
    need(allowed(gate,2))
    def match(path, inherited, flags):
        # Count DSH capability ACEs only. Everyone DENY DELETE_CHILD is not a grant.
        rows = [r for r in entries(path) if r["sid"].startswith("S-1-4-")
                or (r["sid"] in restricted and r["allow"])]
        need(len(rows) == 1)
        r = rows[0]
        need(r["sid"].startswith("S-1-4-") and r["sid"] in restricted and r["allow"] is True and r["inherited"] is inherited
             and r["mask"] == 0x110156 and r["flags"] == flags and r["propagation"] == 0)
        return r["sid"]
    need(match(work, False, 3) == match(gate, True, 0))


def check_protected(paths,allowed):
    for path in paths:
        for bit in (2,4):
            need(not allowed(path,bit))


def permitted(path,mask):
    """Ask the kernel for exactly the required access, without changing the object."""
    import trusted_take as win
    handle=win.kernel("CreateFileW",win.H,w.LPCWSTR,win.D,win.D,win.P,win.D,win.D,win.H)(
        str(plain(path)),mask,7,None,3,0x02200000,None)  # OPEN_EXISTING, directory/reparse aware
    if handle==win.H(-1).value:
        code=c.get_last_error()
        if code==5:
            return False
        raise c.WinError(code)
    need(win.kernel("CloseHandle",win.B,win.H)(handle))
    return True


def access_entries(path):
    """Read ordinary file DACLs directly. Reject unsupported ACE types."""
    import trusted_take as win
    P,D,B,R=win.P,win.D,win.B,win.R
    def adv(name,*args):
        return win.api("advapi32",name,B,*args)
    desc=c.create_string_buffer(131072)
    length=D()
    need(adv("GetFileSecurityW",w.LPCWSTR,D,P,D,P)(str(plain(path)),5,desc,len(desc),R(length)))
    acl=P()
    present,default=B(),B()
    need(adv("GetSecurityDescriptorDacl",P,P,P,P)(desc,R(present),R(acl),R(default)) and present.value and acl.value)
    need(adv("IsValidAcl",P)(acl))
    for n in range(w.WORD.from_address(acl.value+4).value):
        ace=P()
        need(adv("GetAce",P,D,P)(acl,n,R(ace)))
        kind,flags=c.string_at(ace.value,2)
        need(kind in (0,1) and not flags & ~31)
        yield dict(sid=sid_text(ace.value+8),allow=kind==0,inherited=bool(flags&16),
                   mask=D.from_address(ace.value+4).value,flags=((flags&1)<<1)|((flags&2)>>1),propagation=(flags&12)>>2)


def sid_text(ptr):
    import trusted_take as win
    text=w.LPWSTR()
    need(win.api("advapi32","ConvertSidToStringSidW",win.B,win.P,win.P)(ptr,win.R(text)))
    try:
        return text.value
    finally:
        win.kernel("LocalFree",win.P,win.P)(text)


def writer(base,home, *, preflight=False):
    need(os.name=="nt")
    import trusted_take as win
    H,P,D,B,R=win.H,win.P,win.D,win.B,win.R
    def adv(name,*args):
        return win.api("advapi32",name,B,*args)
    token,dup=H(),H()
    close=win.kernel("CloseHandle",B,H)
    process=win.kernel("GetCurrentProcess",H)()
    need(adv("OpenProcessToken",H,D,P)(process,10,R(token)))
    try:
        info=adv("GetTokenInformation",H,D,P,D,P)
        length=D()
        def integer(kind):
            value=D()
            need(info(token,kind,R(value),4,R(length)) and length.value==4)
            return value.value
        class Group(c.Structure):
            _fields_=[("sid",P),("flags",D)]
        class Groups(c.Structure):
            _fields_=[("count",D),("entries",Group*1)]
        raw=c.create_string_buffer(65536)
        need(info(token,2,raw,len(raw),R(length)))
        count=Groups.from_buffer(raw).count
        need(Groups.entries.offset+count*c.sizeof(Group)<=length.value)
        is_admin=adv("IsWellKnownSid",P,D)
        groups=(Group*count).from_buffer(raw,Groups.entries.offset)
        matches=[g.flags for g in groups if is_admin(g.sid,26)]
        need(len(matches)<=1)
        writer_token(integer(20),integer(18),matches[0] if matches else None)
        need(adv("DuplicateToken",H,D,P)(token,2,R(dup)))
        security=adv("GetFileSecurityW",w.LPCWSTR,D,P,D,P)
        check=adv("AccessCheck",P,H,D,P,P,P,P,P)
        mapping=(D*4)(0x120089,0x120116,0x1200a0,0x1f01ff)
        def rights(path):
            desc=c.create_string_buffer(131072)
            need(security(str(plain(path)),7,desc,len(desc),R(length)))
            privileges=c.create_string_buffer(4096)
            size=D(len(privileges))
            mask,ok=D(),B()
            need(check(desc,dup,0x02000000,mapping,privileges,R(size),R(mask),R(ok)) and ok.value)
            return mask.value
        need(not rights(base.parent)&0xd0040)
        # The DSH caller runs in work. The spawned model process runs in program.
        if preflight:
            need(info(token,11,raw,len(raw),R(length)))  # TokenRestrictedSids
            count=Groups.from_buffer(raw).count
            need(0<count and Groups.entries.offset+count*c.sizeof(Group)<=length.value<=len(raw))
            restricted={sid_text(group.sid) for group in (Group*count).from_buffer(raw,Groups.entries.offset)}
            check_workspace(home, Path.cwd(), restricted, permitted, access_entries)
            check_protected((base/"program",home/"inputs",home/"owner"),permitted)
        for path in [base,base/"tasks",home,*base.iterdir(),*home.iterdir()]:
            if path!=home/"work":
                protected_mask(rights(path))
        for root in (base/"program",base/"skill",home/"owner",home/"inputs"):
            for path in root.rglob("*"):
                protected_mask(rights(path))
        cfg=read(base/"release.json")
        for key in ("launcher","interpreter"):
            path=Path(cfg[key])
            protected_mask(rights(path))
            protected_mask(rights(path.parent))
    finally:
        if dup.value:
            close(dup)
        close(token)
