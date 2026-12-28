"""416 only. Reserve the selected take once. No synthesis, retry or credential transfer."""
from pathlib import Path
import sys
import time


def reserve(h, op, *, check_only=False):
    b, st, need = h.b, h.st, h.need
    cfg = h.installation("writer")
    need(b.SELECTION["operation"] == op and Path(sys.executable) == b.INT4)
    spec = h.load(op, cfg)
    need(spec.n == b.SELECTION["slot"])
    for i in range(spec.n):
        st.accepted(h.HOME, i)
    state = st.verify(h.HOME)
    need(not state["stopped"] and not state["unresolved"] and state["attempts"] == spec.n)
    claim = spec.claim
    slot = spec.unit["source_slot"]["id"]
    version = b.digest(dict(grant_id=claim["grant_id"], profile_sha256=b.qa.POLICY, unit=spec.unit))
    need(claim["version"] == version and claim["resource"] == slot and
         claim["operation_id"] == f'{h.S["purpose"]}/{slot}/{spec.unit["variant"]}/generate_custom_voice')
    mark = h.ROOT / f"{spec.n}.claim"
    action = "recording.claim"
    context = b.guard.resolve(action)
    actor, token, rules = context
    need(actor["task"] == spec.key["run"] and all(actor[k] == h.S[k] for k in ("workspace","project","issue","agent")))
    cid = b.guard.operation(action, claim, h.S["project"])
    rule, = [r for r in rules if r["executions"] == [cid]]
    need(rule["action"] == action and rule["purpose"] == h.S["purpose"] and rule["adapter"] == "external_effect")
    def check():
        b.qa.current()
        need(not mark.exists() and not spec.work.exists() and time.time() < spec.key["expires"])
        need(h.lookup(spec, evidence=True) == "eligible")
        h.veto(spec, token, actor, spec.origin, "eligible")
    check()
    need(h.route_for(actor, token, rule, cid) == "eligible")
    h.veto(spec, token, actor, rule, "eligible")
    if check_only:
        return spec
    item = dict(claim=cid, subject=claim, identity=spec.key)
    def save():
        b.qa.current()
        need(time.time() < spec.key["expires"])
        st.save(mark, item)
        need(st.read(mark) == item)
    b.guard._execute(action, claim, None, save, context=context, recheck=lambda *_: check())
    h.confirm_claim(spec)
    return cid
