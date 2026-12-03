"""Claim-only recovery preserves domain and resources until normal Host restart."""
import asyncio
import json
import os
import time
from types import SimpleNamespace

import pytest

from database import db
from hosts.gamerhq import event_recovery as recovery
from tools import event_recovery_claim as claim
from tools import event_recovery_maintenance as envelope
from test_event_recovery import prepared, resources, seed_idle_voice_case, domain


@pytest.fixture
def ready(prepared, tmp_path, monkeypatch):
    if os.name != 'posix':
        pytest.skip('POSIX lock required')
    seed_idle_voice_case(prepared)
    root = tmp_path / 'root'
    worker = root / 'worker'
    worker.mkdir(parents=True)
    data = root / 'data'
    data.mkdir()
    backups = root / 'backups'
    backups.mkdir()
    operation = worker / 'operation.lock'
    operation.touch(mode=0o600)
    database = data / 'gamerhq.db'
    # The fixture uses an isolated copy of the exact source schema and domain.
    from tools.backup_database import backup_database
    backup_database(database, source=db.DB_PATH)
    instance = data / 'gamerhq.db.instance.lock'
    instance.touch(mode=0o600)
    monkeypatch.setattr(envelope, 'ROOT', root)
    monkeypatch.setattr(envelope, 'GUILD', '1')
    monkeypatch.setattr(envelope, 'BOT', '999')
    plan = asyncio.run(prepared.session.preview('raid'))
    cid = 'a' * 64
    image = 'sha256:' + 'b' * 64
    row = {'Id': cid, 'Image': image,
           'Config': {'Labels': {'org.opencontainers.image.revision': envelope.HOST}},
           'State': {'Running': False, 'Status': 'exited', 'Pid': 0, 'Restarting': False}}
    profile = {'environment': 'staging', 'container': 'gamerhq-staging-bot', 'stagingGuildId': '1',
               'stagingBotId': '999', 'productionGuildId': '2', 'productionBotId': '3',
               'database': str(database), 'workRoot': str(worker), 'backupRoot': str(backups)}
    with operation.open('rb') as handle:
        backend = SimpleNamespace(profile=profile, policy={'controllerCommit': envelope.CONTROLLER},
                                  operation_lock=handle.fileno(), inspect=lambda: row)
        args = dict(container_id=cid, image=image, plan=plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan),
                    database_identity=claim._identity(database), instance_identity=claim._identity(instance),
                    backup=backups / ('event-recovery-' + recovery.fingerprint(plan) + '.db'))
        yield SimpleNamespace(backend=backend, args=args, database=database, instance=instance, row=row)


def rows(path):
    with claim._connect(path, 'ro') as conn:
        return (conn.execute('SELECT * FROM skill_storage ORDER BY guild_id,skill_id,storage_key').fetchall(),
                conn.execute('SELECT * FROM skill_managed_resources ORDER BY guild_id,skill_id,resource_key').fetchall())


def test_claim_release_only_changes_exact_claim_and_receipt(ready):
    before, resources_before = rows(ready.database)
    result = claim.release(ready.backend, **ready.args)
    assert result == {'state': 'RECONCILIATION_REQUIRED', 'repeated': False}
    after, resources_after = rows(ready.database)
    assert after == [r for r in before if r[:3] != (1, 'event-manager', 'effect.v1:raid')]
    assert resources_after == resources_before
    assert rows(ready.args['backup']) == (before, resources_before)
    assert claim.release(ready.backend, **ready.args) == {'state': 'RECONCILIATION_REQUIRED', 'repeated': True}


@pytest.mark.parametrize('bad', ['running', 'wrong-inode', 'expired', 'changed-claim', 'backup-exists', 'instance-held'])
def test_claim_release_fails_closed(ready, bad):
    import fcntl
    lock = None
    if bad == 'running':
        ready.row['State'].update(Running=True, Status='running', Pid=123)
    elif bad == 'wrong-inode':
        ready.args['instance_identity'] = (0, 0)
    elif bad == 'expired':
        ready.args['plan']['expiresAt'] = 1
        ready.args['approval'] = 'RECOVER STAGING EVENT ' + recovery.fingerprint(ready.args['plan'])
    elif bad == 'changed-claim':
        with claim._connect(ready.database, 'rw') as conn:
            conn.execute("UPDATE skill_storage SET value_json=? WHERE guild_id=1 AND storage_key='effect.v1:raid'",
                         ('{"token":"new","startedAt":1}',))
    elif bad == 'backup-exists':
        ready.args['backup'].touch()
    else:
        lock = ready.instance.open('rb')
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = rows(ready.database)
    try:
        with pytest.raises((ValueError, OSError)):
            claim.release(ready.backend, **ready.args)
    finally:
        if lock:
            lock.close()
    assert rows(ready.database) == before
