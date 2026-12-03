"""Offline, owner-reviewed recovery of an interrupted Event Manager 0.1.2 effect.

Not a live management endpoint. The protected maintenance launcher must stop the
Host and hold the existing staging operation lock throughout this session. This
module additionally takes the Host's OS instance lock; claim age is never proof
of quiescence. Normal Skill management performs all subsequent reconciliation.
"""
from contextlib import contextmanager, closing
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

import discord

from database import db, tenants
from tools.backup_database import backup_database, verify
from tools.instance_lock import instance_lock
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime

STAGING_GUILD = 1567098041641738331
STAGING_BOT = 1567098530525351976
DATABASE = Path('/app/runtime/data/gamerhq.db')
OPERATION_LOCK = Path('/opt/gamerhq-staging/worker/operation.lock')
BACKUPS = Path('/app/backups')
SKILL = 'event-manager'
MAX_DOMAIN_ROWS = 5000
MAX_DOMAIN_BYTES = 8 * 1024 * 1024
VOICE_REVIEW_MARGIN = 600


class RecoveryRejected(ValueError):
    pass


class _TextOnlyPort:
    """Maintenance-only resource port: never permit a voice effect or another area."""
    def __init__(self, resources, key):
        self._resources, self._key = resources, key

    async def ensure_area(self, *, key, name, visibility, member_ids, chat_enabled, overview):
        if key != self._key or visibility != 'private':
            raise RecoveryRejected('RECOVERY_RESOURCE_SCOPE_REJECTED')
        return await self._resources.ensure_area(key=key, name=name, visibility=visibility,
            member_ids=member_ids, chat_enabled=chat_enabled, overview=overview)

    async def ensure_voice(self, **kwargs):
        raise RecoveryRejected('VOICE_EFFECT_REQUIRES_SEPARATE_REVIEW')

    async def retire_voice(self, **kwargs):
        raise RecoveryRejected('VOICE_EFFECT_REQUIRES_SEPARATE_REVIEW')

    async def health(self):
        return await self._resources.health()


class TextOnlyRecoveryRuntime(GamerHQSkillRuntime):
    """Dedicated offline runtime; never substitute this for the live Gateway.

    Construct and register the installed Skill using this class BEFORE invoking
    the existing management contract. Its registration captures this context
    factory; changing a live runtime's context after registration is not safe.
    """
    def __init__(self, bot, event_id):
        if not isinstance(event_id, str) or not re.fullmatch('[A-Za-z0-9-]{1,64}', event_id):
            raise RecoveryRejected('EVENT_ID_REJECTED')
        self.recovery_key = 'event:' + event_id
        super().__init__(bot)

    async def context(self, guild_id, skill_id):
        if guild_id != STAGING_GUILD or skill_id != SKILL or self._scheduler_task is not None:
            raise RecoveryRejected('RECOVERY_RESOURCE_SCOPE_REJECTED')
        context = await super().context(guild_id, skill_id)
        return replace(context, resources=_TextOnlyPort(context.resources, self.recovery_key))


