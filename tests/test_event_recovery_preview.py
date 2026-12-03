"""Read-only collector and immutable owner preview, all external effects replaced."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from database import db
from hosts.gamerhq import event_recovery
from tools import event_recovery_collect as collector
from tools import preview_staging_event_recovery as owner
from test_event_recovery import prepared, resources


def test_container_bootstraps_compile_and_have_no_gateway_start():
    compile(owner.CONTAINER, '<container-preview>', 'exec')
    compile(owner.WORKER, '<sandbox-preview>', 'exec')
    assert "'docker','exec'" in owner.WORKER
    assert '.health()' not in owner.WORKER
    assert 'tx.verify_checkpoint(record,recovery=True)' in owner.WORKER


@pytest.fixture
def installed_namespace_layout(tmp_path):
    """Match the enrolled overlay plus the copied tools namespace, without a tools/__init__.py."""
    revision = tmp_path / 'revision'
    bundle = revision / 'pilot-source'

    def write(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    write(bundle / 'tools/staging_dispatch.py', "def environment(): return {}\n")
    write(bundle / 'hosts/gamerhq/staging_rootless.py',
          "def verify_rootless(profile):\n assert profile == {'overlay': True}\n raise ValueError('synthetic rootless boundary')\n")
    modules = {
        'backend': 'class HostBackend: pass\n',
        'pilot_generation': "def effective_profile(profile, policy): return {'overlay': True}\n",
        'pilot_cutover': 'class PilotCutover: pass\n',
        'pilot_activation': 'def require_backup_capacity(*args): pass\n',
        'policy': 'class Denied(Exception): pass\n',
    }
    write(revision / 'staging_automation/__init__.py', '')
    write(bundle / 'tools/staging_automation/__init__.py', '')
    for name, body in modules.items():
        write(revision / 'staging_automation' / (name + '.py'), body)
        write(bundle / 'tools/staging_automation' / (name + '.py'),
              "raise AssertionError('bundled copy must not shadow the installed overlay')\n")
    assert not (bundle / 'tools/__init__.py').exists()
    return revision, write


def run_embedded_worker(revision):
    # Execute the real embedded worker in a new isolated Python interpreter.
    # Host modules are stand-ins; the import machinery and bootstrap are not mocked.
    run = subprocess.run([sys.executable, '-I', '-B', '-c', owner.WORKER, str(revision)],
                         input=json.dumps({'profile': {}, 'policy': {}}),
                         capture_output=True, text=True, timeout=15)
    assert run.returncode != 0
    return json.loads(run.stdout)['workerFailure'], run.stdout


def test_worker_bootstrap_handles_real_namespace_and_prefers_overlay(installed_namespace_layout):
    revision, _ = installed_namespace_layout
    failure, stdout = run_embedded_worker(revision)
    assert failure == {'stage': 'ROOTLESS_DAEMON', 'reason': 'SANDBOX_CHECK_FAILED',
                       'exceptionType': 'ValueError'}
    assert 'synthetic rootless boundary' not in stdout


def test_worker_reports_safe_import_step(installed_namespace_layout):
    revision, write = installed_namespace_layout
    write(revision / 'pilot-source/tools/staging_dispatch.py',
          "def environment(): raise PermissionError('synthetic-private-value')\n")
    failure, stdout = run_embedded_worker(revision)
    assert failure == {'stage': 'IMPORT_INSTALLED_SOURCE', 'reason': 'SANDBOX_CHECK_FAILED',
                       'exceptionType': 'PermissionError', 'importStep': 'ENVIRONMENT'}
    assert 'synthetic-private-value' not in stdout


def test_worker_rejects_non_overlay_controller_origin(installed_namespace_layout):
    revision, write = installed_namespace_layout
    # Deliberately redirect the package to the bundled copy. Import succeeds,
    # but the direct controller origin check must fail closed.
    write(revision / 'staging_automation/__init__.py',
          "from pathlib import Path\n__path__ = [str(Path(__file__).parents[1] / 'pilot-source/tools/staging_automation')]\n")
    write(revision / 'pilot-source/tools/staging_automation/backend.py', 'class HostBackend: pass\n')
    failure, _ = run_embedded_worker(revision)
    assert failure == {'stage': 'IMPORT_INSTALLED_SOURCE', 'reason': 'IMPORT_ORIGIN_REJECTED',
                       'exceptionType': 'ValueError', 'importStep': 'BACKEND'}


def test_main_preserves_allowlisted_worker_import_diagnostic(monkeypatch, capsys):
    monkeypatch.setattr(owner.sys, 'argv', ['preview', '--source', '1'*40])
    def fail(source):
        raise owner.SandboxFailure('SANDBOX_CHECK_FAILED', 'IMPORT_INSTALLED_SOURCE',
                                   exception_type='AttributeError', import_step='TOOLS_NAMESPACE')
    monkeypatch.setattr(owner, 'preview', fail)
    assert owner.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report['exceptionType'] == 'AttributeError'
    assert report['importStep'] == 'TOOLS_NAMESPACE'
    assert report['applyAuthorized'] is False and report['productionChanged'] is False


def test_collector_uses_get_only_rest_and_discloses_separate_source_predicates(prepared, monkeypatch):
    monkeypatch.setattr(collector, 'STAGING_GUILD', 1)
    monkeypatch.setattr(collector, 'STAGING_BOT', 999)
    monkeypatch.setattr(collector, 'DATABASE', db.DB_PATH)
    monkeypatch.setenv('DISCORD_TOKEN', 'synthetic-not-a-credential')
    calls = []
    class Rest:
        def __init__(self, *args):
            pass
        async def request(self, route, **kwargs):
            calls.append(route.method)
            assert route.method == 'GET'
            return {
                '/users/@me': {'id': '999', 'bot': True},
                '/guilds/{guild_id}': {'id': '1', 'owner_id': '50'},
                '/guilds/{guild_id}/roles': [],
                '/guilds/{guild_id}/channels': [{'id': '100', 'guild_id': '1'}],
                '/guilds/{guild_id}/members/{user_id}': {},
            }[route.path]
    monkeypatch.setattr(collector, 'ReadOnlyDiscord', Rest)
    monkeypatch.setattr(collector.discord, 'ClientUser', lambda **kwargs: SimpleNamespace(id=999))
    monkeypatch.setattr(collector.discord, 'Guild', lambda **kwargs: prepared.guild)
    # A second event proves that a public-policy denial and the interrupted
    # private event can coexist; neither is attributed to the other by inference.
    with db.connect() as conn:
        conn.execute('INSERT INTO skill_storage VALUES(?,?,?,?,?)', (1, 'event-manager', 'event.v2:public',
            json.dumps({'id': 'public', 'config': {'visibility': 'public'}, 'privateInvite': 'NEVER_OUTPUT'}), 1))
    before = event_recovery.contents(db.DB_PATH)
    receipt = asyncio.run(collector.collect())
    assert receipt['state'] == 'EVENT_RECOVERY_PREVIEW'
    assert receipt['pendingResources'] == receipt['effectClaims'] == 1
    assert len(receipt['sourceFindings']) == 2
    assert receipt['quiescenceVerified'] is False and receipt['applyAuthorized'] is False
    assert 'NEVER_OUTPUT' not in json.dumps(receipt)
    assert event_recovery.contents(db.DB_PATH) == before
    assert set(calls) == {'GET'}


@pytest.fixture
def owner_fixture(tmp_path, monkeypatch):
    if os.environ.get('GAMERHQ_EVENT_RECOVERY_E2E') != 'true':
        pytest.skip('Explicit disposable Linux root fixture only')
    assert os.name == 'posix' and os.geteuid() == 0
    import pwd
    root = tmp_path/'staging'; control = tmp_path/'control'
    monkeypatch.setattr(owner, 'ROOT', root)
    monkeypatch.setattr(owner, 'CONTROL', control)
    monkeypatch.setattr(owner, 'COHORT', {'applicationId': '999', 'guildIds': ['1', '3']})
    monkeypatch.setattr(pwd, 'getpwnam', lambda _: SimpleNamespace(pw_uid=0, pw_gid=0, pw_name='synthetic-staging', pw_dir='/nonexistent'))
    worker = root/'worker'
    revision = root/'automation-controller/revisions'/owner.CONTROLLER
    for path in (worker, root/'data', root/'backups', control/'settings', revision):
        path.mkdir(parents=True, mode=0o700)
    (root/'data/gamerhq.db').touch(mode=0o600)
    repository = Path(__file__).resolve().parents[1]
    def git(*args):
        return subprocess.run(['git', '-c', 'safe.directory='+str(repository), '-C', str(repository), *args],
                              capture_output=True, check=True).stdout
    source = git('rev-parse', 'HEAD').decode().strip()
    for name in ('pilot_generation.py', 'pilot_cutover.py', 'pilot_activation.py', 'policy.py'):
        body = git('show', owner.CONTROLLER+':tools/staging_automation/'+name)
        for directory in (revision/'staging_automation', revision/'pilot-source/tools/staging_automation'):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            (directory/name).write_bytes(body)
    def write(path, value):
        body = value if isinstance(value, bytes) else (json.dumps(value, sort_keys=True)+'\n').encode()
        path.write_bytes(body); path.chmod(0o600)
        return body
    policy = {'repository': 'Duy-Phan96/GamerHQ', 'controllerCommit': owner.CONTROLLER, 'tenantPilot': owner.COHORT}
    profile = {'environment': 'staging', 'container': 'gamerhq-staging-bot', 'stagingGuildId': '1', 'stagingBotId': '999',
               'productionGuildId': '2', 'productionBotId': '888', 'database': str(root/'data/gamerhq.db'),
               'workRoot': str(worker), 'backupRoot': str(root/'backups')}
    p = write(control/'settings/profile.json', profile)
    original = write(control/owner.ORIGINAL, {'phase': 'COMMITTED', 'plan': {'files': [{'name': 'profile', 'after': p.hex()}]}})
    policy_raw = write(control/'automation-policy.json', policy)
    entry = write(root/'automation-controller/entry.py', b'# synthetic existing gate\n')
    write(control/owner.REPAIR, {'source': owner.CONTROLLER, 'phase': 'COMMITTED',
        'ancestorSha256': {owner.ORIGINAL: owner.sha(original)}, 'policyAfter': policy_raw.hex(), 'entryAfter': entry.hex()})
    write(worker/'automation-state.json', {'enabled': True, 'bootstrapVerified': True, 'recoveryRequired': False,
                                          'approvedImage': 'sha256:'+'1'*64})
    write(worker/owner.JOURNAL, {'phase': 'PILOT_ACTIVE', 'activationRun': '123'})
    write(worker/'operation.lock', b'0')
    real_run = subprocess.run
    external = []
    receipt = {'state': 'EVENT_RECOVERY_PREVIEW', **{key: False for key in ('databaseChanged', 'discordResourcesChanged',
        'gatewayChanged', 'productionChanged', 'applyAuthorized', 'activationAuthorized', 'controllerChanged')}}
    receipt.update(hostCommit=owner.HOST, controllerCommit=owner.CONTROLLER, checkpointVerified=True,
                   capacityReady=True, rc7EnrollmentAttempted=False, plan={'synthetic': True},
                   planHash=event_recovery.fingerprint({'synthetic': True}), quiescenceVerified=False)
    def run(args, **kwargs):
        if args[0] == '/usr/sbin/runuser':
            external.append(args)
            assert '--property=ProtectSystem=strict' in args
            assert '--property=NoNewPrivileges=yes' in args
            if 'stdin' in kwargs:
                payload = Path(args[-2])
                assert payload.parent.parent == control
                assert payload.parent.name.startswith('event-recovery-handoff-')
                assert payload.parent.stat().st_mode & 0o777 == 0o750
                assert payload.stat().st_mode & 0o777 == 0o440
                packet = json.loads(payload.read_bytes())
                assert owner.sha(Path(args[-2]).read_bytes()) == args[-1]
                assert os.path.samestat(os.fstat(kwargs['stdin'].fileno()), (worker/'operation.lock').stat())
                assert args[-3] == str(revision)
                assert packet['approval'] == 'RECOVER STAGING EVENT ' + receipt['planHash']
                assert set(packet['applySources']) == {owner.FILES[0], *owner.APPLY_FILES}
                assert packet['approvedPlan'] == receipt['plan']
                for name, body in packet['applySources'].items():
                    assert owner.sha(body.encode()) == packet['applyHashes'][name]
                result = {'state': 'EVENT_RECOVERY_LAUNCHER_QUALIFIED' if packet['mode']=='qualify' else 'RECONCILIATION_REQUIRED',
                          'hostCommit': owner.HOST, 'controllerCommit': owner.CONTROLLER,
                          'checkpointVerified': True, 'capacityReady': True, 'skillHealthVerified': False,
                          'sameRC6ContainerHealthy': True, 'productionChanged': False, 'activationAuthorized': False,
                          'controllerChanged': False, 'rc7EnrollmentAttempted': False}
                return SimpleNamespace(stdout=json.dumps(result), returncode=0)
            assert args[-1] == str(revision)
            packet = json.loads(kwargs['input'])
            assert set(packet['sources']) == set(owner.FILES)
            assert packet['host'] == owner.HOST
            for name, body in packet['sources'].items():
                assert owner.sha(body.encode()) == packet['hashes'][name]
            return SimpleNamespace(stdout=json.dumps(receipt), returncode=1 if 'workerFailure' in receipt else 0)
        args = [str(repository) if value == owner.REPOSITORY else value for value in args]
        # Fetch immutable objects from the local checkout, never the network.
        if args[0] == 'git':
            args = [args[0], '-c', 'safe.directory='+str(repository), *args[1:]]
        return real_run(args, **kwargs)
    monkeypatch.setattr(owner.subprocess, 'run', run)
    return SimpleNamespace(source=source, root=root, control=control, worker=worker, revision=revision,
                           external=external, receipt=receipt, write=write)


def test_owner_preview_preserves_real_immutable_controls(owner_fixture):
    f = owner_fixture
    before = {str(p): p.read_bytes() for root in (f.root, f.control) for p in root.rglob('*') if p.is_file()}
    assert owner.preview(f.source)['state'] == 'EVENT_RECOVERY_PREVIEW'
    assert len(f.external) == 1
    assert before == {str(p): p.read_bytes() for root in (f.root, f.control) for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('tamper', ['entry', 'history', 'controller', 'rc7', 'lock', 'false-receipt', 'sandbox-failure'])
def test_owner_preview_rejects_tampering_and_concurrent_operations(owner_fixture, tamper):
    f = owner_fixture
    if tamper == 'entry':
        f.write(f.root/'automation-controller/entry.py', b'changed')
    elif tamper == 'history':
        f.write(f.control/owner.ORIGINAL, {'phase': 'changed'})
    elif tamper == 'controller':
        f.write(f.revision/'staging_automation/pilot_cutover.py', b'changed')
    elif tamper == 'rc7':
        f.write(f.control/'pilot-rc7-upgrade-transition.json', {})
    elif tamper == 'false-receipt':
        f.receipt['productionChanged'] = True
    elif tamper == 'sandbox-failure':
        f.receipt.clear()
        f.receipt.update(workerFailure={'stage': 'CHECKPOINT', 'reason': 'PILOT_CHECKPOINT_REJECTED'})
    if tamper == 'lock':
        import fcntl
        with (f.worker/'operation.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            with pytest.raises(BlockingIOError):
                owner.preview(f.source)
    else:
        with pytest.raises(ValueError):
            owner.preview(f.source)
    assert len(f.external) == (1 if tamper in ('false-receipt', 'sandbox-failure') else 0)


def test_sandbox_failure_retains_safe_stage_without_subprocess_output(monkeypatch, capsys):
    monkeypatch.setattr(owner.sys, 'argv', ['preview', '--source', '1'*40])
    def fail(source):
        raise owner.SandboxFailure('PILOT_CHECKPOINT_REJECTED', 'CHECKPOINT')
    monkeypatch.setattr(owner, 'preview', fail)
    assert owner.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report['stage'] == 'CHECKPOINT' and report['reason'] == 'PILOT_CHECKPOINT_REJECTED'
    assert report['applyAuthorized'] is False


def test_owner_qualification_retains_lock_and_immutable_controls(owner_fixture):
    f = owner_fixture
    before = {str(p): p.read_bytes() for root in (f.root,f.control) for p in root.rglob('*') if p.is_file()}
    assert owner.preview(f.source, mode='qualify')['state'] == 'EVENT_RECOVERY_LAUNCHER_QUALIFIED'
    assert len(f.external) == 2
    assert before == {str(p): p.read_bytes() for root in (f.root,f.control) for p in root.rglob('*') if p.is_file()}


def test_recovery_requires_exact_interactive_approval(owner_fixture):
    f = owner_fixture
    with pytest.raises(ValueError, match='OWNER_APPROVAL_REQUIRED'):
        owner.preview(f.source, mode='recover', confirm=lambda *args: 'wrong')
    assert len(f.external) == 1


def test_owner_recovery_passes_approved_plan_to_same_locked_worker(owner_fixture):
    f = owner_fixture
    assert owner.preview(f.source, mode='recover', confirm=lambda receipt, approval: approval)['state'] == 'RECONCILIATION_REQUIRED'
    assert len(f.external) == 2


@pytest.mark.parametrize('case,stage,reason', [
    ('missing-lock','APPLY_LOCK','APPLY_LOCK_PATH_MISSING'),
    ('wrong-fd','APPLY_LOCK','APPLY_LOCK_REJECTED'),
    ('missing-packet','APPLY_PACKET','APPLY_PACKET_MISSING'),
    ('wrong-hash','APPLY_PACKET','APPLY_PACKET_REJECTED'),
])
def test_actual_worker_handoff_failure_is_precise(tmp_path, case, stage, reason):
    if os.name != 'posix' or os.geteuid() != 0:
        pytest.skip('disposable POSIX root handoff fixture')
    import fcntl
    control = tmp_path/'control'
    control.mkdir(mode=0o700)
    handoff = control/'event-recovery-handoff-fixture'
    handoff.mkdir(mode=0o750)
    handoff.chmod(0o750)
    packet = handoff/'packet.json'
    body = b'{"mode":"qualify"}'
    if case != 'missing-packet':
        packet.write_bytes(body)
        packet.chmod(0o440)
    lock = tmp_path/'operation.lock'
    lock.touch(mode=0o600)
    named = tmp_path/'missing.lock' if case == 'missing-lock' else lock
    other = tmp_path/'different.lock'
    other.touch(mode=0o600)
    # Execute the actual embedded bootstrap; substitute only disposable paths.
    worker_code = owner.WORKER.replace('/opt/gamerhq-staging/worker/operation.lock', str(named)).replace('/etc/gamerhq-staging',str(control))
    with lock.open('rb') as held, other.open('rb') as wrong:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = subprocess.run([sys.executable,'-I','-B','-c',worker_code,str(tmp_path/'revision'),
                              str(packet), '0'*64 if case=='wrong-hash' else owner.sha(body)],
                             stdin=wrong if case=='wrong-fd' else held,
                             capture_output=True,text=True,timeout=15)
    assert run.returncode != 0
    failure = json.loads(run.stdout)['workerFailure']
    assert failure['stage'] == stage
    assert failure['reason'] == reason
    assert str(tmp_path) not in run.stdout
