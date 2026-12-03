"""Synthetic offline recovery acceptance using the installed Skill contract."""
import asyncio
import copy
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from database import db, tenants
from hosts.gamerhq import event_recovery as recovery
from hosts.gamerhq.skill_host import CapabilityPermissions, GamerHQSkillStorage
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from test_skill_managed_resources import fixture as resources, spec
from tools.instance_lock import instance_lock
from skill_runtime.contracts.errors import InvalidHostOperationError
from hosts.gamerhq.skill_scheduler import resource_failure_code as failure_code


def test_sanitized_scheduler_reason_never_copies_arbitrary_exception_text():
    assert failure_code(InvalidHostOperationError('Host policy does not permit public Skill areas.')) == \
        'InvalidHostOperationError:resource_public_policy_denied'
    for text in ('secret invite-code abc', 'Host policy does not permit public Skill areas. token=private'):
        assert failure_code(InvalidHostOperationError(text)) == 'InvalidHostOperationError'
    assert failure_code(ValueError('Host policy does not permit public Skill areas.')) == 'ValueError'


def test_host_scheduler_persists_reason_without_host_rules_in_portable_engine():
    from hosts.gamerhq.skill_scheduler import GamerHQSchedulerEngine
    from skill_runtime.runtime.scheduler import SchedulerEngine
    from skill_runtime.runtime.registry import SkillRegistry
    from skill_runtime.contracts.schedule import IntervalSchedule
    from test_skill_scheduler import FakeSkill, FakeStore
    async def scenario():
        for cls, expected in ((SchedulerEngine, 'InvalidHostOperationError'),
                              (GamerHQSchedulerEngine, 'InvalidHostOperationError:resource_public_policy_denied')):
            registry = SkillRegistry(); registry.register(FakeSkill())
            store = FakeStore(); engine = cls(registry, store)
            async def fail(job):
                raise InvalidHostOperationError('Host policy does not permit public Skill areas.')
            engine.register_handler(skill_id='scheduler-skill', handler_id='post.execute.v1', handler=fail)
            await engine.upsert_job(guild_id=1, skill_id='scheduler-skill', key='post:1',
                handler_id='post.execute.v1', schedule=IntervalSchedule(60), payload={}, now=100)
            report = await engine.run_due(now=160)
            assert report.failed == 1 and store.failures[-1][1] == expected
    asyncio.run(scenario())


def test_worker_lock_is_not_replaceable_by_an_expired_claim(tmp_path):
    path = tmp_path / 'host.db'
    with instance_lock(path):
        with pytest.raises(RuntimeError, match='Another GamerHQ process'):
            with instance_lock(path):
                pytest.fail('active worker admitted')


