import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from audio_speed_slots import SpeedSlots, request_ticket, verify_ticket_reply


def uid(n):
    return str(UUID(int=n))


ISSUE, REGISTRATION, RUN, ROOT, OWNER, SCHEDULE, SCHEDULE_ROOT, OPEN, STOP = map(uid, range(1, 10))
SLOT = 'T014_000_004'
SITE = dict(workspace_id=uid(10), project_id=uid(11), issue_id=ISSUE, registration_id=REGISTRATION,
            target_revision=2, slot_id=SLOT)
DISPATCH = dict(SITE, run_id=RUN, comment_id=uid(12))
NOW = datetime.now(timezone.utc).replace(microsecond=0)
POLICY = dict(issue_id=SCHEDULE, thread_id=SCHEDULE_ROOT, actor_id=OWNER)


def iso(delta):
    return (NOW + timedelta(seconds=delta)).isoformat()


def native_row(identifier, content, *, parent=SCHEDULE_ROOT, at=-5, **fields):
    return dict(dict(id=identifier, issue_id=SCHEDULE, parent_id=parent, author_type='agent', author_id=OWNER,
                     revision=1, created_at=iso(at), content=content), **fields)


def gpu_rows(**override):
    opened = dict(dict(resource='win-work/GPU0', status='open', issue_id=ISSUE, registration_id=REGISTRATION,
                       target_revision=2, run_id=RUN, slot_ids=[SLOT], not_before=iso(-30), expires_at=iso(120)),
                  **override)
    return [native_row(SCHEDULE_ROOT, '原调度线程', parent=None, at=-200),
            native_row(OPEN, '原交窗\nFANREN-GPU-WINDOW-V1\n' + json.dumps(opened))]


def speed_ticket():
    return dict({k: v for k, v in SITE.items() if k != 'slot_id'}, unit_id='12-02:P014', artifact_version='v-next',
                producer_id=OWNER, thread_id=ROOT, grant_id=uid(13), registration_revision=4, indexes=[0],
                slot_ids=[SLOT], scope=dict(max_generation_per_segment=1, segments=['接着说。'], voice_reference='C012/Ryan/42'),
                adjustments={'0': '逗号轻顿'}, window=dict(run_id=RUN, status='open', window_id=OPEN,
                not_before=iso(-30), expires_at=iso(120)))


