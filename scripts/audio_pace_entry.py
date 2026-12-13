"""Apply an audio pace plan at readback and inside an existing native claim lock."""

from audio_pace import eligible_slots


def narrow(native_receipts, snapshot):
    """Intersect an adapter's frozen plan with the native ledger and pace evidence.

    The native adapter supplies the full frozen plan, including completed slots.
    This function never promotes a slot absent from native readiness.
    """
    plan = snapshot["plan"]
    native_ready_ids = tuple(snapshot["ready_ids"])
    result = eligible_slots(plan, native_ready_ids, snapshot["first_by_group"],
                            snapshot["receipts"], representatives=snapshot.get("representatives"),
                            standard=snapshot.get("standard"),
                            representative_releases=snapshot.get("representative_releases"))
    allowed = set(result["eligible_slot_ids"])
    if not allowed <= set(native_ready_ids):
        raise ValueError("pace eligibility must not expand native authorization")
    return {**result, "native_ready_ids": list(native_ready_ids),
            "native_complete_ids": sorted(native_receipts)}


def guarded_dispatch(native, snapshot, slot_key):
    """Install a dispatch-local review inside the original supervisor mutex.

    The native dispatcher re-runs its reconciliation under its mutex before any
    CUDA work or claim. Preserve its original worker and hash-bound receipt.
    """
    dispatch = native.dispatch

    def run(ctx, turn, run_id):
        reconcile = native.reconcile
        view = None

        def under_lock(locked_ctx):
            nonlocal view
            complete, holds = reconcile(locked_ctx)
            view = narrow(complete, snapshot(locked_ctx, complete, holds))
            selected = native.slot_id(locked_ctx, turn)
            if selected in view["native_ready_ids"] and selected not in view["eligible_slot_ids"]:
                holds = [*holds, {"source_slot": selected, "reason": "awaiting audio pace release",
                                 "pace_gate": True}]
            return complete, holds

        native.reconcile = under_lock
        try:
            code, report = dispatch(ctx, turn, run_id)
        finally:
            native.reconcile = reconcile
        if view is not None:
            allowed = set(view["eligible_slot_ids"])
            if "plan" in report:
                report["plan"] = [row for row in report["plan"] if slot_key(row) in allowed]
            report["pace_gate"] = view
        return code, report

    return run