@pytest.fixture
def prepared(resources, tmp_path, monkeypatch, request):
    installed = getattr(request, 'param', False)
    if installed:
        pytest.importorskip('gamerhq_skill_event_manager')
        import importlib.metadata
        if importlib.metadata.version('gamerhq-skill-event-manager') != '0.1.2':
            pytest.skip('Recovery qualification requires the exact installed 0.1.2 artifact')
    monkeypatch.setattr(recovery, 'STAGING_GUILD', 1)
    monkeypatch.setattr(recovery, 'STAGING_BOT', 999)
    monkeypatch.setattr(recovery, 'DATABASE', db.DB_PATH)
    monkeypatch.setattr(recovery, 'BACKUPS', tmp_path)
    guild = resources.guild
    guild.owner_id = 50
    bot = SimpleNamespace(user=guild.me, guilds=[guild], get_guild=lambda i: guild if i == 1 else None)
    runtime = GamerHQSkillRuntime(bot)
    if installed:
        load_external_skill_packages(runtime, ('event-manager',))
    else:
        async def reconcile(**kwargs):
            assert kwargs == dict(guild_id=1, skill_id='event-manager', contract_id='event-manager.reconcile.v1',
                                  payload={'eventId': 'raid'}, actor_id=50)
            await resources.adapter().ensure_area(**spec())
        async def status(**kwargs):
            return SimpleNamespace(health=(await resources.adapter().health())['state'])
        runtime.call_management = reconcile
        runtime.status = status
    async def setup():
        db.set_setting('skill_resources:1:event-manager', json.dumps({'categoryId': 10, 'allowPublic': False}))
        if installed:
            await runtime.register_all()
            await runtime.install_skill(guild_id=1, skill_id='event-manager')
        async def call(op, payload):
            return await runtime.call_management(guild_id=1, skill_id='event-manager',
                contract_id=f'event-manager.{op}.v1', payload=payload, actor_id=50)
        if installed:
            draft = (await call('describe', {}))['defaultDraft']
            draft.update(name='Synthetic raid', kind='recurring', weekdays=[0, 2, 4], visibility='private',
                         members='50', voiceEnabled=False, requestId='raid')
            event = (await call('create', draft))['event']
            await runtime.enable_skill(guild_id=1, skill_id='event-manager')
            await call('reconcile', {'eventId': event['id']})
        else:
            chat = await resources.adapter().ensure_area(**spec())
            with db.connect() as conn:
                event = {'id': 'raid', 'resourceKey': 'event:raid', 'chat': chat, 'status': 'active',
                         'config': {'visibility': 'private', 'chatEnabled': True, 'voiceEnabled': False},
                         'members': ['50'], 'revision': 3}
                for key, value in [('event.v2:raid', event), ('change.v2:raid:1', {'preserved': True}),
                                   ('occurrence.v2:raid:1', {'participants': ['50']}), ('roster.v2:raid', ['50'])]:
                    conn.execute('INSERT INTO skill_storage VALUES(?,?,?,?,?)', (1, 'event-manager', key, json.dumps(value), 1))
        resources.messages[0].channel = resources.channels[0]
        storage = GamerHQSkillStorage(guild_id=1, skill_id='event-manager',
            permissions=CapabilityPermissions(('storage.skill', 'storage.atomic')))
        await storage.set('effect.v1:raid', {'token': 'interrupted-worker', 'startedAt': 1})
        with db.connect() as conn:
            row = conn.execute('SELECT state_json FROM skill_managed_resources WHERE resource_key=?', ('event:raid',)).fetchone()
            state = json.loads(row[0]); state['synchronizationPending'] = True
            conn.execute('UPDATE skill_managed_resources SET state_json=? WHERE resource_key=?',
                         (json.dumps(state), 'event:raid'))
        # A second guild's unrelated state must remain byte-for-byte identical.
        with db.connect() as conn:
            conn.execute('INSERT INTO skill_storage VALUES(?,?,?,?,?)', (2, 'event-manager', 'effect.v1:other',
                         '{"token":"other","startedAt":1}', 1))
        return storage
    storage = asyncio.run(setup())
    yield SimpleNamespace(runtime=runtime, session=recovery._RecoverySession(runtime, guild, writable=True), storage=storage,
                          resources=resources, backup=tmp_path / 'recovery.db', guild=guild)
    asyncio.run(runtime.close())


def domain():
    with db.connect() as conn:
        return [tuple(row) for row in conn.execute('SELECT * FROM skill_storage ORDER BY guild_id,skill_id,storage_key')]


@pytest.mark.parametrize('prepared', [False, True], indirect=True, ids=['host-contract', 'installed-0.1.2'])
def test_interrupted_claim_recovers_same_private_resource_and_health_idempotently(prepared):
    async def scenario():
        p = prepared
        before = domain()
        overrides = copy.deepcopy(p.resources.channels[0].test_overrides)
        plan = await p.session.preview('raid')
        assert domain() == before  # preview does not change any domain record
        approval = 'RECOVER STAGING EVENT ' + recovery.fingerprint(plan)
        result = await p.session.apply(plan, approval=approval, backup=p.backup)
        assert result == {'state': 'RECONCILED', 'repeated': False}
        assert await p.storage.get('effect.v1:raid') is None
        assert (await p.runtime.status(guild_id=1, skill_id='event-manager')).health == 'PASS'
        assert len(p.resources.channels) == len(p.resources.messages) == 1
        assert p.resources.channels[0].test_overrides == overrides
        expected = [row for row in before if row[2] != 'effect.v1:raid']
        actual = domain()
        assert [row[:4] for row in actual] == [row[:4] for row in expected]
        for old, new in zip(expected, actual):
            if old[:3] == (1, 'event-manager', 'event.v2:raid'):
                # The normal Skill API writes the same event/chat payload with
                # a fresh storage timestamp; all domain content is retained.
                assert new[4] >= old[4]
            else:
                assert new == old
        backup_hash = recovery.contents(p.backup)
        assert await p.session.apply(plan, approval=approval, backup=p.backup) == {'state': 'RECONCILED', 'repeated': True}
        assert recovery.contents(p.backup) == backup_hash
        assert p.guild.create_text_channel.await_count == 1
    asyncio.run(scenario())