class BridgeTest(unittest.TestCase):
    def test_mac_relay_cannot_run_windows_worker(self):
        import base64
        import subprocess
        from audio_speed_bridge import windows_command
        for flags in (["win", "check"], ["mac", "_worker"], ["mac", "run", "--run", RUN]):
            result = subprocess.run([sys.executable, "-IB", str(SCRIPTS/"audio_speed_bridge.py"), *flags],
                                    capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"usage:", result.stderr)
        argv = windows_command({"win_python":"D:/py/python.exe", "win_entry":"D:/bridge/audio_speed_bridge.py"},
                               ["win", "check", ISSUE, REGISTRATION, "2", SLOT])
        command = base64.b64decode(argv[-1]).decode("utf-16le")
        self.assertIn("'win' 'check'", command)
        self.assertIn(SLOT, command)
        self.assertNotIn("MULTICA_TOKEN", command)

    def test_slot_and_generation_require_independent_live_guards(self):
        from unittest.mock import Mock, patch
        from audio_speed_slots import guarded_generation
        gate = Mock(side_effect=PermissionError("denied"))
        with TemporaryDirectory() as d, patch("audio_speed_slots.runpy.run_path", return_value={"run_protected":gate}) as loader:
            fake_script = Path(d).resolve()/"audio_speed_slots.py"
            self.enterContext(patch("audio_speed_slots.__file__", str(fake_script)))
            with self.assertRaises(PermissionError):
                SpeedSlots(Path(d)/"missing.sqlite", lambda _:speed_ticket()).claim(REGISTRATION, SLOT, execution=DISPATCH)
            loader.assert_not_called()
            fake_script.with_name("guard_writer.py").touch()
            ledger = SpeedSlots(Path(d)/"test.sqlite", lambda _: speed_ticket())
            with self.assertRaises(PermissionError):
                ledger.claim(REGISTRATION, SLOT, execution=DISPATCH)
            self.assertIsNone(ledger.lookup_execution(SITE))
            def lose_reply(action, subject, effect):
                self.assertEqual(action, "recording.claim")
                self.assertEqual(subject["resource"], SLOT)
                self.assertNotIn("text", subject)
                effect()
                raise TimeoutError()
            gate.side_effect = lose_reply
            with self.assertRaises(TimeoutError):
                ledger.claim(REGISTRATION, SLOT, execution=DISPATCH)
            record = ledger.claim(REGISTRATION, SLOT, execution=DISPATCH)
            self.assertEqual(record["status"], "existing")
            self.assertEqual(gate.call_count, 2)
            generate = Mock(return_value="isolated")
            gate.side_effect = PermissionError("revoked")
            with self.assertRaises(PermissionError):
                guarded_generation(record, generate, ())
            generate.assert_not_called()
            self.assertEqual(gate.call_args.args[0], "recording.rework")
            gate.side_effect = lambda action, subject, effect: effect()
            self.assertEqual(guarded_generation(record, generate, ()), "isolated")
            generate.assert_called_once()

    def test_private_issue_gate_leaves_legacy_execution_closed_and_protects_old_slot(self):
        from audio_speed_bridge import allow_execution
        old_unit = '12-02:P023'
        policy = dict(enable_execution=False, private_approval=dict(
            execution_issues=[ISSUE], protected_units={ISSUE: [old_unit]}))
        private = dict(speed_ticket(), ticket_kind='private_retake')
        allow_execution(policy, ISSUE, private)
        for target, ticket in [(ISSUE, speed_ticket()), (SCHEDULE, private),
                               (ISSUE, dict(private, unit_id=old_unit))]:
            with self.assertRaisesRegex(ValueError, 'closed'):
                allow_execution(policy, target, ticket)

    def test_native_window_requires_real_end_and_exact_current_scope(self):
        from audio_speed_bridge import current_window
        window = current_window(gpu_rows(), POLICY, DISPATCH, now=NOW)
        self.assertEqual(window['window_id'], OPEN)
        from audio_speed_bridge import marker
        self.assertTrue(marker(DISPATCH, window['window_id']).endswith(f'{RUN} {OPEN}'))
        for rows in (gpu_rows(expires_at=None), gpu_rows(expires_at=iso(-1)), gpu_rows(not_before=iso(60)),
                     gpu_rows(run_id=uid(66)), gpu_rows(target_revision=3), gpu_rows(slot_ids=['T014_004_006']),
                     gpu_rows()[:1] + [native_row(OPEN, '可从 19:00 起复核准入')]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                current_window(rows, POLICY, DISPATCH, now=NOW)

    def test_explicit_expiry_receipt_binds_original_handoff_and_cannot_extend_a_lifetime(self):
        from audio_speed_bridge import current_window
        expiry = native_row(STOP, 'FANREN-GPU-WINDOW-V1\n' + json.dumps(dict(
            resource='win-work/GPU0', status='expiry', window_id=OPEN, expires_at=iso(60))), at=-1)
        window = current_window([*gpu_rows(expires_at=None), expiry], POLICY, DISPATCH, now=NOW)
        self.assertEqual((window['window_id'], window['expiry_comment_id'], window['expires_at']), (OPEN, STOP, iso(60)))
        with self.assertRaisesRegex(ValueError, 'expired'):
            current_window([*gpu_rows(expires_at=iso(-2)), expiry], POLICY, DISPATCH, now=NOW)

    def test_returned_window_never_reopens_an_older_active_handoff(self):
        from audio_speed_bridge import current_window
        for status in ('returned', 'revoked'):
            stop = native_row(STOP, '已交回\nFANREN-GPU-WINDOW-V1\n' + json.dumps(
                dict(resource='win-work/GPU0', status=status, window_id=OPEN)), at=-1)
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, 'closed'):
                current_window([*gpu_rows(), stop], POLICY, DISPATCH, now=NOW)

    def test_ticket_is_bound_to_exact_target_and_slot_on_nonce_exchange(self):
        query = request_ticket(DISPATCH)
        for ticket in (dict(speed_ticket(), target_revision=3), dict(speed_ticket(), slot_ids=['different'])):
            with self.assertRaises(ValueError):
                verify_ticket_reply(query, dict(request=query, ticket=ticket, window=ticket['window']))

    def test_exact_check_is_read_only_and_keeps_action_after_response_loss(self):
        from audio_speed_slots import action_key
        with TemporaryDirectory() as d:
            db = Path(d) / 'slots.sqlite'
            slots = SpeedSlots(db, lambda _: speed_ticket())
            self.assertIsNone(slots.lookup_execution(SITE))
            self.assertFalse(db.exists())
            from unittest.mock import patch
            mock_guard = patch("audio_speed_slots.protected", side_effect=lambda a, t, r, effect: effect())
            self.addCleanup(mock_guard.stop)
            mock_guard.start()
            claim = slots.claim(REGISTRATION, SLOT, execution=DISPATCH)
            key = action_key(SITE)
            self.assertEqual(claim['action_key'], key)
            before = db.read_bytes()
            # A later task may have no issued ticket (expired/revoked). Query only the original reservation.
            recovered = SpeedSlots(db, lambda _: None).lookup_execution(SITE)
            self.assertIsNone(recovered['job_id'])
            self.assertEqual(recovered['action_key'], key)
            self.assertEqual(recovered['execution']['run_id'], RUN)
            self.assertEqual(db.read_bytes(), before)
            with self.assertRaises(ValueError):
                slots.lookup_execution(dict(SITE, target_revision=3))
            self.assertEqual(slots.claim(REGISTRATION, SLOT, execution=dict(DISPATCH, run_id=uid(17)),)['action_key'], key)
            slots.record_job(claim, key)
            self.assertEqual(slots.lookup_execution(SITE)['job_id'], key)


if __name__ == '__main__':
    unittest.main()
