"""Quiesced host-side claim release; ordinary RC6 scheduler reconciles after restart.

No Discord credentials or Skill installation are needed in this process.
Not a CLI or a live admission boundary. The owner launcher must use the
existing maintenance envelope with a freshly verified GET-only plan, exact
container/mount/inode proof and the actual inherited deployment lock.
"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

from tools.event_recovery_snapshot import RecoveryRejected, fingerprint, snapshot
from tools import event_recovery_maintenance as envelope


def _identity(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RecoveryRejected('RECOVERY_FILE_IDENTITY_REJECTED')
    return info.st_dev, info.st_ino


@contextmanager
def _instance_lock(path, expected):
    import fcntl
    if _identity(path) != expected:
        raise RecoveryRejected('INSTANCE_LOCK_BINDING_REJECTED')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) != expected or not stat.S_ISREG(info.st_mode):
            raise RecoveryRejected('INSTANCE_LOCK_BINDING_REJECTED')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _connect(path, mode):
    return sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True, timeout=5)


def _logical(conn):
    digest = hashlib.sha256()
    for line in conn.iterdump():
        digest.update(line.encode()); digest.update(b'\n')
    return digest.hexdigest()


def _verify(conn):
    if (conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]
            or not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='games'").fetchone()):
        raise RecoveryRejected('BACKUP_CONTENT_REJECTED')


def _backup(source, path):
    with closing(_connect(source, 'ro')) as origin:
        before = _logical(origin)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        with closing(_connect(path, 'rw')) as target:
            origin.backup(target)
            _verify(target)
            if _logical(target) != before or _logical(origin) != before:
                raise RecoveryRejected('BACKUP_CONTENT_REJECTED')
        with path.open('rb') as stream:
            os.fsync(stream.fileno())
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return before


def release(backend, *, container_id, image, plan, approval, database_identity,
            instance_identity, backup):
    """Release precisely the claim in the approved snapshot, never a resource flag.

    The caller has already checked Discord ownership through the GET-only preview
    against the approved plan. The exact stopped container and both local locks
    are checked again here. The expected identities must originate from the
    running RC6 container's stat probe AND match the host files before stopping.
    No asynchronous work, no restore and no Discord mutation; normal scheduler
    health is assessed separately after the exact RC6 restart.
    """
    envelope._binding(backend)
    envelope._lock(backend)
    envelope._approved(plan, approval, int(time.time()))
    if not envelope._stopped(envelope._inspect(backend, container_id, image)):
        raise RecoveryRejected('RC6_NOT_QUIESCED')
    database = Path(backend.profile['database'])
    lock = Path(str(database) + '.instance.lock')
    backup = Path(backup)
    backup_root = Path(backend.profile['backupRoot'])
    if (database.resolve(strict=True) != database or lock.resolve(strict=True) != lock
            or backup_root.resolve(strict=True) != backup_root or backup.parent != backup_root
            or backup.name != 'event-recovery-' + fingerprint(plan) + '.db'
            or _identity(database) != database_identity):
        raise RecoveryRejected('RECOVERY_PATH_BINDING_REJECTED')
    guild = int(envelope.GUILD)
    key = 'effect.v1:' + plan['eventId']
    receipt_key = f'event_recovery:{guild}:' + fingerprint(plan)
    with _instance_lock(lock, instance_identity):
        if _identity(database) != database_identity:
            raise RecoveryRejected('RECOVERY_FILE_IDENTITY_REJECTED')
        with closing(_connect(database, 'ro')) as conn:
            conn.execute('BEGIN')
            current = snapshot(conn, plan['eventId'], guild_id=guild)
            prior = conn.execute('SELECT value FROM settings WHERE key=?', (receipt_key,)).fetchone()
            if current['claim'] is None and prior:
                if json.loads(prior[0]).get('state') != 'RECONCILIATION_REQUIRED':
                    raise RecoveryRejected('RECOVERY_RECEIPT_REJECTED')
                return {'state': 'RECONCILIATION_REQUIRED', 'repeated': True}
            if prior or current['claim'] is None or fingerprint(current) != plan['snapshotHash']:
                raise RecoveryRejected('PREVIEW_CHANGED')
            if current['resource'].get('synchronizationPending') is not True:
                raise RecoveryRejected('RESOURCE_BINDING_REJECTED')
        before = _backup(database, backup)
        if not envelope._stopped(envelope._inspect(backend, container_id, image)):
            raise RecoveryRejected('RC6_NOT_QUIESCED')
        envelope._approved(plan, approval, int(time.time()))
        if _identity(database) != database_identity or _identity(lock) != instance_identity:
            raise RecoveryRejected('RECOVERY_FILE_IDENTITY_REJECTED')
        with closing(_connect(database, 'rw')) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if _logical(conn) != before or fingerprint(snapshot(conn, plan['eventId'], guild_id=guild)) != plan['snapshotHash']:
                raise RecoveryRejected('PREVIEW_CHANGED')
            row = conn.execute('SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?',
                               (guild, 'event-manager', key)).fetchone()
            if row is None or conn.execute('DELETE FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=? AND value_json=?',
                                           (guild, 'event-manager', key, row[0])).rowcount != 1:
                raise RecoveryRejected('CLAIM_CHANGED')
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?)',
                         (receipt_key, json.dumps({'state': 'RECONCILIATION_REQUIRED', 'backupHash': before})))
        return {'state': 'RECONCILIATION_REQUIRED', 'repeated': False}