@pytest.mark.parametrize('which', ['channel', 'message', 'parent', 'duplicate'])
def test_ownership_change_prevents_recovery(prepared, which):
    async def scenario():
        p = prepared
        plan = await p.session.preview('raid')
        before = domain()
        if which == 'channel':
            p.resources.channels[0].topic = 'someone-else'
        elif which == 'message':
            p.resources.messages[0].author = SimpleNamespace(id=123)
        elif which == 'parent':
            p.resources.channels[0].category_id = 30
        else:
            p.guild.fetch_channels = AsyncMock(return_value=[*p.resources.channels, *p.resources.channels])
        with pytest.raises(recovery.RecoveryRejected, match='OWNERSHIP_REJECTED'):
            await p.session.apply(plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan), backup=p.backup)
        assert domain() == before and not p.backup.exists()
    asyncio.run(scenario())


@pytest.mark.parametrize('change', ['event', 'claim', 'lease', 'approval', 'expired', 'production', 'cross-guild'])
def test_changed_state_and_missing_authorization_fail_closed(prepared, change):
    async def scenario():
        p = prepared
        plan = await p.session.preview('raid')
        if change in ('event', 'claim'):
            key = 'event.v2:raid' if change == 'event' else 'effect.v1:raid'
            value = await p.storage.get(key)
            value['revision' if change == 'event' else 'token'] = 999
            await p.storage.set(key, value)
        elif change == 'lease':
            with db.connect() as conn:
                conn.execute('UPDATE skill_managed_resources SET lease_until=9999999999')
        elif change == 'expired':
            plan['expiresAt'] = 0
        elif change == 'production':
            plan['guildId'] = 2
        before = domain()
        approval = 'wrong' if change == 'approval' else 'RECOVER STAGING EVENT ' + recovery.fingerprint(plan)
        with pytest.raises((recovery.RecoveryRejected, PermissionError)):
            if change == 'cross-guild':
                with tenants._bind(tenants.GuildTenant(2, db.DB_PATH)):
                    await p.session.apply(plan, approval=approval, backup=p.backup)
            else:
                await p.session.apply(plan, approval=approval, backup=p.backup)
        assert domain() == before and not p.backup.exists()
    asyncio.run(scenario())


@pytest.mark.parametrize('prepared', [False, True], indirect=True, ids=['host-contract', 'installed-0.1.2'])
def test_failed_regular_reconcile_keeps_pending_and_durable_failure(prepared):
    async def scenario():
        p = prepared
        plan = await p.session.preview('raid')
        p.resources.channels[0].edit.side_effect = RuntimeError('private content must not escape')
        approval = 'RECOVER STAGING EVENT ' + recovery.fingerprint(plan)
        with pytest.raises(recovery.RecoveryRejected, match='CLAIM_RESOLVED_RECONCILIATION_REQUIRED'):
            await p.session.apply(plan, approval=approval, backup=p.backup)
        assert await p.storage.get('effect.v1:raid') is None
        assert (await p.runtime.status(guild_id=1, skill_id='event-manager')).health != 'PASS'
        assert (await p.resources.adapter().health())['state'] == 'DEGRADED'
        result = await p.session.apply(plan, approval=approval, backup=p.backup)
        assert result == {'state': 'RECONCILIATION_REQUIRED', 'repeated': True}
    asyncio.run(scenario())


def test_unverified_backup_never_clears_claim(prepared):
    async def scenario():
        p = prepared
        plan = await p.session.preview('raid')
        before = domain()
        with patch.object(recovery, 'contents', side_effect=['original', 'corrupt']):
            with pytest.raises(recovery.RecoveryRejected, match='BACKUP_CONTENT_REJECTED'):
                await p.session.apply(plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan), backup=p.backup)
        assert domain() == before
    asyncio.run(scenario())


