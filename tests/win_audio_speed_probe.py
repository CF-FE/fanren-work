"""Manual Win host probe; no SSH login, ticket reads, supervisor, mutex or GPU."""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory


REPO = Path(__file__).resolve().parents[1]
WORK = REPO.parent
sys.path.insert(0, str(REPO / 'scripts'))
from audio_speed_bridge import relay, transport, windows_command


def main():
    prior = WORK / 'clou121-1106' / 'tools'
    old = {p: sha256(p.read_bytes()).hexdigest() for p in (
        prior / 'retake_p023_round2.py', prior / 'retake_p023_round2_authority.py')}
    original = runpy.run_path(str(prior / 'retake_p023_round2_authority.py'))
    read = subprocess.run(original['windows_command'](['check']), capture_output=True,
                          encoding='utf-8', timeout=35)
    assert read.returncode == 0, (read.returncode, read.stdout, read.stderr)
    data = json.loads(read.stdout)
    site = [data['issue_id'], data['registration_id'], str(data['registration_revision']), data['phrases'][0]['source_slot']['id']]
    assert data['model_loaded'] is False and data['wav_written'] is False

    authority = WORK / 'clou104-1002/tools/rerecord_authority.py'
    with TemporaryDirectory(prefix='.speed-host-probe-', dir=REPO) as scratch:
        root = Path(scratch)
        for name in ('audio_speed_bridge.py', 'audio_speed_slots.py', 'audio_speed_supervisor.py'):
            (root / name).write_bytes((REPO / 'scripts' / name).read_bytes())
        policy = dict(authority_bridge=str(authority), win_entry=str(root/'audio_speed_bridge.py'),
                      win_python=sys.executable, enable_execution=False, workspace_root=str(root),
                      workspace_id='e25be43b-82b6-419d-9085-bb5c5700b1af', project_id='be3d81b3-9bbd-4b58-98f6-6180911cea96')
        (root/'audio-speed-bridge.json').write_text(json.dumps(policy), encoding='utf-8')
        snapshot = {p.name: p.read_bytes() for p in root.iterdir()}
        bridge = transport(authority)
        captured = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
        with redirect_stdout(captured):
            rc = relay(bridge, windows_command(policy, ['win', 'probe']), {'mode': 'probe'},
                       lambda query: dict(request=query, probe=True))
        probe = json.loads(captured.buffer.getvalue())
        assert rc == 0 and probe['probe'] == 'ok' and probe['ticket_read'] is probe['gpu'] is False
        checked = subprocess.run(windows_command(policy, ['win', 'check', *site]), capture_output=True,
                                 encoding='utf-8', timeout=35, check=True)
        lookup = json.loads(checked.stdout)
        assert lookup['status'] == 'unclaimed' and lookup['registration_id'] == site[1] and lookup['target_revision'] == int(site[2])
        assert snapshot == {p.name: p.read_bytes() for p in root.iterdir()}
    assert all(sha256(p.read_bytes()).hexdigest() == digest for p, digest in old.items())
    print(json.dumps(dict(transport=probe, probe_exit=rc, generic_lookup=lookup,
                          original_read=dict(registration_id=data['registration_id'], revision=data['registration_revision'],
                                             state=data['state'], claimed=data['claimed_count'], exit=read.returncode),
                          no_probe_writes=True, no_legacy_entry_drift=True), ensure_ascii=False))


