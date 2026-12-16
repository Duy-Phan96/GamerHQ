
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
def retained_state(path, guild, *, require_event_manager=True):
    """Private comparison only; return no participant/configuration values publicly."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise Denied('RECOVERY_REQUIRES_OWNER')
        authority = conn.execute("SELECT * FROM skill_domain_authority WHERE guild_id=? AND domain='event-manager'", (guild,)).fetchall()
        installed = conn.execute("SELECT installed,configured,enabled,version FROM skill_guild_state WHERE guild_id=? AND skill_id='event-manager'", (guild,)).fetchone()
        if require_event_manager and (len(authority) != 1 or authority[0][2] != 'event-manager' or not installed or installed[0] != 1):
            raise Denied('RECOVERY_REQUIRES_OWNER')
        # The persisted version belongs to the guild lifecycle row. Retain it
        # verbatim; the approved package version is verified against the Host API.
        rows = {}
        for key, raw in conn.execute("SELECT storage_key,value_json FROM skill_storage WHERE guild_id=? AND skill_id='event-manager'", (guild,)):
            value = json.loads(raw)
            if key.startswith('event.v2:'):
                value = {k: v for k, v in value.items() if k != 'revision'}
            elif key.startswith('occurrence.v2:'):
                # Status/revision can naturally advance at startup; preserve
                # all membership, attendance, configuration and identity fields.
                value = {k: v for k, v in value.items() if k not in ('revision', 'status', 'voice')}
            rows[key] = value
        mappings = {}
        for key, kind, raw in conn.execute("SELECT resource_key,kind,state_json FROM skill_managed_resources "
                "WHERE guild_id=? AND skill_id='event-manager'", (guild,)):
            value = json.loads(raw)
            mappings[key] = {'kind': kind, **{field: value[field] for field in ('channelId', 'messageId', 'marker')
                                              if value.get(field) is not None}}
        settings = dict(conn.execute(
            "SELECT key,value FROM settings WHERE key GLOB 'managed_channel:*' "
            "OR key GLOB 'managed_category:*' OR key GLOB 'skill_resources:*'"))
        roles = set(conn.execute("SELECT * FROM managed_roles"))
        games = set(conn.execute("SELECT id,role_id,channel_id,chat_channel_id,memes_channel_id,"
                                 "clips_channel_id,lfg_channel_id,create_voice_channel_id FROM games"))
        return {'authority': authority, 'installed': installed, 'rows': rows, 'mappings': mappings,
                'settings': settings, 'roles': roles, 'games': games}


def require_retained(before, after):
    if (before['authority'] != after['authority'] or before['installed'] != after['installed']
            or any(after['rows'].get(k) != v for k, v in before['rows'].items())
            or any(after['settings'].get(k) != v for k, v in before['settings'].items())
            or not before['roles'] <= after['roles'] or not before['games'] <= after['games']
            or any(after['mappings'].get(key, {}).get(field) != value
                   for key, mapping in before['mappings'].items() for field, value in mapping.items())):
        raise Denied('RECOVERY_REQUIRES_OWNER')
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

values = json.loads(sys.stdin.buffer.readline())
guild = primary = int(values['GUILD_ID'])
assert guild > 0
version, xp_version = sys.argv[1:3]
with tempfile.TemporaryDirectory(dir='/tmp', prefix='rc33-restore-') as scratch:
    root = Path(scratch)
    path = root / (str(guild) + '.sqlite')
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as output:
        shutil.copyfileobj(sys.stdin.buffer, output, length=1024*1024)
    from tools.production_preflight import check
    from tools.production_reviewed_update import inventory, configured
    errors, _ = check(values, db_path=path, backup_dir=root)
    assert not errors, 'OFFLINE_CONFIG_SCHEMA_REHEARSAL_FAILED'
    assert all(key in inventory()['entries'] for key in configured(values))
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
            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
                xp = conn.execute("SELECT guild_id,skill_id,installed,configured,enabled FROM skill_guild_state WHERE guild_id=? AND skill_id='progression'", (guild,)).fetchone()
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