def test_closed_session_cannot_apply_even_with_approval(prepared):
    async def scenario():
        plan = await prepared.session.preview('raid')
        prepared.session.active = False
        with pytest.raises(recovery.RecoveryRejected, match='MAINTENANCE_SESSION_REQUIRED'):
            await prepared.session.apply(plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan), backup=prepared.backup)
    asyncio.run(scenario())


def test_preview_only_session_cannot_apply(prepared):
    async def scenario():
        session = recovery._RecoverySession(prepared.runtime, prepared.guild)
        plan = await session.preview('raid')
        with pytest.raises(recovery.RecoveryRejected, match='MAINTENANCE_SESSION_REQUIRED'):
            await session.apply(plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan), backup=prepared.backup)
    asyncio.run(scenario())


@pytest.mark.parametrize('limit', ['MAX_DOMAIN_ROWS', 'MAX_DOMAIN_BYTES'])
def test_live_preview_domain_scan_is_bounded(prepared, monkeypatch, limit):
    monkeypatch.setattr(recovery, limit, 1)
    before = domain()
    with pytest.raises(recovery.RecoveryRejected, match='DOMAIN_PREVIEW_BUDGET_EXCEEDED'):
        asyncio.run(prepared.session.preview('raid'))
    assert domain() == before and not prepared.backup.exists()


@pytest.mark.skipif(os.name != 'posix', reason='real protected deployment lock is POSIX-only')
def test_maintenance_rejects_live_worker_and_closes_session(prepared, tmp_path, monkeypatch):
    lock_path = tmp_path / 'operation.lock'
    lock_path.touch(mode=0o600)
    monkeypatch.setattr(recovery, 'OPERATION_LOCK', lock_path)
    with lock_path.open('rb') as operation:
        with instance_lock(db.DB_PATH):
            with pytest.raises(RuntimeError, match='Another GamerHQ process'):
                with recovery.maintenance(prepared.runtime, operation.fileno()):
                    pytest.fail('active worker admitted despite old claim')
        with recovery.maintenance(prepared.runtime, operation.fileno()) as session:
            assert session.active and session.writable
        assert not session.active

def seed_idle_voice_case(prepared):
    event = asyncio.run(prepared.storage.get('event.v2:raid'))
    event['config'].update(voiceEnabled=True, voiceLeadMinutes=15, durationMinutes=120)
    asyncio.run(prepared.storage.set('event.v2:raid', event))
    asyncio.run(prepared.storage.set('occurrence.v2:raid:1',
        {'status': 'scheduled', 'startAt': int(time.time()) + 86400, 'participants': ['50']}))
    with db.connect() as conn:
        for index in range(2):
            conn.execute('INSERT INTO skill_managed_resources VALUES(?,?,?,?,?,?,?)',
                (1, 'event-manager', f'voice:raid:{index}', 'voice',
                 json.dumps({'reserved': False}), '', 0))


def test_idle_voice_enabled_preview_preserves_config_and_requires_guarded_runtime(prepared):
    seed_idle_voice_case(prepared)
    before = domain()
    async def scenario():
        plan = await prepared.session.preview('raid')
        assert plan['voiceScope'] == 'IDLE_UNBOUND_TEXT_ONLY'
        assert plan['idleVoiceResourceCount'] == 2
        with pytest.raises(recovery.RecoveryRejected, match='TEXT_ONLY_MAINTENANCE_RUNTIME_REQUIRED'):
            await prepared.session.apply(plan, approval='RECOVER STAGING EVENT ' + recovery.fingerprint(plan),
                                         backup=prepared.backup)
    asyncio.run(scenario())
    assert domain() == before and not prepared.backup.exists()