def isolated_native_authority():
    from audio_speed_bridge import answer_live, marker
    from audio_speed_slots import request_ticket, verify_ticket_reply
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_audio_speed_bridge import DISPATCH, OPEN, OWNER, POLICY, ROOT, gpu_rows, native_row, speed_ticket

    bridge = transport(WORK / 'clou104-1002/tools/rerecord_authority.py')
    site = DISPATCH
    bridge.task_identity = lambda: ('fixture-cli', site['run_id'], OWNER)
    policy = dict(owner_id=OWNER, schedule=POLICY, launcher='fixture-launcher', enable_execution=True)
    run = dict(id=site['run_id'], issue_id=site['issue_id'], agent_id=OWNER, status='running')
    note = native_row(site['comment_id'], marker(site, OPEN), parent=ROOT, issue_id=site['issue_id'], source_task_id=site['run_id'])
    root = native_row(ROOT, 'frozen thread', parent=None, issue_id=site['issue_id'])

    def native(_cli, workspace, *argv):
        assert workspace == site['workspace_id']
        if argv[:2] == ('project', 'get'):
            return dict(id=site['project_id'], workspace_id=workspace, lead_type='agent', lead_id=OWNER)
        if argv[:2] == ('issue', 'get'):
            return dict(id=argv[2], workspace_id=workspace, project_id=site['project_id'])
        if argv[:2] == ('issue', 'runs'):
            return [run]
        assert argv[:3] == ('issue', 'comment', 'list')
        return [root, note] if argv[3] == site['issue_id'] else gpu_rows()

    with patch('audio_speed_bridge.native', side_effect=native), patch('audio_speed_slots.read_ticket', return_value=speed_ticket()):
        query = request_ticket(site)
        reply = answer_live(bridge, policy, site, query)
        assert verify_ticket_reply(query, reply)['window']['window_id'] == OPEN
        for key, replacement in [('source_task_id', str(uuid4())), ('author_id', str(uuid4())), ('revision', 2)]:
            with patch.dict(note, {key: replacement}):
                try:
                    answer_live(bridge, policy, site, query)
                except (RuntimeError, ValueError):
                    pass
                else:
                    raise AssertionError(f'mismatched native {key} admitted')
    print(json.dumps(dict(isolated_authority='ok', pinned_original_authorizer=True, rejected=['old run','wrong author','edited receipt'])))


