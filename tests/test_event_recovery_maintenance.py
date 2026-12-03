"""Offline contract tests of the exact RC6 maintenance stop/restart boundary."""
import os
from types import SimpleNamespace

import pytest

from tools import event_recovery_maintenance as maintenance


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    if os.name != 'posix':
        pytest.skip('POSIX operation lock required')
    root = tmp_path
    worker = root / 'worker'
    worker.mkdir()
    lock = worker / 'operation.lock'
    lock.touch(mode=0o600)
    monkeypatch.setattr(maintenance, 'ROOT', root)
    container = 'a' * 64
    image = 'sha256:' + 'b' * 64
    class Backend:
        profile = {'environment': 'staging', 'container': 'gamerhq-staging-bot',
                   'stagingGuildId': maintenance.GUILD, 'stagingBotId': maintenance.BOT,
                   'productionGuildId': '2', 'productionBotId': '3',
                   'workRoot': str(worker), 'database': str(root/'data/gamerhq.db'),
                   'backupRoot': str(root/'backups')}
        policy = {'controllerCommit': maintenance.CONTROLLER}
        def __init__(self):
            self.calls = []
            self.row = {'Id': container, 'Image': image,
                        'Config': {'Labels': {'org.opencontainers.image.revision': maintenance.HOST}},
                        'State': {'Running': True, 'Status': 'running', 'Restarting': False,
                                  'Pid': 55, 'Health': {'Status': 'healthy'}}}
            self.stop_failure = False
            self.start_failure = False
        def inspect(self):
            return self.row
        def run(self, args, *, timeout, pass_fds):
            assert pass_fds == (self.operation_lock,)
            assert args[-1] == container
            self.calls.append(args[1])
            if args[1] == 'stop':
                self.row['State'].update(Running=False, Status='exited', Pid=0)
                if self.stop_failure:
                    raise RuntimeError('private output')
            elif args[1] == 'start':
                if self.start_failure:
                    raise RuntimeError('private output')
                self.row['State'].update(Running=True, Status='running', Pid=56)
    b = Backend()
    plan = {'version': 1, 'guildId': int(maintenance.GUILD), 'eventId': 'raid',
            'action': 'CLEAR_ONE_CLAIM_THEN_RECONCILE', 'voiceScope': 'IDLE_UNBOUND_TEXT_ONLY',
            'expiresAt': 1600}
    approval = 'RECOVER STAGING EVENT ' + maintenance.plan_hash(plan)
    with lock.open('rb') as stream:
        b.operation_lock = stream.fileno()
        def verify(fd, actual):
            assert fd == stream.fileno() and actual == plan
            assert b.row['State']['Running'] is True
            return True
        def apply(fd, actual, token):
            assert fd == stream.fileno() and actual == plan and token == approval
            assert b.row['State']['Running'] is False
            b.calls.append('apply')
            return {'state': 'RECONCILED_OTHER_HEALTH_BLOCKERS'}
        kwargs = dict(container_id=container, image=image, plan=plan, approval=approval,
                      verify_preflight=verify, apply_quiesced=apply, clock=lambda: 1000, sleep=lambda _: None)
        yield SimpleNamespace(backend=b, kwargs=kwargs, lock=lock)


def test_same_container_is_restarted_and_skill_health_not_fabricated(scenario):
    result = maintenance.execute(scenario.backend, **scenario.kwargs)
    assert scenario.backend.calls == ['stop', 'apply', 'start']
    assert result['state'] == 'RECONCILED_OTHER_HEALTH_BLOCKERS'
    assert result['sameRC6ContainerHealthy'] and not result['skillHealthVerified']


@pytest.mark.parametrize('bad', ['approval', 'preflight', 'expired', 'changed-image', 'production'])
def test_bad_preflight_never_stops(scenario, bad):
    b, k = scenario.backend, scenario.kwargs
    if bad == 'approval':
        k['approval'] = 'bad'
    elif bad == 'preflight':
        k['verify_preflight'] = lambda *a: False
    elif bad == 'expired':
        k['clock'] = lambda: 1601
    elif bad == 'changed-image':
        b.row['Image'] = 'sha256:' + 'c' * 64
    else:
        b.profile = {**b.profile, 'environment': 'production'}
    with pytest.raises(maintenance.MaintenanceRejected):
        maintenance.execute(b, **k)
    assert not b.calls


@pytest.mark.parametrize('bad', ['stop', 'apply', 'restart', 'identity', 'receipt'])
def test_failure_never_reports_recovered_or_starts_unknown_container(scenario, bad):
    b, k = scenario.backend, scenario.kwargs
    if bad == 'stop':
        b.stop_failure = True
    elif bad == 'apply':
        def fail(*args):
            raise RuntimeError('private output')
        k['apply_quiesced'] = fail
    elif bad == 'restart':
        b.start_failure = True
    elif bad == 'identity':
        def change(*args):
            b.row['Id'] = 'c' * 64
            raise RuntimeError('private output')
        k['apply_quiesced'] = change
    else:
        k['apply_quiesced'] = lambda *a: {'state': 'private output'}
    result = maintenance.execute(b, **k)
    assert not result['skillHealthVerified']
    assert 'private output' not in str(result)
    if bad in ('restart', 'identity'):
        assert result['state'] == 'RECOVERY_RESTART_REQUIRES_OWNER'
    else:
        assert result['state'] == 'RECOVERY_APPLY_UNCONFIRMED'
        assert b.calls[-1] == 'start'
    if bad == 'identity':
        assert 'start' not in b.calls
    if bad == 'stop':
        assert 'apply' not in b.calls


def test_separate_lock_cannot_enter_while_owner_holds_operation_lock(scenario):
    import fcntl
    b = scenario.backend
    with scenario.lock.open('rb') as other:
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            maintenance.execute(b, **scenario.kwargs)
    assert not b.calls
