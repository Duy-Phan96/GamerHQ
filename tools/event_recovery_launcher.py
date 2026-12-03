"""Scoped owner-launcher callbacks; no new Discord writer."""
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import stat
import time

from tools import event_recovery_claim as claim
from tools import event_recovery_maintenance as envelope
from tools.event_recovery_snapshot import fingerprint, snapshot

STAT_PROBE = """
import json,stat
from pathlib import Path
result=[]
for name in ('/app/runtime/data/gamerhq.db','/app/runtime/data/gamerhq.db.instance.lock'):
 s=Path(name).lstat()
 if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise ValueError('FILE_IDENTITY_REJECTED')
 result.append([s.st_dev,s.st_ino])
print(json.dumps(result))
"""


def require(condition, reason):
    if not condition:
        raise envelope.MaintenanceRejected(reason)


def same_plan(fresh, approved):
    return ({k: v for k, v in fresh.items() if k != 'expiresAt'}
            == {k: v for k, v in approved.items() if k != 'expiresAt'})


def qualify(backend, container, approved, approval, fresh, *, operation_lock):
    """No mutation: require the actual inherited lock and same files as RC6."""
    backend.operation_lock = operation_lock
    envelope._binding(backend)
    envelope._lock(backend)
    envelope._approved(approved, approval, int(time.time()))
    cid, image = container['Id'], container['Image']
    require(envelope._healthy(envelope._inspect(backend, cid, image)), 'RC6_RUNNING_REQUIRED')
    require(fresh.get('state') == 'EVENT_RECOVERY_PREVIEW'
            and fresh.get('pendingResources') == fresh.get('effectClaims') == 1
            and fresh.get('quiescenceVerified') is False
            and all(fresh.get(k) is False for k in ('databaseChanged','discordResourcesChanged',
                'gatewayChanged','productionChanged','applyAuthorized'))
            and isinstance(fresh.get('plan'), dict)
            and fingerprint(fresh['plan']) == fresh.get('planHash')
            and same_plan(fresh['plan'], approved), 'FRESH_PREVIEW_CHANGED')
    database = Path(backend.profile['database'])
    lock = Path(str(database) + '.instance.lock')
    backup_root = Path(backend.profile['backupRoot'])
    require(all(p.resolve(strict=True) == p for p in (database, lock, backup_root)),
            'RECOVERY_PATH_BINDING_REJECTED')
    identities = (claim._identity(database), claim._identity(lock))
    observed = json.loads(backend.run(['docker','exec','--user','10001:10001',cid,
        'python','-I','-B','-c',STAT_PROBE], timeout=30))
    require(observed == [list(i) for i in identities], 'CONTAINER_INODE_MISMATCH')
    require(all(os.access(p, os.R_OK | os.W_OK) for p in (database, database.parent, backup_root))
            and os.access(lock, os.R_OK), 'MAINTENANCE_STORAGE_ACCESS_REJECTED')
    fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) == identities[1],
                'INSTANCE_LOCK_BINDING_REJECTED')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise envelope.MaintenanceRejected('LIVE_INSTANCE_LOCK_NOT_HELD')
    finally:
        os.close(fd)
    with closing(claim._connect(database, 'ro')) as conn:
        conn.execute('BEGIN')
        current = snapshot(conn, approved['eventId'], guild_id=int(envelope.GUILD))
        require(current['claim'] is not None and fingerprint(current) == approved['snapshotHash'],
                'HOST_SNAPSHOT_MISMATCH')
    backup = backup_root / ('event-recovery-' + fingerprint(approved) + '.db')
    require(not os.path.lexists(backup), 'RECOVERY_BACKUP_ALREADY_EXISTS')
    require(envelope._healthy(envelope._inspect(backend, cid, image)), 'RC6_RUNNING_REQUIRED')
    return identities, backup


def execute(backend, container, approved, approval, fresh, *, operation_lock, qualification_only=True):
    identities, backup = qualify(backend, container, approved, approval, fresh, operation_lock=operation_lock)
    if qualification_only:
        return {'state': 'EVENT_RECOVERY_LAUNCHER_QUALIFIED', 'sameRC6ContainerHealthy': True,
                'skillHealthVerified': False, 'recoveryResult': None, 'productionChanged': False,
                'activationAuthorized': False}
    cid, image = container['Id'], container['Image']
    def recheck(fd, plan):
        return (fd == operation_lock and plan == approved
                and all(claim._identity(path) == expected for path, expected in zip(
                    (Path(backend.profile['database']), Path(backend.profile['database'] + '.instance.lock')), identities)))
    def apply(fd, plan, token):
        if fd != operation_lock:
            raise envelope.MaintenanceRejected('OPERATION_LOCK_REJECTED')
        return claim.release(backend, container_id=cid, image=image, plan=plan, approval=token,
                             database_identity=identities[0], instance_identity=identities[1], backup=backup)
    return envelope.execute(backend, container_id=cid, image=image, plan=approved, approval=approval,
                            verify_preflight=recheck, apply_quiesced=apply)