@pytest.mark.parametrize('hazard', ['bound', 'reserved', 'pending', 'leased', 'active', 'imminent', 'occurrence-binding'])
def test_voice_scope_fails_closed_before_plan(prepared, hazard):
    seed_idle_voice_case(prepared)
    if hazard in ('active', 'imminent', 'occurrence-binding'):
        row = asyncio.run(prepared.storage.get('occurrence.v2:raid:1'))
        if hazard == 'active':
            row['status'] = 'active'
        elif hazard == 'imminent':
            row['startAt'] = int(time.time()) + 60
        else:
            row['voice'] = {'channelId': '123'}
        asyncio.run(prepared.storage.set('occurrence.v2:raid:1', row))
    else:
        state = {'reserved': hazard == 'reserved'}
        if hazard == 'bound':
            state['channelId'] = 123
        if hazard == 'pending':
            state['synchronizationPending'] = True
        with db.connect() as conn:
            conn.execute("UPDATE skill_managed_resources SET state_json=?,lease_until=? WHERE resource_key='voice:raid:0'",
                         (json.dumps(state), int(time.time()) + 1000 if hazard == 'leased' else 0))
    expected = {
        'bound': 'RESOURCE_BOUND', 'reserved': 'RESOURCE_RESERVED', 'pending': 'RESOURCE_PENDING',
        'leased': 'RESOURCE_LEASED', 'active': 'ACTIVE_OCCURRENCE', 'imminent': 'IMMINENT_OCCURRENCE',
        'occurrence-binding': 'OCCURRENCE_BINDING',
    }[hazard]
    with pytest.raises(recovery.RecoveryRejected, match='VOICE_EFFECT_' + expected):
        asyncio.run(prepared.session.preview('raid'))


def test_recovery_resource_port_never_delegates_voice_or_unrelated_area():
    underlying = SimpleNamespace(ensure_area=AsyncMock(), ensure_voice=AsyncMock(),
                                 retire_voice=AsyncMock(), health=AsyncMock())
    port = recovery._TextOnlyPort(underlying, 'event:raid')
    async def scenario():
        with pytest.raises(recovery.RecoveryRejected, match='VOICE_EFFECT'):
            await port.ensure_voice(key='voice:raid:1', name='raid', member_ids=())
        with pytest.raises(recovery.RecoveryRejected, match='VOICE_EFFECT'):
            await port.retire_voice(key='voice:raid:1')
        args = dict(name='raid', member_ids=(), chat_enabled=True, overview='raid')
        for key, visibility in [('event:other', 'private'), ('event:raid', 'public')]:
            with pytest.raises(recovery.RecoveryRejected, match='RECOVERY_RESOURCE_SCOPE_REJECTED'):
                await port.ensure_area(key=key, visibility=visibility, **args)
        await port.ensure_area(key='event:raid', visibility='private', **args)
    asyncio.run(scenario())
    underlying.ensure_voice.assert_not_awaited()
    underlying.retire_voice.assert_not_awaited()
    underlying.ensure_area.assert_awaited_once()

@pytest.mark.parametrize('age,duration,expected', [
    (7200, 60, None),               # ended long ago, still scheduled
    (3600, 60, None),               # exact end boundary
    (3600, 120, 'IMMINENT_OCCURRENCE'),  # started but not ended
    (0, 120, 'IMMINENT_OCCURRENCE'),
    (-1500, 120, 'IMMINENT_OCCURRENCE'), # 15 minute lead + 10 minute margin
    (-1501, 120, None),
    (7200, None, 'OCCURRENCE_SHAPE'),
])
def test_voice_occurrence_uses_installed_skill_end_time(age, duration, expected):
    now = 100000
    row = {'status': 'scheduled', 'startAt': now - age,
           'configSnapshot': {'durationMinutes': duration}, 'voice': None}
    config = {'durationMinutes': 120}
    if expected is None:
        recovery._check_voice_occurrence(row, config, now=now, voice_lead=15)
    else:
        with pytest.raises(recovery.RecoveryRejected, match='VOICE_EFFECT_' + expected):
            recovery._check_voice_occurrence(row, config, now=now, voice_lead=15)


def test_expired_scheduled_occurrence_does_not_block_idle_voice_preview(prepared):
    seed_idle_voice_case(prepared)
    row = {'status': 'scheduled', 'startAt': int(time.time()) - 86400,
           'configSnapshot': {'durationMinutes': 120}, 'voice': None}
    asyncio.run(prepared.storage.set('occurrence.v2:raid:expired', row))
    plan = asyncio.run(prepared.session.preview('raid'))
    assert plan['voiceScope'] == 'IDLE_UNBOUND_TEXT_ONLY'
    assert asyncio.run(prepared.storage.get('occurrence.v2:raid:expired')) == row
