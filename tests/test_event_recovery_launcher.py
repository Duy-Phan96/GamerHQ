"""Real inherited descriptors and scoped, no-Discord claim-only launcher tests."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tools import event_recovery_launcher as launcher
from tools import event_recovery_maintenance as envelope
from tools.event_recovery_snapshot import fingerprint
from test_event_recovery_claim import ready
from test_event_recovery import prepared, resources


@pytest.fixture
def live(ready):
    import fcntl
    r = ready
    b = r.backend
    r.row['State'].update(Running=True, Status='running', Pid=5, Restarting=False,
                          Health={'Status': 'healthy'})
    calls = []
    def run(args, **kwargs):
        calls.append(args[1])
        if args[1] == 'exec':
            return json.dumps([list(r.args['database_identity']), list(r.args['instance_identity'])])
        raise AssertionError('qualification must never stop/start')
    b.run = run
    plan = r.args['plan']
    fresh = {'state': 'EVENT_RECOVERY_PREVIEW', 'pendingResources': 1, 'effectClaims': 1,
             'quiescenceVerified': False, 'plan': plan, 'planHash': fingerprint(plan),
             **dict.fromkeys(('databaseChanged','discordResourcesChanged','gatewayChanged','productionChanged','applyAuthorized'), False)}
    with r.instance.open('rb') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield SimpleNamespace(r=r, b=b, fresh=fresh, calls=calls, held=handle)


def invoke(live, **kwargs):
    r = live.r
    return launcher.execute(live.b, r.row, r.args['plan'], r.args['approval'], live.fresh,
                            operation_lock=live.b.operation_lock, **kwargs)


def test_live_qualification_never_stops_or_changes_db(live):
    before = live.r.database.read_bytes()
    result = invoke(live, qualification_only=True)
    assert result['state'] == 'EVENT_RECOVERY_LAUNCHER_QUALIFIED'
    assert live.calls == ['exec']
    assert live.r.database.read_bytes() == before
    assert not live.r.args['backup'].exists()


@pytest.mark.parametrize('bad', ['inode', 'fresh', 'unheld', 'backup', 'access'])
def test_qualification_rejects_before_stop(live, bad):
    if bad == 'inode':
        live.b.run = lambda *a, **k: '[[0,0],[0,0]]'
    elif bad == 'fresh':
        live.fresh['plan'] = {**live.fresh['plan'], 'snapshotHash': 'bad'}
        live.fresh['planHash'] = fingerprint(live.fresh['plan'])
    elif bad == 'unheld':
        import fcntl
        fcntl.flock(live.held, fcntl.LOCK_UN)
    elif bad == 'backup':
        live.r.args['backup'].touch()
    before = live.r.database.read_bytes()
    with patch.object(launcher.os, 'access', return_value=bad != 'access'):
        with pytest.raises(envelope.MaintenanceRejected):
            invoke(live, qualification_only=False)
    assert 'stop' not in live.calls
    assert live.r.database.read_bytes() == before


def test_inherited_stdin_preserves_open_description(tmp_path):
    if os.name != 'posix':
        pytest.skip('POSIX flock only')
    import fcntl
    path = tmp_path/'operation.lock'
    path.touch(mode=0o600)
    code = "import fcntl; fcntl.flock(0,fcntl.LOCK_EX|fcntl.LOCK_NB); print('INHERITED')"
    with path.open('rb') as owner, path.open('rb') as separate:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        good = subprocess.run([sys.executable,'-I','-B','-c',code],stdin=owner,capture_output=True,text=True)
        bad = subprocess.run([sys.executable,'-I','-B','-c',code],stdin=separate,capture_output=True,text=True)
        assert good.returncode == 0 and good.stdout.strip() == 'INHERITED'
        assert bad.returncode != 0


def test_complete_mocked_stop_release_restart(live):
    import fcntl
    from test_event_recovery_claim import rows
    r = live.r
    before, managed = rows(r.database)
    original_run = live.b.run
    def run(args, **kwargs):
        if args[1] == 'exec':
            return original_run(args, **kwargs)
        live.calls.append(args[1])
        if args[1] == 'stop':
            fcntl.flock(live.held, fcntl.LOCK_UN)
            r.row['State'].update(Running=False,Status='exited',Pid=0)
        elif args[1] == 'start':
            fcntl.flock(live.held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r.row['State'].update(Running=True,Status='running',Pid=6)
    live.b.run = run
    result = invoke(live, qualification_only=False)
    assert result['state'] == 'RECONCILIATION_REQUIRED'
    assert result['sameRC6ContainerHealthy'] and not result['skillHealthVerified']
    assert live.calls == ['exec','stop','start']
    after, managed_after = rows(r.database)
    assert after == [row for row in before if row[:3] != (1,'event-manager','effect.v1:raid')]
    assert managed_after == managed
    assert rows(r.args['backup']) == (before, managed)
