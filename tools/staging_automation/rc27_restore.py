"""RC27 isolated paired restoration proof. Never changes the live tenant DB.

This intentionally leaves the historical RC10-RC26 restore contract untouched.
Only exact sealed RC27 and RC26 fallback images may execute against verified copies.
"""
import hashlib
import inspect
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from contextlib import closing

from .policy import Denied
from .host_promotion import retained_state, require_retained
from . import rc27_packages as packages


def progression_state(path):
    """Retain the complete persisted XP ledger/config/lifecycle, including other
    guild rows in a legacy primary database. Values never leave the probe.
    """
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        return {
            'lifecycle': conn.execute("SELECT * FROM skill_guild_state WHERE skill_id='progression' ORDER BY guild_id").fetchall(),
            'storage': conn.execute("SELECT * FROM skill_storage WHERE skill_id='progression' ORDER BY guild_id,storage_key").fetchall(),
            'settings': conn.execute("SELECT key,value FROM settings WHERE key GLOB 'progression*' ORDER BY key").fetchall(),
        }


def event_records(path):
    """Preserve all Event Skill state on both copies; no value is emitted."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        return {
            'lifecycle': conn.execute("SELECT * FROM skill_guild_state WHERE skill_id='event-manager' ORDER BY guild_id").fetchall(),
            'storage': conn.execute("SELECT * FROM skill_storage WHERE skill_id='event-manager' ORDER BY guild_id,storage_key").fetchall(),
            'resources': conn.execute("SELECT * FROM skill_managed_resources WHERE skill_id='event-manager' ORDER BY guild_id,resource_key").fetchall(),
            'authority': conn.execute("SELECT * FROM skill_domain_authority WHERE domain='event-manager' ORDER BY guild_id").fetchall(),
        }


RESTORE_PROBE = r"""
import asyncio, json, os, shutil, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, '/app')
from database import db
from database.tenants import GuildTenantStore
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from hosts.gamerhq.skill_packages import load_external_skill_packages
import sqlite3
from contextlib import closing
from tools.staging_automation.policy import Denied
# RETENTION_HELPER
# PROGRESSION_HELPER
# EVENT_HELPER

guild, primary = map(int, sys.argv[1:3])
version, xp_version = sys.argv[3:5]
with tempfile.TemporaryDirectory(dir='/tmp', prefix='rc27-restore-') as scratch:
    root = Path(scratch)
    path = root / (str(guild) + '.sqlite')
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as output:
        shutil.copyfileobj(sys.stdin.buffer, output, length=1024*1024)
    store = GuildTenantStore(primary_guild=primary,
        primary_database=root / (str(primary) + '.sqlite'),
        tenant_directory=root,
        additional_guilds=() if guild == primary else (guild,))
    with store.scope(guild):
        db.verify_pilot_schema()
        before = retained_state(path, guild, require_event_manager=guild == primary)
        xp_before = progression_state(path)
        event_before = event_records(path)
        member = SimpleNamespace(id=guild)
        bot = SimpleNamespace(guilds=[member], get_guild=lambda i: member if i == guild else None)
        runtime = GamerHQSkillRuntime(bot)
        report = load_external_skill_packages(runtime, ('event-manager', 'progression'))
        assert report.loaded == ('event-manager', 'progression') and report.unavailable == ()
        assert runtime.registry.get('event-manager').manifest.version == version
        assert runtime.registry.get('progression').manifest.version == xp_version
        assert runtime.source('progression') == ('external', 'gamerhq-skill-xp-progression')
        assert runtime.source('event-manager') == ('external', 'gamerhq-skill-event-manager')

        async def exercise():
            await runtime.register_all()
            enabled = bool(before['installed'] and before['installed'][2])
            assert await runtime.state.is_enabled(guild_id=guild, skill_id='event-manager') == enabled
            started = await runtime.manager.start(guild_id=guild, skill_id='event-manager')
            assert started == enabled
            assert runtime.manager.is_running(guild_id=guild, skill_id='event-manager') == enabled
            assert not await runtime.manager.start(guild_id=guild, skill_id='event-manager')
            # Do not install, enable, award XP or write configuration. Respect
            # all persisted lifecycle flags, including absent/disabled Skills.
            xp = next((row for row in xp_before['lifecycle'] if row[0] == guild), None)
            for name, pos in (('is_installed', 2), ('is_configured', 3), ('is_enabled', 4)):
                assert await getattr(runtime.state, name)(guild_id=guild, skill_id='progression') == bool(xp and xp[pos])
            xp_enabled = bool(xp and xp[4])
            assert await runtime.manager.start(guild_id=guild, skill_id='progression') == xp_enabled
            assert runtime.manager.is_running(guild_id=guild, skill_id='progression') == xp_enabled
            assert not await runtime.manager.start(guild_id=guild, skill_id='progression')
            # This is the Skill's read-only config health contract, also for
            # installed-but-disabled Skills. No management award API is called.
            skill = runtime.registry.get('progression')
            ctx = await runtime.context(guild, 'progression')
            assert (await skill.health_check(ctx)).state == 'PASS'
            assert await runtime.manager.stop(guild_id=guild, skill_id='progression') == xp_enabled
            assert not runtime.manager.is_running(guild_id=guild, skill_id='progression')
            assert runtime._scheduler_task is None
        asyncio.run(exercise())
        require_retained(before, retained_state(path, guild, require_event_manager=guild == primary))
        assert progression_state(path) == xp_before
        assert event_records(path) == event_before
        db.verify_pilot_schema()
print(json.dumps({'state':'PASS','version':version,'progressionVersion':xp_version,
                  'eventStatePreserved':True,'progressionStatePreserved':True,'gatewayStarted':False,'schedulerStarted':False}))
