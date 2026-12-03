"""Host-side stop/restart envelope for owner-reviewed Event Manager maintenance.

Library only: no CLI, Bridge registration, or Discord/SQLite mutation here.
The eventual immutable launcher must provide qualified callbacks using the
installed source, exact Skill artifact and inherited operation lock. Never
dispatch this from the live Gateway or treat Docker health as Skill health.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import stat
import time

HOST = '151acb38cfbea47184ed460525701ed8aeee90ce'
CONTROLLER = '15e8fc890cf903d1e46a0d5b40bcb81fb3a6ab5e'
GUILD = '1567098041641738331'
BOT = '1567098530525351976'
ROOT = Path('/opt/gamerhq-staging')


class MaintenanceRejected(ValueError):
    pass


def plan_hash(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def _lock(backend):
    import fcntl
    fd = backend.operation_lock
    if type(fd) is not int:
        raise MaintenanceRejected('OPERATION_LOCK_REQUIRED')
    named = (ROOT / 'worker/operation.lock').lstat()
    actual = os.fstat(fd)
    if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
            or named.st_uid != os.geteuid()
            or stat.S_IMODE(named.st_mode) != 0o600
            or not os.path.samestat(named, actual)):
        raise MaintenanceRejected('OPERATION_LOCK_REJECTED')
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def _binding(backend):
    p, policy = backend.profile, backend.policy
    if (p.get('environment') != 'staging' or p.get('container') != 'gamerhq-staging-bot'
            or p.get('stagingGuildId') != GUILD or p.get('stagingBotId') != BOT
            or p.get('productionBotId') == BOT or p.get('productionGuildId') == GUILD
            or p.get('workRoot') != str(ROOT / 'worker')
            or p.get('backupRoot') != str(ROOT / 'backups')
            or p.get('database') != str(ROOT / 'data/gamerhq.db')
            or policy.get('controllerCommit') != CONTROLLER):
        raise MaintenanceRejected('STAGING_BINDING_REQUIRED')


def _inspect(backend, container_id, image):
    row = backend.inspect()  # existing strict HostBackend identity/mount/resource verifier
    if (row.get('Id') != container_id or row.get('Image') != image
            or row.get('Config', {}).get('Labels', {}).get('org.opencontainers.image.revision') != HOST):
        raise MaintenanceRejected('RC6_CONTAINER_CHANGED')
    return row['State']


def _running(state):
    return state.get('Running') is True and state.get('Status') == 'running' and state.get('Restarting') is False


def _stopped(state):
    return (state.get('Running') is False and state.get('Status') == 'exited'
            and state.get('Pid') == 0 and state.get('Restarting') is False)


def _healthy(state):
    return _running(state) and state.get('Health', {}).get('Status') == 'healthy'


def _approved(plan, approval, now):
    if (not isinstance(plan, dict) or type(plan.get('version')) is not int or plan['version'] != 1
            or type(plan.get('guildId')) is not int or str(plan['guildId']) != GUILD
            or not re.fullmatch('[A-Za-z0-9-]{1,64}', str(plan.get('eventId', '')))
            or plan.get('action') != 'CLEAR_ONE_CLAIM_THEN_RECONCILE'
            or plan.get('voiceScope') not in ('DISABLED', 'IDLE_UNBOUND_TEXT_ONLY')
            or type(plan.get('expiresAt')) is not int
            or not now <= plan['expiresAt'] <= now + 600
            or approval != 'RECOVER STAGING EVENT ' + plan_hash(plan)):
        raise MaintenanceRejected('OWNER_APPROVAL_REQUIRED')


def execute(backend, *, container_id, image, plan, approval, verify_preflight, apply_quiesced,
            clock=time.time, sleep=time.sleep):
    """Stop only the exact active RC6 container; always attempt its own restart.

    verify_preflight must verify the sealed checkpoint, retention, rootless daemon
    and a fresh GET-only snapshot matching the approved plan, under this lock.
    apply_quiesced must be synchronous and finish all maintenance subprocesses
    before returning/raising; it inherits the real operation-lock descriptor.
    The existing maintenance session independently holds the database instance lock
    and verifies the backup before any CAS. These callbacks are not yet exposed
    by an owner launcher. Do not pass an unqualified callable in live operation.

    No restore, redeploy, compose change, policy change, or RC7 enrollment.
    A repair failure still restarts the same RC6 image, not a fallback image.
    Docker readiness is reported separately from the still-unverified Skill health.
    """
    _binding(backend)
    fd = _lock(backend)
    if not re.fullmatch('[0-9a-f]{64}', container_id) or not re.fullmatch('sha256:[0-9a-f]{64}', image):
        raise MaintenanceRejected('RC6_CONTAINER_REQUIRED')
    _approved(plan, approval, int(clock()))
    if not _healthy(_inspect(backend, container_id, image)):
        raise MaintenanceRejected('RC6_RUNNING_REQUIRED')
    # No stop before the protected preflight or if the plan expires during it.
    if verify_preflight(fd, plan) is not True:
        raise MaintenanceRejected('MAINTENANCE_PREFLIGHT_REJECTED')
    _approved(plan, approval, int(clock()))
    if not _healthy(_inspect(backend, container_id, image)):
        raise MaintenanceRejected('RC6_RUNNING_REQUIRED')
    result, failure, restart = None, None, False
    try:
        # Even if the stop command errors after stopping, finally re-inspects.
        backend.run(['docker', 'stop', '--time', '30', container_id], timeout=90, pass_fds=(fd,))
        if not _stopped(_inspect(backend, container_id, image)):
            raise MaintenanceRejected('RC6_NOT_QUIESCED')
        _approved(plan, approval, int(clock()))
        result = apply_quiesced(fd, plan, approval)
        if (not isinstance(result, dict)
                or result.get('state') not in ('RECONCILED', 'RECONCILED_OTHER_HEALTH_BLOCKERS', 'RECONCILIATION_REQUIRED')):
            raise MaintenanceRejected('MAINTENANCE_RECEIPT_REJECTED')
    except Exception:
        # Never serialize raw subprocess output or exception text.
        failure = 'RECOVERY_APPLY_UNCONFIRMED'
    finally:
        try:
            state = _inspect(backend, container_id, image)
            if _stopped(state):
                backend.run(['docker', 'start', container_id], timeout=90, pass_fds=(fd,))
            elif not _running(state):
                raise MaintenanceRejected('RC6_RESTART_REQUIRES_OWNER')
            for _ in range(60):
                if _healthy(_inspect(backend, container_id, image)):
                    restart = True
                    break
                sleep(2)
        except Exception:
            restart = False
    return {'state': ('RECOVERY_RESTART_REQUIRES_OWNER' if not restart else
                      failure or result['state']),
            'sameRC6ContainerHealthy': restart, 'skillHealthVerified': False,
            'recoveryResult': result['state'] if isinstance(result, dict) and result.get('state') in
                ('RECONCILED', 'RECONCILED_OTHER_HEALTH_BLOCKERS', 'RECONCILIATION_REQUIRED') else None,
            'productionChanged': False, 'activationAuthorized': False}