def _check_voice_occurrence(occurrence, config, *, now, voice_lead):
    """Match 0.1.2 current_session's end-time predicate for scheduled rows.

    Expired scheduled rows are not candidates for ensure_voice. An active row,
    unknown schema, or any persisted voice binding still fails closed.
    """
    if occurrence.get('voice'):
        raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_BINDING')
    status, start = occurrence.get('status'), occurrence.get('startAt')
    if status not in ('active', 'scheduled', 'completed', 'cancelled') or type(start) is not int:
        raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_SHAPE')
    if status == 'active':
        raise RecoveryRejected('VOICE_EFFECT_ACTIVE_OCCURRENCE')
    if status == 'scheduled':
        snapshot = occurrence.get('configSnapshot', config)
        duration = snapshot.get('durationMinutes') if isinstance(snapshot, dict) else None
        if type(duration) is not int or not 1 <= duration <= 1440:
            raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_SHAPE')
        if start + duration * 60 > now and start <= now + voice_lead * 60 + VOICE_REVIEW_MARGIN:
            raise RecoveryRejected('VOICE_EFFECT_IMMINENT_OCCURRENCE')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def contents(path):
    """Logical, WAL-aware fingerprint, also used to verify the consistent backup."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        digest = hashlib.sha256()
        for line in conn.iterdump():
            digest.update(line.encode()); digest.update(b'\n')
        return digest.hexdigest()


@contextmanager
def maintenance(runtime, operation_lock):
    """Require the real POSIX deployment lock, plus exclusive Host process lock.

    operation_lock is the open descriptor held by the protected staging launcher,
    NOT a supplied boolean, lease timestamp, PID file or a separate lock name.
    Nothing here stops, restarts or activates a bot/controller.
    """
    import fcntl
    import stat
    expected = OPERATION_LOCK
    actual = os.fstat(operation_lock)
    named = expected.lstat()
    if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
            or stat.S_IMODE(named.st_mode) != 0o600 or named.st_uid != os.geteuid()
            or not os.path.samestat(actual, named)):
        raise RecoveryRejected('OPERATION_LOCK_REJECTED')
    # Never release the launcher's lock here. Reacquiring on its open file
    # description is harmless and rejects an independently held operation.
    fcntl.flock(operation_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    tenant = tenants.current()
    current = tenant.database if tenant else db.DB_PATH
    if (Path(current).resolve() != DATABASE or DATABASE.is_symlink()
            or not DATABASE.is_file() or (tenant and tenant.guild_id != STAGING_GUILD)):
        raise RecoveryRejected('STAGING_DATABASE_REQUIRED')
    guild = runtime.bot.get_guild(STAGING_GUILD)
    if (guild is None or guild.id != STAGING_GUILD or guild.me.id != STAGING_BOT
            or runtime.bot.user.id != STAGING_BOT or runtime._scheduler_task is not None):
        raise RecoveryRejected('STAGING_MAINTENANCE_REQUIRED')
    # Same lock used by bot.py, held across backup, CAS and awaited Discord work.
    # A still-active worker prevents entry even if every persisted lease expired.
    with instance_lock(DATABASE):
        session = _RecoverySession(runtime, guild, writable=True)
        try:
            yield session
        finally:
            session.active = False


class _RecoverySession:
    """Internal to maintenance(); not an authorization boundary for HTTP callers."""
    def __init__(self, runtime, guild, *, writable=False):
        self.runtime, self.guild = runtime, guild
        self.active = True
        self.writable = writable

    def _require(self):
        if not self.active or self.guild.id != STAGING_GUILD:
            raise RecoveryRejected('MAINTENANCE_SESSION_REQUIRED')
        tenants.require_guild(STAGING_GUILD)

    def _snapshot(self, event_id, conn):
        self._require()
        if not isinstance(event_id, str) or not re.fullmatch('[A-Za-z0-9-]{1,64}', event_id):
            raise RecoveryRejected('EVENT_ID_REJECTED')
        def value(key):
            row = conn.execute('SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?',
                               (STAGING_GUILD, SKILL, key)).fetchone()
            return json.loads(row[0]) if row else None
        event = value('event.v2:' + event_id)
        claim = value('effect.v1:' + event_id)
        key = 'event:' + event_id
        if (not event or event.get('id') != event_id or event.get('resourceKey') != key
                or event.get('status') != 'active' or event.get('config', {}).get('visibility') != 'private'
                or event['config'].get('chatEnabled') is not True):
            raise RecoveryRejected('EVENT_BINDING_REJECTED')
        # Voice configuration is not itself a live voice effect. Only an idle,
        # unbound case is eligible; Apply additionally requires a deny-voice port.
        voice_enabled = event['config'].get('voiceEnabled') is True
        now = int(time.time())
        voice_lead = event['config'].get('voiceOpenLeadMinutes')
        if voice_lead is None:
            voice_lead = event['config'].get('voiceLeadMinutes', 15)
        if voice_enabled and (type(voice_lead) is not int or not 0 <= voice_lead <= 120):
            raise RecoveryRejected('VOICE_EFFECT_LEAD_INVALID')
        row = conn.execute('SELECT kind,state_json,lease_until FROM skill_managed_resources '
                           'WHERE guild_id=? AND skill_id=? AND resource_key=?', (STAGING_GUILD, SKILL, key)).fetchone()
        if not row or row[0] != 'text':
            raise RecoveryRejected('RESOURCE_BINDING_REJECTED')
        state = json.loads(row[1])
        chat = event.get('chat') or {}
        if (str(state.get('channelId')) != chat.get('channelId')
                or str(state.get('messageId')) != chat.get('messageId') or chat.get('resourceKey') != key
                or not state.get('channelId') or not state.get('messageId') or not state.get('marker')
                or any(state.get(flag) for flag in ('creating', 'messagePending', 'retiring'))):
            raise RecoveryRejected('RESOURCE_BINDING_REJECTED')
        if row[2] > int(time.time()) or conn.execute('SELECT 1 FROM skill_jobs WHERE guild_id=? AND skill_id=? '
                'AND lease_until>?', (STAGING_GUILD, SKILL, int(time.time()))).fetchone():
            raise RecoveryRejected('ACTIVE_LEASE_REJECTED')
        policy_row = conn.execute('SELECT value FROM settings WHERE key=?',
                                  (f'skill_resources:{STAGING_GUILD}:{SKILL}',)).fetchone()
        policy = json.loads(policy_row[0]) if policy_row else {}
        mappings = conn.execute('SELECT resource_key FROM skill_managed_resources WHERE guild_id=? AND skill_id=? '
                "AND (json_extract(state_json,'$.channelId')=? OR json_extract(state_json,'$.messageId')=?)",
                (STAGING_GUILD, SKILL, state['channelId'], state['messageId'])).fetchall()
        if len(mappings) != 1 or mappings[0][0] != key or not policy.get('categoryId'):
            raise RecoveryRejected('AMBIGUOUS_RESOURCE_BINDING')
        if claim is not None and (set(claim) != {'token', 'startedAt'} or not isinstance(claim['token'], str)
                or type(claim['startedAt']) is not int or state.get('synchronizationPending') is not True):
            raise RecoveryRejected('CLAIM_SHAPE_REJECTED')
        # Bind this tenant's Skill domain, including roster/history/occurrences.
        # Stream within a hard budget: preview runs beside the real Host and
        # must not materialize an entire runtime database in container memory.
        domain = hashlib.sha256()
        size = 0
        with closing(conn.execute('SELECT * FROM skill_storage WHERE guild_id=? AND skill_id=? '
                'ORDER BY storage_key LIMIT ?', (STAGING_GUILD, SKILL, MAX_DOMAIN_ROWS + 1))) as rows:
            for count, storage_row in enumerate(rows, 1):
                encoded = json.dumps(tuple(storage_row), separators=(',', ':'), allow_nan=False).encode()
                size += len(encoded)
                if count > MAX_DOMAIN_ROWS or size > MAX_DOMAIN_BYTES:
                    raise RecoveryRejected('DOMAIN_PREVIEW_BUDGET_EXCEEDED')
                domain.update(encoded); domain.update(b'\n')
                if storage_row[2].startswith('occurrence.v2:' + event_id + ':'):
                    occurrence = json.loads(storage_row[3])
                    if occurrence.get('voice'):
                        raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_BINDING')
                    if voice_enabled:
                        _check_voice_occurrence(occurrence, event['config'], now=now, voice_lead=voice_lead)
        voice_rows = []
        if voice_enabled:
            prefix = 'voice:' + event_id + ':'
            for voice_row in conn.execute('SELECT resource_key,kind,state_json,lease_until FROM skill_managed_resources '
                    'WHERE guild_id=? AND skill_id=? AND substr(resource_key,1,?)=? ORDER BY resource_key LIMIT ?',
                    (STAGING_GUILD, SKILL, len(prefix), prefix, MAX_DOMAIN_ROWS + 1)):
                voice = json.loads(voice_row[2])
                if len(voice_rows) >= MAX_DOMAIN_ROWS or voice_row[1] != 'voice':
                    raise RecoveryRejected('VOICE_EFFECT_RESOURCE_SHAPE')
                if voice_row[3] > now:
                    raise RecoveryRejected('VOICE_EFFECT_RESOURCE_LEASED')
                if voice.get('channelId') or voice.get('messageId'):
                    raise RecoveryRejected('VOICE_EFFECT_RESOURCE_BOUND')
                if voice.get('reserved') is not False:
                    raise RecoveryRejected('VOICE_EFFECT_RESOURCE_RESERVED')
                if any(voice.get(flag) for flag in ('creating', 'messagePending', 'synchronizationPending', 'retiring')):
                    raise RecoveryRejected('VOICE_EFFECT_RESOURCE_PENDING')
                voice_rows.append(fingerprint(tuple(voice_row)))
        return {'event': event, 'claim': claim, 'resource': state, 'policy': policy, 'domain': domain.hexdigest(),
                'idleVoiceRows': voice_rows}

    async def _owned(self, snapshot):
        state, policy = snapshot['resource'], snapshot['policy']
        channels = await self.guild.fetch_channels()
        marked = [c for c in channels if isinstance(c, discord.TextChannel) and c.topic == state['marker']]
        if (len(marked) != 1 or marked[0].id != state['channelId'] or marked[0].guild.id != STAGING_GUILD
                or marked[0].category_id != int(policy['categoryId'])):
            raise RecoveryRejected('CHANNEL_OWNERSHIP_REJECTED')
        channel = marked[0]
        message = await channel.fetch_message(state['messageId'])
        if (message.id != state['messageId'] or message.channel.id != channel.id
                or message.author.id != STAGING_BOT):
            raise RecoveryRejected('MESSAGE_OWNERSHIP_REJECTED')
        # Existing adapter enforces the regular private ACL contract; recovery
        # itself neither changes overrides nor authorizes a public policy.
        return {'channelId': channel.id, 'messageId': message.id, 'categoryId': channel.category_id,
                'markerHash': fingerprint(state['marker'])}

    async def preview(self, event_id):
        self._require()
        def read():
            with db.connect() as conn:
                # read_only() reuses one connection; end our own snapshot so
                # the post-REST comparison can actually observe a new revision.
                if conn.in_transaction:
                    raise RecoveryRejected('INDEPENDENT_PREVIEW_SNAPSHOT_REQUIRED')
                conn.execute('BEGIN')
                try:
                    return self._snapshot(event_id, conn)
                finally:
                    conn.rollback()
        snapshot = read()
        ownership = await self._owned(snapshot)
        if read() != snapshot:
            raise RecoveryRejected('PREVIEW_CHANGED')
        if snapshot['claim'] is None:
            raise RecoveryRejected('NO_INTERRUPTED_CLAIM')
        return {'version': 1, 'guildId': STAGING_GUILD, 'eventId': event_id,
                'snapshotHash': fingerprint(snapshot), 'ownership': ownership,
                'expiresAt': int(time.time()) + 600, 'action': 'CLEAR_ONE_CLAIM_THEN_RECONCILE',
                'voiceScope': 'IDLE_UNBOUND_TEXT_ONLY' if snapshot['event']['config'].get('voiceEnabled') is True else 'DISABLED',
                'idleVoiceResourceCount': len(snapshot['idleVoiceRows'])}

    async def apply(self, plan, *, approval, backup):
        self._require()
        if not self.writable:
            raise RecoveryRejected('MAINTENANCE_SESSION_REQUIRED')
        if (approval != 'RECOVER STAGING EVENT ' + fingerprint(plan)
                or plan.get('guildId') != STAGING_GUILD or plan.get('version') != 1
                or plan.get('action') != 'CLEAR_ONE_CLAIM_THEN_RECONCILE'
                or not int(time.time()) <= plan.get('expiresAt', 0) <= int(time.time()) + 600):
            raise RecoveryRejected('OWNER_APPROVAL_REQUIRED')
        event_id = plan['eventId']
        receipt_key = f'event_recovery:{STAGING_GUILD}:' + fingerprint(plan)
        with db.connect() as conn:
            conn.execute('BEGIN')
            snapshot = self._snapshot(event_id, conn)
            prior = conn.execute('SELECT value FROM settings WHERE key=?', (receipt_key,)).fetchone()
        if snapshot['event']['config'].get('voiceEnabled') is True:
            if (type(self.runtime) is not TextOnlyRecoveryRuntime
                    or self.runtime.recovery_key != 'event:' + event_id
                    or self.runtime._scheduler_task is not None
                    or plan.get('voiceScope') != 'IDLE_UNBOUND_TEXT_ONLY'):
                raise RecoveryRejected('TEXT_ONLY_MAINTENANCE_RUNTIME_REQUIRED')
        if snapshot['claim'] is None and prior:
            # A retry cannot clear a new claim, create another backup or run a
            # second effect. A failed/incomplete reconcile stays explicit.
            return {'state': json.loads(prior[0])['state'], 'repeated': True}
        if fingerprint(snapshot) != plan['snapshotHash'] or await self._owned(snapshot) != plan['ownership']:
            raise RecoveryRejected('PREVIEW_CHANGED')
        backup = Path(backup)
        if backup.parent.resolve() != BACKUPS or backup.is_symlink():
            raise RecoveryRejected('BACKUP_PATH_REJECTED')
        before = contents(DATABASE)
        backup_database(backup, source=DATABASE)
        verify(backup)
        if contents(backup) != before or contents(DATABASE) != before:
            raise RecoveryRejected('BACKUP_CONTENT_REJECTED')
        # Backup data and the directory entry must reach storage before the CAS.
        with backup.open('r+b') as stream:
            os.fsync(stream.fileno())
        if os.name == 'posix':
            descriptor = os.open(backup.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if fingerprint(self._snapshot(event_id, conn)) != plan['snapshotHash']:
                raise RecoveryRejected('PREVIEW_CHANGED')
            changed = conn.execute('DELETE FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=? '
                'AND value_json=?', (STAGING_GUILD, SKILL, 'effect.v1:' + event_id,
                    conn.execute('SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?',
                        (STAGING_GUILD, SKILL, 'effect.v1:' + event_id)).fetchone()[0])).rowcount
            if changed != 1:
                raise RecoveryRejected('CLAIM_CHANGED')
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?)',
                         (receipt_key, json.dumps({'state': 'RECONCILIATION_REQUIRED', 'backupHash': before})))
        # Do not touch synchronizationPending. Do not retry every event, reset
        # scheduler failures or change public authorization. Use the existing API.
        try:
            await self.runtime.call_management(guild_id=STAGING_GUILD, skill_id=SKILL,
                contract_id='event-manager.reconcile.v1', payload={'eventId': event_id}, actor_id=self.guild.owner_id)
            with db.connect() as conn:
                after = self._snapshot(event_id, conn)
            if after['claim'] is not None or after['resource'].get('synchronizationPending'):
                raise RecoveryRejected('RECONCILIATION_STILL_PENDING')
            status = await self.runtime.status(guild_id=STAGING_GUILD, skill_id=SKILL)
            state = 'RECONCILED' if status.health == 'PASS' else 'RECONCILED_OTHER_HEALTH_BLOCKERS'
        except Exception:
            # Interrupted or failed regular reconciliation remains discoverable;
            # never fabricate health or restore an obsolete claim over new work.
            raise RecoveryRejected('CLAIM_RESOLVED_RECONCILIATION_REQUIRED') from None
        with db.connect() as conn:
            conn.execute('UPDATE settings SET value=? WHERE key=?',
                         (json.dumps({'state': state, 'backupHash': before}), receipt_key))
        return {'state': state, 'repeated': False}