def isolated_supervision(private=False):
    from audio_speed_supervisor import Supervisor, private_voice_reference
    from audio_speed_slots import action_key
    original_entry = WORK / 'clou121-1106/tools/continue_episode.py'
    issue = '01a22d2f-8464-7f12-a083-6c92e2bb12c9'
    with TemporaryDirectory(prefix='.speed-supervision-fixture-', dir=REPO) as scratch:
        policy = dict(workspace_root=scratch, enable_execution=not private,
                      episodes={issue: {'continuation': str(original_entry.relative_to(WORK)),
                                        'sha256': sha256(original_entry.read_bytes()).hexdigest()}})
        site = dict(workspace_id=str(uuid4()), project_id=str(uuid4()), issue_id=issue,
                    registration_id=str(uuid4()), target_revision=7, slot_id='T025_000_013')
        # Read the actual installed topic/cast adapter, but write only inside the temporary workspace.
        sup = Supervisor(policy, site)
        sup.workspace = WORK
        episode, ctx = profile = sup.profile()
        unit = ctx.units['025']
        text = unit['spoken_text']
        site['slot_id'] = unit['source_slot']['id']
        sup = Supervisor(policy, site)
        sup.workspace = WORK
        sup.profile = lambda held=None: profile
        controls, core = ctx.controls, ctx.core
        ctx.customvoice_files_verified = 13
        controls.token_session = lambda: {'Windows_session_id': 0}
        controls.Mutex = lambda _: SimpleNamespace(close=lambda: dict(name=core.MUTEX, released=True, closed=True, session_id=0))
        controls.NVML = lambda _: SimpleNamespace(close=lambda: None)
        core.resources = lambda *_: {'budget_bytes': 1, 'gpu': {'used': 0}}
        execution = dict(site, run_id=str(uuid4()), comment_id=str(uuid4()))
        now = datetime.now(timezone.utc)
        ticket = dict({k: v for k, v in site.items() if k != 'slot_id'}, registration_revision=9, grant_id=str(uuid4()),
                      slot_ids=[site['slot_id']], indexes=[0], adjustments={'0': '停连自然而短。'}, unit_id='11-06:P025',
                      artifact_version='isolated-test-only', window=dict(run_id=execution['run_id'], status='open',
                      window_id=str(uuid4()), not_before=(now-timedelta(seconds=10)).isoformat(),
                      expires_at=(now+timedelta(minutes=2)).isoformat()), scope=dict(
                      episode_id='11-06', segment_id='P025', transcript_revision=episode.SCOPE['text_version'],
                      transcript_sha256=episode.SCOPE['source_sha256'], line_text=text, segments=[text],
                      max_generation_per_segment=1,
                      voice_reference=f'{unit["identity_note"]}/{unit["preset"]}/{unit["seed"]}'))
        if private:
            ticket["ticket_kind"] = "private_retake"
            ticket["scope"]["retake_instruction"] = ticket["adjustments"]["0"]
            ticket["scope"]["voice_reference"] = private_voice_reference(unit)
        original_key = action_key(site)
        seen = []

        def fake_job(command, env, _cwd, directory, *_):
            expect = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
            assert expect['api_action'] == original_key and expect['spoken_text'] == text and expect['max_generation_calls'] == 1
            assert command[-6:] == ['win', '_worker', issue, site['registration_id'], '7', site['slot_id']]
            assert env.get('FANREN_AUDIO_SPEED_NONCE') and env.get('FANREN_AUDIO_SPEED_BUDGET')
            claim = sup.slots.lookup_execution(site)
            assert expect["instruct"] == claim["adjustment"] == "停连自然而短。"
            assert expect["generation"] == unit["generation"] and expect["seed"] == unit["seed"]
            assert claim['action_key'] == original_key and claim['job_id'] is None
            seen.append(original_key)
            out = Path(expect['output'])
            import wave
            with wave.open(str(out), 'wb') as writer:
                writer.setparams((1, 2, 24000, 0, 'NONE', ''))
                writer.writeframes(b'\x00\x04' * 4800)
            info = core.wav_info(controls, out)
            core.write_new(directory / 'generate-begin.json', dict(api_action=original_key, count=1,
                           phrase_slots=[p['source_slot'] for p in expect['phrases']]))
            core.write_new(directory / 'generate-return.json', dict(api_action=original_key, count=1,
                           waveform_count=1, sample_rate=24000))
            core.write_new(directory / 'wave.json', dict(**info, api_action=original_key, readback='exact_pcm',
                           purpose=expect['purpose'], phrases=[dict(**info, source_slot=expect['source_slot'])]))
            return dict(command=command, label='qwen', finished_utc='fixture', pid=73, suspended_before_job_assignment=True,
                        requested_private_limit=core.PRIVATE_LIMIT, time_limit_seconds=core.WALL_SECONDS,
                        limit_readback=dict(process_private=core.PRIVATE_LIMIT, total_private=core.PRIVATE_LIMIT),
                        actual_exit_code=0, own_job_active_processes_after=0, samples=1, stop_reason=None,
                        observation_failures=[])

        controls.supervise = fake_job
        if private:
            try:
                sup.submit(execution, lambda: ticket)
            except ValueError as error:
                assert "closed" in str(error)
            else:
                raise AssertionError("missing native issue permission did not close the private scope")
            assert not sup.root.exists()
            policy["private_approval"] = {"execution_issues": [issue]}
            bad = dict(ticket, adjustments={"0": "Scope drift"})
            try:
                sup.submit(execution, lambda: bad)
            except ValueError as error:
                assert "fixed instruction" in str(error)
            else:
                raise AssertionError("changed instruction was accepted")
            assert not sup.root.exists()
        first = sup.submit(execution, lambda: ticket)
        assert first['status'] == 'complete', first
        assert first['job_id'] == original_key and first['pid'] == 73 and first['wav_sha256'] and seen == [original_key]
        reopened = Supervisor(dict(policy, enable_execution=False, private_approval={}), site)
        reopened.workspace = WORK
        reopened.profile = sup.profile
        assert reopened.submit(dict(execution, run_id=str(uuid4())), lambda: None) == first
        print(json.dumps(dict(isolated_supervision='ok', dynamic_turn='P025', target_revision=7,
                              requests=1, repeat='readback only', supervisor='original launch/readback, fake Job and PCM',
                              gpu=False, production=False, private=private)))


if __name__ == '__main__':
    if sys.argv[1:] == ['--isolated-supervision']:
        isolated_native_authority()
        isolated_supervision()
        isolated_supervision(private=True)
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit('win_audio_speed_probe.py [--isolated-supervision]')
