import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from uuid import UUID
from unittest.mock import patch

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


def whole_retake():
    source = f'multica:test:{ISSUE}:comment:{uid(15)}'
    ticket = speed_ticket()
    ticket.update(ticket_kind='native_whole_retake', approval_ref=source, prior_registration_id=uid(16),
                  adjustments={'0': None})
    ticket['scope'].update(action_authorization_ref=source, line_text='接着说。', episode_id='12-02', segment_id='P014',
                           transcript_revision='frozen', transcript_sha256='a' * 64)
    allowance = {key: ticket[key] for key in ('workspace_id', 'project_id', 'issue_id', 'prior_registration_id',
                                            'approval_ref', 'artifact_version')}
    allowance.update(slot_id=SLOT, limit=1)
    return {'audio_native_whole_retake': allowance}, ticket


class BridgeTest(unittest.TestCase):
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

    def test_whole_retake_accepts_only_pinned_source_slot_and_unmodified_turn(self):
        from audio_speed_bridge import allow_execution
        policy, ticket = whole_retake()
        allow_execution(policy, ISSUE, ticket)
        scope = ticket['scope']
        for changed in (dict(approval_ref=f'multica:test:{ISSUE}:comment:{uid(17)}'),
                        dict(scope=dict(scope, action_authorization_ref=ROOT)),
                        dict(slot_ids=['T014_000_003']), dict(issue_id=SCHEDULE),
                        dict(prior_registration_id=uid(17)), dict(indexes=[False]), dict(indexes=[0, 0]),
                        dict(scope=dict(scope, segments=['接着', '说。'])),
                        dict(scope=dict(scope, retake_instruction='新指令')),
                        dict(adjustments={'0': '新指令'})):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                allow_execution(policy, ISSUE, dict(ticket, **changed))
        for other_policy, issue, product in ((dict(enable_execution=True), ISSUE, ticket),
                                             (policy, SCHEDULE, ticket), (policy, ISSUE, speed_ticket())):
            with self.assertRaises(ValueError):
                allow_execution(other_policy, issue, product)

    def test_whole_retake_reaches_supervisor_gate_without_enabling_other_issues(self):
        from audio_speed_supervisor import Supervisor
        policy, ticket = whole_retake()
        with TemporaryDirectory() as d:
            policy['workspace_root'] = d
            original = Supervisor(policy, SITE)
            other = Supervisor(policy, dict(SITE, issue_id=SCHEDULE))
            with patch.object(original, 'profile', side_effect=ValueError('pinned profile required')):
                with self.assertRaisesRegex(ValueError, 'pinned profile required'):
                    original.submit(DISPATCH, lambda: ticket)
            with self.assertRaisesRegex(ValueError, 'closed'):
                other.submit(dict(DISPATCH, issue_id=SCHEDULE), lambda: ticket)

    def test_supervisor_denies_wrong_native_source_before_reserving_slot(self):
        from audio_speed_supervisor import Supervisor
        policy, ticket = whole_retake()
        ticket['scope']['action_authorization_ref'] = f'multica:test:{ISSUE}:comment:{uid(17)}'
        controls = SimpleNamespace(token_session=lambda: {}, Mutex=lambda _: SimpleNamespace(close=lambda: None))
        with TemporaryDirectory() as d:
            supervisor = Supervisor(dict(policy, workspace_root=d), SITE)
            with patch.object(supervisor, 'profile', return_value=(None, SimpleNamespace(controls=controls, core=None))):
                with self.assertRaisesRegex(ValueError, 'protected source and slot'):
                    supervisor.submit(DISPATCH, lambda: ticket)
            self.assertEqual(supervisor.check()['status'], 'unclaimed')
            self.assertFalse(supervisor.slots.checkpoint.exists())

    def test_whole_retake_supervises_original_local_instruction_and_slot(self):
        from audio_speed_slots import action_key, slot_request
        from audio_speed_supervisor import Supervisor
        policy, whole = whole_retake()
        speed = dict(whole, ticket_kind='speed_renewal', adjustments={'0': '速度调整'})
        original = dict(identity_note='C012', preset='Ryan', seed=42, spoken_text='接着说。', instruct='原冻结指令')
        source = {'id': SLOT}
        engine = SimpleNamespace(selection=lambda ctx, turn: {'character_id': 'C012'},
                                 source_slot=lambda turn, row, start, end: row[(turn, start, end)])
        episode = SimpleNamespace(engine=engine, EPISODE='12-02', FIRST_SHA='first', SCOPE=dict(
            episode='12-02', text_version='frozen', source_sha256='a' * 64))
        cast = SimpleNamespace(units={'014': original}, rows={'014': {('014', 0, 4): source}}, versions={})
        with TemporaryDirectory() as d:
            supervisor = Supervisor(dict(policy, workspace_root=d), SITE)
            for ticket, expected in [(whole, '原冻结指令'), (speed, '速度调整')]:
                with self.subTest(kind=ticket['ticket_kind']):
                    record = dict(slot_request(ticket, REGISTRATION, SLOT), execution=DISPATCH, ticket=ticket,
                                  action_key=action_key(SITE))
                    base = SimpleNamespace(provenance=lambda _: {})
                    with patch('audio_speed_supervisor.pinned', return_value=SimpleNamespace(base=base)):
                        ctx, _ = supervisor.job_context((episode, cast), record)
                    request = base.request_binding(ctx, SLOT, supervisor.directory)
                    self.assertEqual((request['instruct'], request['spoken_text'], request['source_slot']),
                                     (expected, original['spoken_text'], source))
                    self.assertEqual(request['dispatch']['action_key'], action_key(SITE))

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