"""



def rehearse_restored_tenants(backend, candidate, fallback, preview, *, run=None):
    """Stream each verified tenant copy into both exact immutable images."""
    from .pilot_generation import COHORT
    probe = (RESTORE_PROBE.replace('# RETENTION_HELPER', inspect.getsource(retained_state) + '\n' + inspect.getsource(require_retained))
             .replace('# PROGRESSION_HELPER', inspect.getsource(progression_state))
             .replace('# EVENT_HELPER', inspect.getsource(event_records)))
    if (backend.profile.get('environment') != 'staging'
            or backend.policy.get('tenantPilot') != COHORT
            or candidate != packages.CANDIDATE_IMAGE or fallback != packages.BASELINE_IMAGE):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    if not isinstance(preview, dict):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    batch = preview.get('backupBatch', '')
    if not isinstance(batch, str) or not re.fullmatch(r'tenant-pilot-[a-z0-9_]{8}', batch):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    root = Path(backend.profile['backupRoot']) / batch
    primary = str(backend.profile['stagingGuildId'])
    rows = preview.get('tenantRestores')
    # retain() returns a tuple before the protected response is JSON encoded.
    # A resumed/owner-local receipt supplies a list. Both must match the seal.
    if (not isinstance(rows, (tuple, list)) or len(rows) != 2 or
            any(not isinstance(row, dict) for row in rows) or
            {str(row.get('guildId')) for row in rows} != set(COHORT['guildIds'])
            or primary != COHORT['guildIds'][0]):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    try:
        manifest = root / 'verified.json'
        if root.is_symlink() or manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 16384:
            raise ValueError('invalid seal')
        raw = manifest.read_bytes()
        seal = json.loads(raw)
        if (hashlib.sha256(raw).hexdigest() != preview.get('backupReceiptSha256')
                or seal.get('schemaVersion') != 1
                or seal.get('rollbackRehearsal') != 'ACTIVE_PILOT_PASS'
                or seal.get('tenants') != list(rows)):
            raise ValueError('seal mismatch')
    except (OSError, ValueError, AttributeError):
        raise Denied('PILOT_CHECKPOINT_REJECTED') from None
    runner = run or subprocess.run
    for row in rows:
        guild = str(row['guildId'])
        path = root / (guild + '.sqlite')
        expected = row.get('backupSha256', '')
        if (root.is_symlink() or path.is_symlink() or not path.is_file()
                or row.get('restore') != 'PASS'
                or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)
                or not 0 < path.stat().st_size <= (256 if guild == primary else 16) * 1024**2):
            raise Denied('PILOT_CHECKPOINT_REJECTED')
        for image, version, xp in ((candidate, packages.SKILL_VERSION, packages.PROGRESSION_VERSION),
                                   (fallback, packages.FALLBACK_VERSION, packages.FALLBACK_PROGRESSION_VERSION)):
            argv = ['docker', 'run', '--rm', '--interactive', '--pull', 'never',
                    '--network', 'none', '--read-only', '--no-healthcheck', '--log-driver', 'none',
                    '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                    '--user', '10001:10001', '--memory', '512m', '--cpus', '0.5',
                    '--pids-limit', '32', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=320m,mode=1777',
                    '--entrypoint', 'python', image, '-I', '-B', '-c', probe,
                    guild, primary, version, xp]
            try:
                with path.open('rb') as stream:
                    checksum = hashlib.sha256()
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        checksum.update(chunk)
                    if checksum.hexdigest() != expected:
                        raise Denied('PILOT_CHECKPOINT_REJECTED')
                    stream.seek(0)
                    result = runner(argv, stdin=stream, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=90, check=True)
                if len(result.stdout) > 1024:
                    raise ValueError('oversized response')
                proof = json.loads(result.stdout)
                if (proof != {'state': 'PASS', 'version': version, 'progressionVersion': xp,
                              'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}
                        or proof.get('eventStatePreserved') is not True
                        or proof.get('progressionStatePreserved') is not True
                        or proof.get('gatewayStarted') is not False or proof.get('schedulerStarted') is not False):
                    raise ValueError('restore proof mismatch')
            except (OSError, ValueError, subprocess.SubprocessError):
                raise Denied('OFFLINE_PROBE_FAILED') from None
    return restore_receipt(preview['backupReceiptSha256'])


def restore_receipt(digest):
    if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    return {'state': 'DUAL_TENANT_UPDATE2_RESTORE_PASS',
            'candidateImage': packages.CANDIDATE_IMAGE, 'fallbackImage': packages.BASELINE_IMAGE,
            'backupReceiptSha256': digest, 'tenantCount': 2,
            'candidateVersion': packages.SKILL_VERSION, 'fallbackVersion': packages.FALLBACK_VERSION,
            'candidateProgressionVersion': packages.PROGRESSION_VERSION,
            'fallbackProgressionVersion': packages.FALLBACK_PROGRESSION_VERSION,
            'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}


def verify_restore_rehearsal(prepared):
    preview = prepared.get('preview')
    proof = prepared.get('restoreStartupRehearsal')
    if (prepared.get('candidateImage') != packages.CANDIDATE_IMAGE
            or not isinstance(preview, dict) or not isinstance(proof, dict)
            or proof != restore_receipt(preview.get('backupReceiptSha256'))
            or type(proof.get('tenantCount')) is not int
            or proof.get('eventStatePreserved') is not True
            or proof.get('progressionStatePreserved') is not True
            or proof.get('gatewayStarted') is not False or proof.get('schedulerStarted') is not False):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
