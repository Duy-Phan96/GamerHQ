import json
import os
import sqlite3
import threading
import time
from contextvars import ContextVar
from contextlib import contextmanager
from collections.abc import Iterable

from config import DB_PATH, SEED_PATH
from database import tenants

SCHEMA_VERSION = 1  # 0 is the historical additive-migration schema.
tenant_scope_required = False
_read_only = ContextVar('database_read_only', default=False)
_read_session = ContextVar('database_read_session', default=None)


def in_read_only_scope():
    return _read_only.get()


def current_path():
    tenant = tenants.current()
    if tenant is None and tenant_scope_required:
        raise PermissionError("Tenant storage requires a verified guild scope.")
    return tenant.database if tenant else DB_PATH


@contextmanager
def read_only():
    if _read_only.get():
        yield
        return
    token = _read_only.set(True)
    session = {'connection': None, 'settings': {}}
    session_token = _read_session.set(session)
    try:
        yield
    finally:
        if session['connection'] is not None: session['connection'].close()
        _read_session.reset(session_token)
        _read_only.reset(token)


SCHEMA = """
CREATE TABLE IF NOT EXISTS curated_deals (
    id TEXT PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    created_by INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    data_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'reserved',
    discord_message_id INTEGER
);
CREATE TABLE IF NOT EXISTS twitch_connections (
    guild_id INTEGER NOT NULL,
    discord_user_id INTEGER NOT NULL,
    twitch_user_id TEXT NOT NULL UNIQUE,
    twitch_login TEXT NOT NULL,
    twitch_display_name TEXT NOT NULL,
    connected_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    notifications_enabled INTEGER NOT NULL DEFAULT 1,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    is_live INTEGER NOT NULL DEFAULT 0,
    last_live_started_at TEXT,
    subscription_ids TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (guild_id, discord_user_id)
);
CREATE TABLE IF NOT EXISTS twitch_live_deliveries (
    twitch_user_id TEXT NOT NULL,
    stream_session_id TEXT NOT NULL,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'reserved',
    discord_notification_message_id INTEGER,
    PRIMARY KEY (twitch_user_id, stream_session_id)
);

CREATE TABLE IF NOT EXISTS processed_affiliate_deals (
    source_message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    gocdkeys_url TEXT NOT NULL,
    processed_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'reserved',
    response_message_id INTEGER
);

CREATE TABLE IF NOT EXISTS managed_message_content (
    setting_key TEXT PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    state_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS managed_message_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    setting_key TEXT NOT NULL,
    content_changed INTEGER NOT NULL,
    buttons_changed INTEGER NOT NULL,
    before_hash TEXT NOT NULL,
    after_hash TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_type TEXT NOT NULL DEFAULT 'GENERAL_SUPPORT',
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER UNIQUE,
    opening_message_id INTEGER,
    creator_discord_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Other',
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN','IN_PROGRESS','WAITING_FOR_USER','CLOSED')),
    assigned_staff_id INTEGER,
    creator_left INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS ticket_owner_status ON support_tickets(guild_id,creator_discord_id,status);
CREATE TABLE IF NOT EXISTS ticket_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    actor_id INTEGER,
    action TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    author_discord_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'NEW',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    staff_channel_id INTEGER NOT NULL,
    staff_message_id INTEGER UNIQUE
);
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    emoji TEXT NOT NULL DEFAULT '🎮',
    display_group TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 0,
    selectable INTEGER NOT NULL DEFAULT 0,
    area_enabled INTEGER NOT NULL DEFAULT 0,
    area_has_lfg INTEGER NOT NULL DEFAULT 1,
    role_id INTEGER,
    channel_id INTEGER,
    category_id INTEGER,
    chat_channel_id INTEGER,
    memes_channel_id INTEGER,
    clips_channel_id INTEGER,
    lfg_channel_id INTEGER,
    create_voice_channel_id INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS skill_guild_state (
    guild_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    installed INTEGER NOT NULL DEFAULT 0 CHECK(installed IN (0,1)),
    configured INTEGER NOT NULL DEFAULT 0 CHECK(configured IN (0,1)),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    version TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, skill_id)
);
CREATE INDEX IF NOT EXISTS skill_guild_state_enabled
ON skill_guild_state(guild_id, enabled, skill_id);

CREATE TABLE IF NOT EXISTS skill_storage (
    guild_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, skill_id, storage_key)
);

CREATE TABLE IF NOT EXISTS skill_secrets (
    guild_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    secret_key TEXT NOT NULL,
    value_encrypted TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, skill_id, secret_key)
);

CREATE TABLE IF NOT EXISTS skill_managed_resources (
    guild_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    state_json TEXT NOT NULL,
    lease_token TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(guild_id,skill_id,resource_key)
);
CREATE TABLE IF NOT EXISTS skill_domain_authority (
    guild_id INTEGER NOT NULL,
    domain TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    target_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(guild_id,domain)
);
CREATE TABLE IF NOT EXISTS skill_deployments (
    id TEXT PRIMARY KEY,
    skill_id TEXT NOT NULL,
    version TEXT NOT NULL,
    state TEXT NOT NULL,
    image TEXT,
    previous_image TEXT,
    evidence_json TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS skill_deployments_single_application
ON skill_deployments(state) WHERE state='APPLYING';

CREATE TABLE IF NOT EXISTS skill_jobs (
    guild_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    job_key TEXT NOT NULL,
    handler_id TEXT NOT NULL,
    schedule_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    next_run_at INTEGER,
    last_run_at INTEGER,
    failure_count INTEGER NOT NULL DEFAULT 0,
    revision INTEGER NOT NULL DEFAULT 1,
    last_error_code TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, skill_id, job_key)
);
CREATE INDEX IF NOT EXISTS skill_jobs_due
ON skill_jobs(enabled, next_run_at, lease_until);

CREATE TABLE IF NOT EXISTS game_channel_candidates (
    guild_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    threshold_reached_at INTEGER NOT NULL,
    log_message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'PENDING',
    PRIMARY KEY (guild_id, game_id)
);
CREATE TABLE IF NOT EXISTS game_legacy_hints (
    game_id INTEGER PRIMARY KEY,
    resources_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS structure_change_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    resource_type TEXT NOT NULL,
    logical_key TEXT NOT NULL,
    resource_id INTEGER,
    actor_id INTEGER,
    action TEXT NOT NULL,
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    reversible INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'APPLIED',
    created_at INTEGER NOT NULL,
    undone_at INTEGER,
    undone_by INTEGER
);
CREATE INDEX IF NOT EXISTS structure_change_log_guild_created
ON structure_change_log(guild_id, created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS deleted_games (
    name_key TEXT PRIMARY KEY,
    deleted_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS temp_voice_channels (
    channel_id INTEGER PRIMARY KEY,
    host_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS managed_roles (
    role_id INTEGER PRIMARY KEY,
    role_kind TEXT NOT NULL,
    role_key TEXT NOT NULL,
    role_group TEXT,
    UNIQUE(role_kind, role_key)
);

CREATE TABLE IF NOT EXISTS lfg_event_series (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    host_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    timezone_name TEXT NOT NULL,
    frequency TEXT NOT NULL CHECK(frequency IN ('daily','weekly','weekdays')),
    weekdays_json TEXT NOT NULL DEFAULT '[]',
    first_start_at INTEGER NOT NULL,
    occurrence_limit INTEGER,
    until_at INTEGER,
    max_players INTEGER NOT NULL,
    invite_lead_minutes INTEGER NOT NULL DEFAULT 15,
    duration_minutes INTEGER NOT NULL DEFAULT 120,
    visibility TEXT NOT NULL DEFAULT 'public',
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','cancelled','completed')),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS lfg_event_series_owner
ON lfg_event_series(guild_id, host_id, status);

CREATE TABLE IF NOT EXISTS lfg_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    host_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    start_at INTEGER NOT NULL,
    max_players INTEGER NOT NULL,
    invite_lead_minutes INTEGER NOT NULL DEFAULT 15,
    duration_minutes INTEGER NOT NULL DEFAULT 120,
    channel_id INTEGER,
    message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'scheduled',
    voice_channel_id INTEGER,
    voice_invite_sent INTEGER NOT NULL DEFAULT 0,
    visibility TEXT NOT NULL DEFAULT 'public',
    private_channel_id INTEGER,
    share_token TEXT,
    share_enabled INTEGER NOT NULL DEFAULT 1,
    series_id INTEGER,
    occurrence_index INTEGER
);

CREATE TABLE IF NOT EXISTS lfg_event_members (
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY(event_id, user_id)
);

CREATE TABLE IF NOT EXISTS lfg_event_messages (
    event_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY(event_id, channel_id)
);

CREATE TABLE IF NOT EXISTS lfg_voice_notifications (
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    sent_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(event_id, user_id)
);

CREATE TABLE IF NOT EXISTS lfg_time_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    proposer_id INTEGER NOT NULL,
    start_at INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING',
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS lfg_unique_pending_time
ON lfg_time_proposals(event_id, start_at) WHERE status='PENDING';


CREATE TABLE IF NOT EXISTS streamer_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    platform TEXT NOT NULL DEFAULT 'Twitch',
    channel TEXT NOT NULL,
    main_game_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL DEFAULT 0,
    reviewed_by INTEGER
);

CREATE TABLE IF NOT EXISTS streamer_profiles (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    platform TEXT NOT NULL DEFAULT 'Twitch',
    channel TEXT NOT NULL,
    main_game_id INTEGER NOT NULL,
    approved_at INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    twitch_connected INTEGER NOT NULL DEFAULT 0,
    follower_role_id INTEGER,
    category_id INTEGER,
    create_voice_channel_id INTEGER,
    PRIMARY KEY(guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS streamer_channels (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    channel_id INTEGER PRIMARY KEY,
    channel_kind TEXT NOT NULL DEFAULT 'text'
);

"""

# Profile V2 (#502). Also created on first use, because a tenant-pilot
# startup never runs init_db() and must not fail on a store provisioned earlier.
MEMBER_PROFILE_SCHEMA = """CREATE TABLE IF NOT EXISTS member_profile_cards (
    guild_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    marker TEXT NOT NULL UNIQUE,
    membership_epoch TEXT,
    revision INTEGER NOT NULL DEFAULT 0 CHECK(revision >= 0),
    about TEXT NOT NULL DEFAULT '' CHECK(length(about) <= 400),
    interests TEXT NOT NULL DEFAULT '' CHECK(length(interests) <= 200),
    looking_for TEXT NOT NULL DEFAULT '' CHECK(length(looking_for) <= 200),
    public_fields TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'draft'
        CHECK(state IN ('draft', 'publishing', 'published', 'withdrawing', 'review')),
    channel_id INTEGER,
    message_id INTEGER,
    published_revision INTEGER,
    consent_digest TEXT,
    pending_digest TEXT,
    PRIMARY KEY(guild_id, member_id),
    UNIQUE(guild_id, channel_id, message_id),
    CHECK(message_id IS NULL OR channel_id IS NOT NULL),
    CHECK(state <> 'published' OR
        (message_id IS NOT NULL AND published_revision IS NOT NULL AND consent_digest IS NOT NULL))
);
"""
SCHEMA += MEMBER_PROFILE_SCHEMA


# A new SQLite connection parses the whole schema at its first statement. That was most of
# the cost of each small read, and the event loop stands still meanwhile (2027-01-01: the
# Event Manager's schedule stopped every button for seconds). So each thread keeps one idle
# connection per database file. Nested or parallel use still gets its own connection.
_IDLE_LIMIT = 4
_idle = threading.local()


def _file_identity(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _take_idle(path):
    conn, identity = getattr(_idle, 'connections', {}).pop(str(path), (None, None))
    if conn is not None and identity != _file_identity(path):
        conn.close()  # the file was replaced or removed, e.g. by a restore
        return None
    return conn


def _keep_idle(path, conn, identity):
    connections = _idle.__dict__.setdefault('connections', {})
    if identity is None or identity != _file_identity(path) or conn.in_transaction or str(path) in connections:
        conn.close()
        return
    while len(connections) >= _IDLE_LIMIT:
        connections.pop(next(iter(connections)))[0].close()
    connections[str(path)] = conn, identity


@contextmanager
def connect():
    from services.operation_context import count
    path = current_path()
    if _read_only.get():
        session = _read_session.get()
        if session['connection'] is None:
            conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
            conn.execute('PRAGMA query_only=ON')
            conn.row_factory = sqlite3.Row
            conn.set_trace_callback(lambda _: count('db_queries'))
            session['connection'] = conn
        yield session['connection']
        return
    conn = _take_idle(path)
    if conn is None:
        if tenants.current() is not None:
            conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path)
        conn.set_trace_callback(lambda _: count('db_queries'))
        conn.row_factory = sqlite3.Row
    identity = _file_identity(path)  # of the file this connection reads
    done = False
    try:
        yield conn
        tenants.current()
        conn.commit()
        done = True
    finally:
        if done:
            _keep_idle(path, conn, identity)
        else:
            conn.close()  # drops the open transaction


def verify_pilot_schema():
    """Require the installed schema during an owner-reviewed pilot startup."""
    with read_only(), connect() as conn:
        if conn.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
            raise ValueError('Pilot startup requires the current database schema.')
        if conn.execute('PRAGMA quick_check').fetchall()[0][0] != 'ok':
            raise ValueError('Pilot startup requires an intact database.')
        conn.execute('SELECT installed, configured, enabled FROM skill_guild_state LIMIT 0')
        conn.execute('SELECT revision, lease_token FROM skill_jobs LIMIT 0')


def init_db():
    with connect() as conn:
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            raise ValueError('Unsupported GamerHQ database schema version; use the matching application release.')
        conn.executescript(SCHEMA)

        # Additive Skill lifecycle migrations. Existing state rows represent
        # Skills that were already present for that guild before explicit
        # install/add semantics existed.
        skill_state_cols = {row["name"] for row in conn.execute("PRAGMA table_info(skill_guild_state)").fetchall()}
        if "installed" not in skill_state_cols:
            conn.execute(
                "ALTER TABLE skill_guild_state ADD COLUMN installed INTEGER NOT NULL DEFAULT 1"
            )
        if "configured" not in skill_state_cols:
            conn.execute(
                "ALTER TABLE skill_guild_state ADD COLUMN configured INTEGER NOT NULL DEFAULT 1"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS skill_guild_state_installed "
            "ON skill_guild_state(guild_id, installed, skill_id)"
        )

        # Additive Skill Scheduler migrations for development/forward-compatible
        # databases created by earlier Runtime slices. Existing jobs/state stay intact.
        skill_job_cols = {row["name"] for row in conn.execute("PRAGMA table_info(skill_jobs)").fetchall()}
        if "revision" not in skill_job_cols:
            conn.execute("ALTER TABLE skill_jobs ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        if "lease_token" not in skill_job_cols:
            conn.execute("ALTER TABLE skill_jobs ADD COLUMN lease_token TEXT")

        affiliate_cols = {row['name'] for row in conn.execute('PRAGMA table_info(processed_affiliate_deals)')}
        for name in ('normalized_game', 'source_key'):
            if name not in affiliate_cols:
                conn.execute(f'ALTER TABLE processed_affiliate_deals ADD COLUMN {name} TEXT')
        # Existing tickets keep their identity/state and become general support.
        ticket_cols = {row['name'] for row in conn.execute('PRAGMA table_info(support_tickets)')}
        if 'ticket_type' not in ticket_cols:
            conn.execute("ALTER TABLE support_tickets ADD COLUMN ticket_type TEXT NOT NULL DEFAULT 'GENERAL_SUPPORT'")
        conn.execute('CREATE INDEX IF NOT EXISTS ticket_owner_type_status ON support_tickets(guild_id,creator_discord_id,ticket_type,status)')
        # Lightweight migrations for existing GamerHQ databases.
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(lfg_events)").fetchall()}
        for name, definition in {
            "note": "TEXT NOT NULL DEFAULT ''",
            "duration_minutes": "INTEGER NOT NULL DEFAULT 120",
            "dashboard_channel_id": "INTEGER",
            "dashboard_message_id": "INTEGER",
            "ended_at": "INTEGER",
            "series_id": "INTEGER",
            "occurrence_index": "INTEGER",
        }.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE lfg_events ADD COLUMN {name} {definition}")
        if "voice_channel_id" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN voice_channel_id INTEGER")
        if "voice_invite_sent" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN voice_invite_sent INTEGER NOT NULL DEFAULT 0")
        if "visibility" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'")
        if "private_channel_id" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN private_channel_id INTEGER")
        if "share_token" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN share_token TEXT")
        if "share_enabled" not in cols:
            conn.execute("ALTER TABLE lfg_events ADD COLUMN share_enabled INTEGER NOT NULL DEFAULT 1")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS lfg_series_occurrence "
            "ON lfg_events(series_id, occurrence_index) WHERE series_id IS NOT NULL"
        )

        streamer_cols = {row["name"] for row in conn.execute("PRAGMA table_info(streamer_profiles)").fetchall()}
        if "description" not in streamer_cols:
            conn.execute("ALTER TABLE streamer_profiles ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        if "twitch_connected" not in streamer_cols:
            conn.execute("ALTER TABLE streamer_profiles ADD COLUMN twitch_connected INTEGER NOT NULL DEFAULT 0")
        if "follower_role_id" not in streamer_cols:
            conn.execute("ALTER TABLE streamer_profiles ADD COLUMN follower_role_id INTEGER")
        if "category_id" not in streamer_cols:
            conn.execute("ALTER TABLE streamer_profiles ADD COLUMN category_id INTEGER")
        if "create_voice_channel_id" not in streamer_cols:
            conn.execute("ALTER TABLE streamer_profiles ADD COLUMN create_voice_channel_id INTEGER")

        # V1 game model: library, selectable role and Discord area are independent.
        game_cols = {row["name"] for row in conn.execute("PRAGMA table_info(games)").fetchall()}
        if "channel_id" not in game_cols:
            conn.execute("ALTER TABLE games ADD COLUMN channel_id INTEGER")
        if "selectable" not in game_cols:
            conn.execute("ALTER TABLE games ADD COLUMN selectable INTEGER NOT NULL DEFAULT 0")
        if "area_enabled" not in game_cols:
            conn.execute("ALTER TABLE games ADD COLUMN area_enabled INTEGER NOT NULL DEFAULT 0")
        if "area_has_lfg" not in game_cols:
            conn.execute("ALTER TABLE games ADD COLUMN area_has_lfg INTEGER NOT NULL DEFAULT 1")
        if "lfg_channel_id" not in game_cols:
            conn.execute("ALTER TABLE games ADD COLUMN lfg_channel_id INTEGER")

        # Preserve every existing Discord object. Only derive the new state flags/alias column.
        conn.execute("UPDATE games SET area_enabled=1 WHERE category_id IS NOT NULL")
        conn.execute("UPDATE games SET lfg_channel_id=clips_channel_id WHERE lfg_channel_id IS NULL AND clips_channel_id IS NOT NULL")

        # IMPORTANT: `selectable` is persistent admin-owned state.
        # Startup/migrations must never rewrite the curated Beta selection.
        # Visibility changes happen only through explicit admin actions such as
        # `/game-admin set-visible`, `/game-admin create`, or permanent delete.
        conn.execute(f'PRAGMA user_version={SCHEMA_VERSION}')


# Explicit tenant-local franchise names. Existing seed names remain library
# metadata; a reviewed rename retains the canonical row's identity.
GAME_FRANCHISES = (
    ('Age of Empires II', 'Age of Empires', 'Age of Empires IV', ('AoE', 'AoE II', 'AoE IV', 'Age of Empires 2', 'Age of Empires 4')),
    ('Call of Duty: Warzone', 'Call of Duty', 'Call of Duty: Mobile', ('CoD', 'Warzone', 'COD Mobile')),
    # Owner 2026-12-21: one Warhammer 40,000 game instead of three version chats.
    ('Warhammer 40,000: Dawn of War IV', 'Warhammer 40,000',
     ('Warhammer 40,000: Darktide', 'Warhammer 40,000: Space Marine 2'),
     ('Warhammer 40k', 'WH40K', '40k', 'Dawn of War', 'Darktide', 'Space Marine 2')),
)


def franchise_variants(secondary):
    """A franchise has one secondary name or a tuple of them."""
    return (secondary,) if isinstance(secondary, str) else tuple(secondary)


def franchise_key(source):
    return 'game_franchise_source:' + source.casefold()


def franchise_source_id(source):
    raw = get_setting(franchise_key(source))
    return int(raw) if raw and str(raw).isdecimal() else None


def rename_franchise(game, source, name, secondary, aliases):
    """Atomically rename one existing row and suppress reseeding its old name."""
    if (source, name, secondary, aliases) not in GAME_FRANCHISES:
        raise ValueError('Unknown franchise mapping.')
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM games WHERE id=?', (game['id'],)).fetchone()
        if not row or dict(row) != game or game['name'] != source or not game['active'] or not game['selectable']:
            raise ValueError('The reviewed game changed.')
        if conn.execute('SELECT 1 FROM games WHERE lower(name)=lower(?) AND id!=?', (name, game['id'])).fetchone():
            raise ValueError('The franchise name already exists.')
        if any(conn.execute('SELECT 1 FROM games WHERE lower(name)=lower(?) AND selectable=1', (variant,)).fetchone()
               for variant in franchise_variants(secondary)):
            raise ValueError('Hide the secondary variant before grouping.')
        if conn.execute('SELECT 1 FROM settings WHERE key=?', (franchise_key(source),)).fetchone():
            raise ValueError('The franchise source mapping needs review.')
        values = list(dict.fromkeys([*json.loads(game['aliases_json'] or '[]'), source,
                                     *franchise_variants(secondary), *aliases]))
        conn.execute('UPDATE games SET name=?, aliases_json=? WHERE id=?',
                     (name, json.dumps(values, ensure_ascii=False), game['id']))
        conn.execute('INSERT INTO settings(key,value) VALUES(?,?)', (franchise_key(source), str(game['id'])))


def seed_catalog():
    with SEED_PATH.open("r", encoding="utf-8") as f:
        games = json.load(f)["games"]

    with connect() as conn:
        deleted = {
            row["name_key"]
            for row in conn.execute("SELECT name_key FROM deleted_games").fetchall()
        }
        for game in games:
            if game["name"].strip().lower() in deleted:
                continue
            # Never recreate a seed representative after a reviewed tenant-local
            # franchise rename. The old ID and its aliases remain authoritative.
            if any(game["name"] == source for source, _, _, _ in GAME_FRANCHISES) and conn.execute(
                    'SELECT 1 FROM settings WHERE key=?', (franchise_key(game["name"]),)).fetchone():
                continue
            conn.execute(
                """
                INSERT INTO games (name, emoji, display_group, tags_json, aliases_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    emoji=excluded.emoji,
                    display_group=excluded.display_group,
                    tags_json=excluded.tags_json,
                    aliases_json=excluded.aliases_json
                """,
                (
                    game["name"],
                    game.get("emoji", "🎮"),
                    game["display_group"],
                    json.dumps(game.get("tags", []), ensure_ascii=False),
                    json.dumps(game.get("aliases", []), ensure_ascii=False),
                ),
            )


def get_all_games(active_only=False):
    with connect() as conn:
        if active_only:
            rows = conn.execute(
                "SELECT * FROM games WHERE active=1 ORDER BY display_group, name"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM games ORDER BY display_group, name"
            ).fetchall()
        return [dict(r) for r in rows]


def get_game_by_id(game_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
        return dict(row) if row else None


def get_game_by_name(name):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM games WHERE lower(name)=lower(?)", (name,)
        ).fetchone()
        return dict(row) if row else None


def upsert_custom_game(name, emoji, display_group):
    with connect() as conn:
        if any(name.strip().casefold() == source.casefold() and conn.execute(
                'SELECT 1 FROM settings WHERE key=?', (franchise_key(source),)).fetchone()
                for source, _, _, _ in GAME_FRANCHISES):
            raise ValueError('This game name has been grouped into a franchise.')
        conn.execute("DELETE FROM deleted_games WHERE name_key=?", (name.strip().lower(),))
        conn.execute(
            """
            INSERT INTO games (name, emoji, display_group, tags_json, aliases_json)
            VALUES (?, ?, ?, '[]', '[]')
            ON CONFLICT(name) DO UPDATE SET
                emoji=excluded.emoji,
                display_group=excluded.display_group
            """,
            (name, emoji, display_group),
        )
    return get_game_by_name(name)


def get_game_delete_dependencies(game_id):
    """Return references that must be resolved before permanent deletion."""
    with connect() as conn:
        game_channels = conn.execute('SELECT COUNT(*) AS c FROM games WHERE id=? AND channel_id IS NOT NULL', (game_id,)).fetchone()['c']
        lfg_events = conn.execute(
            "SELECT COUNT(*) AS c FROM lfg_events WHERE game_id=?", (game_id,)
        ).fetchone()["c"]
        streamer_apps = conn.execute(
            "SELECT COUNT(*) AS c FROM streamer_applications WHERE main_game_id=?", (game_id,)
        ).fetchone()["c"]
        streamer_profiles = conn.execute(
            "SELECT COUNT(*) AS c FROM streamer_profiles WHERE main_game_id=?", (game_id,)
        ).fetchone()["c"]
    return {
        "game_channels": int(game_channels),
        "lfg_events": int(lfg_events),
        "streamer_applications": int(streamer_apps),
        "streamer_profiles": int(streamer_profiles),
    }


def delete_game_permanently(game_id):
    """Delete a Game Library entry and prevent seed_catalog from restoring it."""
    game = get_game_by_id(game_id)
    if not game:
        return False

    deps = get_game_delete_dependencies(game_id)
    if any(deps.values()):
        raise RuntimeError("Game still has dependent LFG/streamer records.")

    with connect() as conn:
        conn.execute(
            "INSERT INTO deleted_games(name_key, deleted_at) VALUES(?, strftime('%s','now')) "
            "ON CONFLICT(name_key) DO UPDATE SET deleted_at=excluded.deleted_at",
            (game["name"].strip().lower(),),
        )
        conn.execute("DELETE FROM games WHERE id=?", (game_id,))
    return True


def get_selectable_games():
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM games WHERE selectable=1 ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [dict(r) for r in rows]


def get_selector_games():
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM games WHERE active=1 AND selectable=1 AND role_id IS NOT NULL AND role_id!=0 ORDER BY name COLLATE NOCASE")]


def get_area_games(*, lfg_only=False):
    with connect() as conn:
        sql = "SELECT * FROM games WHERE area_enabled=1"
        if lfg_only:
            sql += " AND area_has_lfg=1"
        sql += " ORDER BY display_group, name"
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


def set_game_selectable(game_id, selectable: bool):
    with connect() as conn:
        conn.execute("UPDATE games SET selectable=?, active=CASE WHEN ? THEN 1 ELSE active END WHERE id=?", (int(selectable), int(selectable), game_id))


def set_game_role(game_id, role_id):
    with connect() as conn:
        conn.execute("UPDATE games SET role_id=? WHERE id=?", (role_id, game_id))


def set_game_area_options(game_id, *, enabled=None, has_lfg=None):
    fields, values = [], []
    if enabled is not None:
        fields.append("area_enabled=?")
        values.append(int(enabled))
    if has_lfg is not None:
        fields.append("area_has_lfg=?")
        values.append(int(has_lfg))
    if not fields:
        return
    values.append(game_id)
    with connect() as conn:
        conn.execute(f"UPDATE games SET {', '.join(fields)} WHERE id=?", values)


def set_game_structure(game_id, *, role_id, category_id, chat_id, memes_id, lfg_id, create_voice_id, has_lfg=True):
    with connect() as conn:
        conn.execute(
            """
            UPDATE games SET
                area_enabled=1,
                area_has_lfg=?,
                role_id=?,
                category_id=?,
                chat_channel_id=?,
                memes_channel_id=?,
                clips_channel_id=?,
                lfg_channel_id=?,
                create_voice_channel_id=?
            WHERE id=?
            """,
            (int(has_lfg), role_id, category_id, chat_id, memes_id, lfg_id, lfg_id, create_voice_id, game_id),
        )


def deactivate_game(game_id):
    """Legacy name: disable only the Discord area; keep library entry and role."""
    with connect() as conn:
        conn.execute(
            """
            UPDATE games SET
                area_enabled=0,
                category_id=NULL,
                chat_channel_id=NULL,
                memes_channel_id=NULL,
                clips_channel_id=NULL,
                lfg_channel_id=NULL,
                create_voice_channel_id=NULL
            WHERE id=?
            """,
            (game_id,),
        )

def set_setting(key, value):
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def get_setting(key):
    tenants.current()
    session = _read_session.get()
    if session is not None and key in session['settings']: return session['settings'][key]
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        value = row["value"] if row else None
    if session is not None: session['settings'][key] = value
    return value


def get_settings(keys: Iterable[str]) -> dict[str, str]:
    """Read a bounded set of settings together; missing keys are omitted.

    Values are reused only inside the current read-only scope. Chunk parameters for SQLite
    builds with the historical 999-variable limit.
    """
    tenants.current()
    keys = tuple(dict.fromkeys(keys))
    session = _read_session.get()
    cached = session['settings'] if session is not None else {}
    values = {key: cached[key] for key in keys if cached.get(key) is not None}
    keys = tuple(key for key in keys if key not in cached)
    if not keys:
        return values
    with connect() as conn:
        for offset in range(0, len(keys), 500):
            chunk = keys[offset:offset + 500]
            placeholders = ','.join('?' for _ in chunk)
            rows = conn.execute(f'SELECT key,value FROM settings WHERE key IN ({placeholders})', chunk)
            values.update((row['key'], row['value']) for row in rows)
    if session is not None: cached.update((key, values.get(key)) for key in keys)
    return values


def add_temp_voice(channel_id, host_id, game_id):
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO temp_voice_channels(channel_id,host_id,game_id) VALUES(?,?,?)",
            (channel_id, host_id, game_id),
        )


def remove_temp_voice(channel_id):
    with connect() as conn:
        conn.execute("DELETE FROM temp_voice_channels WHERE channel_id=?", (channel_id,))


def get_temp_voice_ids():
    with connect() as conn:
        return [r["channel_id"] for r in conn.execute("SELECT channel_id FROM temp_voice_channels").fetchall()]


def upsert_managed_role(*, role_id, role_kind, role_key, role_group=None):
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO managed_roles(role_id, role_kind, role_key, role_group)
            VALUES(?,?,?,?)
            ON CONFLICT(role_kind, role_key) DO UPDATE SET
                role_id=excluded.role_id,
                role_group=excluded.role_group
            """,
            (role_id, role_kind, role_key, role_group),
        )


def get_managed_role_by_key(role_kind, role_key):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM managed_roles WHERE role_kind=? AND role_key=?",
            (role_kind, role_key),
        ).fetchone()
        return dict(row) if row else None


def get_managed_roles(role_kind=None):
    with connect() as conn:
        if role_kind is None:
            rows = conn.execute("SELECT * FROM managed_roles ORDER BY role_kind, role_group, role_key").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM managed_roles WHERE role_kind=? ORDER BY role_group, role_key",
                (role_kind,),
            ).fetchall()
        return [dict(row) for row in rows]


def delete_managed_role(role_id):
    with connect() as conn:
        conn.execute("DELETE FROM managed_roles WHERE role_id=?", (role_id,))


def create_lfg_event(*, guild_id, game_id=None, host_id, title, start_at, max_players, invite_lead_minutes, duration_minutes=120, visibility="public", share_token=None, enforce_member_limits=False, series_id=None, occurrence_index=None):
    from services.game_area_safety import require_available
    normalized_game_id = int(game_id) if game_id else 0
    if normalized_game_id:
        require_available(normalized_game_id)
    if not 30 <= int(duration_minutes) <= 1440:
        raise ValueError("Event duration must be between 30 minutes and 24 hours.")
    with connect() as conn:
        if enforce_member_limits:
            conn.execute('BEGIN IMMEDIATE')
            now = int(time.time())
            key = f'lfg_create_cooldown:{guild_id}:{host_id}'
            previous = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            if previous and now - int(previous['value']) < 30:
                raise ValueError('Please wait 30 seconds between creating lobbies.')
            if conn.execute("SELECT 1 FROM lfg_events WHERE guild_id=? AND host_id=? AND game_id=? AND start_at=? AND title=? AND visibility=? AND status='scheduled'",
                            (guild_id, host_id, normalized_game_id, start_at, title, visibility)).fetchone():
                raise ValueError('An identical lobby already exists. Open /lfg manage.')
            conn.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(now)))
        cur = conn.execute(
            """
            INSERT INTO lfg_events(
                guild_id,game_id,host_id,title,start_at,max_players,invite_lead_minutes,
                duration_minutes,visibility,share_token,series_id,occurrence_index
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                guild_id, normalized_game_id, host_id, title, start_at, max_players,
                invite_lead_minutes, int(duration_minutes), visibility, share_token,
                series_id, occurrence_index,
            ),
        )
        event_id = cur.lastrowid
        conn.execute(
            "INSERT OR REPLACE INTO lfg_event_members(event_id,user_id,status) VALUES(?,?,?)",
            (event_id, host_id, "joined"),
        )
    return get_lfg_event(event_id)


def create_lfg_event_series(
    *,
    guild_id,
    host_id,
    title,
    timezone_name,
    frequency,
    weekdays,
    first_start_at,
    occurrence_limit=None,
    until_at=None,
    max_players,
    invite_lead_minutes,
    duration_minutes=120,
    visibility="public",
    note="",
):
    now = int(time.time())
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO lfg_event_series(
                guild_id,host_id,title,timezone_name,frequency,weekdays_json,
                first_start_at,occurrence_limit,until_at,max_players,
                invite_lead_minutes,duration_minutes,visibility,note,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                guild_id, host_id, title, timezone_name, frequency,
                json.dumps(list(weekdays)), int(first_start_at),
                int(occurrence_limit) if occurrence_limit is not None else None,
                int(until_at) if until_at is not None else None,
                int(max_players), int(invite_lead_minutes), int(duration_minutes),
                visibility, note, now, now,
            ),
        )
        series_id = cur.lastrowid
    return get_lfg_event_series(series_id)


def delete_lfg_event_series_if_empty(series_id):
    """Delete a just-created series only when no concrete occurrence references it."""
    with connect() as conn:
        linked = conn.execute(
            "SELECT 1 FROM lfg_events WHERE series_id=? LIMIT 1",
            (series_id,),
        ).fetchone()
        if linked:
            return False
        cur = conn.execute("DELETE FROM lfg_event_series WHERE id=?", (series_id,))
        return cur.rowcount > 0


def get_lfg_event_series(series_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lfg_event_series WHERE id=?", (series_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["weekdays"] = tuple(json.loads(result.pop("weekdays_json") or "[]"))
        return result


def get_active_lfg_event_series(guild_id=None):
    with connect() as conn:
        if guild_id is None:
            rows = conn.execute(
                "SELECT * FROM lfg_event_series WHERE status='active' ORDER BY first_start_at,id"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM lfg_event_series WHERE status='active' AND guild_id=? ORDER BY first_start_at,id",
                (guild_id,),
            ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["weekdays"] = tuple(json.loads(item.pop("weekdays_json") or "[]"))
        result.append(item)
    return result


def set_lfg_event_series_status(series_id, status):
    if status not in {"active", "cancelled", "completed"}:
        raise ValueError("Invalid event-series status.")
    with connect() as conn:
        cur = conn.execute(
            "UPDATE lfg_event_series SET status=?,updated_at=? WHERE id=?",
            (status, int(time.time()), series_id),
        )
        return cur.rowcount > 0


def get_lfg_series_occurrences(series_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM lfg_events WHERE series_id=? ORDER BY occurrence_index,start_at,id",
            (series_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_lfg_event(event_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lfg_events WHERE id=?", (event_id,)).fetchone()
        return dict(row) if row else None


def get_active_lfg_events(guild_id=None):
    with connect() as conn:
        if guild_id is None:
            rows = conn.execute("SELECT * FROM lfg_events e WHERE status='scheduled' AND NOT EXISTS "
                "(SELECT 1 FROM skill_domain_authority a WHERE a.guild_id=e.guild_id AND a.domain='event-manager') ORDER BY start_at").fetchall()
        else:
            rows = conn.execute("SELECT * FROM lfg_events e WHERE status='scheduled' AND guild_id=? AND NOT EXISTS "
                "(SELECT 1 FROM skill_domain_authority a WHERE a.guild_id=e.guild_id AND a.domain='event-manager') ORDER BY start_at", (guild_id,)).fetchall()
        return [dict(row) for row in rows]


def set_lfg_event_message(event_id, *, channel_id, message_id):
    with connect() as conn:
        conn.execute("UPDATE lfg_events SET channel_id=?, message_id=? WHERE id=?", (channel_id, message_id, event_id))
        conn.execute(
            "INSERT INTO lfg_event_messages(event_id,channel_id,message_id) VALUES(?,?,?) "
            "ON CONFLICT(event_id,channel_id) DO UPDATE SET message_id=excluded.message_id",
            (event_id, channel_id, message_id),
        )


def add_lfg_event_message(event_id, *, channel_id, message_id):
    with connect() as conn:
        conn.execute(
            "INSERT INTO lfg_event_messages(event_id,channel_id,message_id) VALUES(?,?,?) "
            "ON CONFLICT(event_id,channel_id) DO UPDATE SET message_id=excluded.message_id",
            (event_id, channel_id, message_id),
        )


def get_lfg_event_messages(event_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM lfg_event_messages WHERE event_id=? ORDER BY channel_id", (event_id,)
        ).fetchall()
        return [dict(row) for row in rows]


def set_lfg_event_member(event_id, user_id, status):
    with connect() as conn:
        conn.execute(
            "INSERT INTO lfg_event_members(event_id,user_id,status) VALUES(?,?,?) "
            "ON CONFLICT(event_id,user_id) DO UPDATE SET status=excluded.status",
            (event_id, user_id, status),
        )


def remove_lfg_event_member(event_id, user_id):
    with connect() as conn:
        conn.execute("DELETE FROM lfg_event_members WHERE event_id=? AND user_id=?", (event_id, user_id))


def get_lfg_event_members(event_id):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lfg_event_members WHERE event_id=? ORDER BY user_id", (event_id,)).fetchall()
        return [dict(row) for row in rows]




def set_lfg_event_private_channel(event_id, channel_id):
    with connect() as conn:
        conn.execute("UPDATE lfg_events SET private_channel_id=? WHERE id=?", (channel_id, event_id))


def get_lfg_event_by_share_token(token):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM lfg_events WHERE share_token=? AND share_enabled=1 AND status='scheduled'",
            (token,),
        ).fetchone()
        return dict(row) if row else None


def rotate_lfg_share_token(event_id, token):
    with connect() as conn:
        conn.execute("UPDATE lfg_events SET share_token=?, share_enabled=1 WHERE id=?", (token, event_id))


def set_lfg_share_enabled(event_id, enabled):
    with connect() as conn:
        conn.execute("UPDATE lfg_events SET share_enabled=? WHERE id=?", (int(enabled), event_id))


def set_lfg_event_status(event_id, status):
    with connect() as conn:
        cur = conn.execute("UPDATE lfg_events SET status=? WHERE id=?", (status, event_id))
        return cur.rowcount > 0


def claim_lfg_event_voice(event_id, channel_id, *, expected_start=None):
    """Atomically attach one voice channel only while the event is still scheduled."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE lfg_events SET voice_channel_id=?, voice_invite_sent=1 "
            "WHERE id=? AND status='scheduled' AND voice_channel_id IS NULL "
            "AND (? IS NULL OR start_at=?)",
            (channel_id, event_id, expected_start, expected_start),
        )
        return cur.rowcount > 0


def claim_lfg_voice_notification(event_id, user_id, sent_at):
    """Reserve a Voice Ready DM once per event/user, only for a scheduled event."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO lfg_voice_notifications(event_id,user_id,sent_at) "
            "SELECT id, ?, ? FROM lfg_events WHERE id=? AND status='scheduled'",
            (user_id, sent_at, event_id),
        )
        return cur.rowcount > 0


def has_lfg_voice_notification(event_id, user_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM lfg_voice_notifications WHERE event_id=? AND user_id=?",
            (event_id, user_id),
        ).fetchone()
        return row is not None


def set_lfg_event_voice(event_id, channel_id, invite_sent=1):
    with connect() as conn:
        conn.execute(
            "UPDATE lfg_events SET voice_channel_id=?, voice_invite_sent=? WHERE id=?",
            (channel_id, int(invite_sent), event_id),
        )


def clear_lfg_event_voice(event_id):
    with connect() as conn:
        conn.execute(
            "UPDATE lfg_events SET voice_channel_id=NULL, voice_invite_sent=0 WHERE id=?",
            (event_id,),
        )

def delete_lfg_event(event_id):
    """Delete one LFG event and all of its local database relations."""
    with connect() as conn:
        conn.execute("DELETE FROM lfg_time_proposals WHERE event_id=?", (event_id,))
        conn.execute("DELETE FROM lfg_voice_notifications WHERE event_id=?", (event_id,))
        conn.execute("DELETE FROM lfg_event_members WHERE event_id=?", (event_id,))
        conn.execute("DELETE FROM lfg_event_messages WHERE event_id=?", (event_id,))
        conn.execute("DELETE FROM lfg_events WHERE id=?", (event_id,))


def create_streamer_application(guild_id, user_id, platform, channel, main_game_id, created_at):
    with connect() as conn:
        conn.execute("UPDATE streamer_applications SET status='superseded' WHERE guild_id=? AND user_id=? AND status='pending'", (guild_id,user_id))
        cur=conn.execute("INSERT INTO streamer_applications(guild_id,user_id,platform,channel,main_game_id,status,created_at) VALUES(?,?,?,?,?,'pending',?)", (guild_id,user_id,platform,channel,main_game_id,created_at))
        return cur.lastrowid

def get_streamer_application(app_id):
    with connect() as conn:
        r=conn.execute("SELECT * FROM streamer_applications WHERE id=?",(app_id,)).fetchone(); return dict(r) if r else None

def set_streamer_application_status(app_id,status,reviewed_by):
    with connect() as conn:
        cur=conn.execute("UPDATE streamer_applications SET status=?, reviewed_by=? WHERE id=? AND status='pending'",(status,reviewed_by,app_id)); return cur.rowcount>0

def upsert_streamer_profile(guild_id,user_id,platform,channel,main_game_id,approved_at):
    with connect() as conn:
        conn.execute("INSERT INTO streamer_profiles(guild_id,user_id,platform,channel,main_game_id,approved_at) VALUES(?,?,?,?,?,?) ON CONFLICT(guild_id,user_id) DO UPDATE SET platform=excluded.platform,channel=excluded.channel,main_game_id=excluded.main_game_id,approved_at=excluded.approved_at",(guild_id,user_id,platform,channel,main_game_id,approved_at))

def get_streamer_profile(guild_id,user_id):
    with connect() as conn:
        r=conn.execute("SELECT * FROM streamer_profiles WHERE guild_id=? AND user_id=?",(guild_id,user_id)).fetchone(); return dict(r) if r else None

def get_streamer_profiles(guild_id):
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM streamer_profiles WHERE guild_id=? ORDER BY user_id",(guild_id,)).fetchall()]


def upsert_streamer_profile_open(guild_id, user_id, platform, channel, main_game_id, description, created_at):
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO streamer_profiles(
                guild_id,user_id,platform,channel,main_game_id,approved_at,description,twitch_connected
            ) VALUES(?,?,?,?,?,?,?,0)
            ON CONFLICT(guild_id,user_id) DO UPDATE SET
                platform=excluded.platform,
                channel=excluded.channel,
                main_game_id=excluded.main_game_id,
                approved_at=excluded.approved_at,
                description=excluded.description,
                twitch_connected=CASE
                    WHEN streamer_profiles.channel=excluded.channel THEN streamer_profiles.twitch_connected
                    ELSE 0
                END
            """,
            (guild_id,user_id,platform,channel,main_game_id,created_at,description),
        )


def clear_streamer_follower_role(guild_id, role_id):
    with connect() as conn:
        conn.execute("UPDATE streamer_profiles SET follower_role_id=NULL WHERE guild_id=? AND follower_role_id=?",
                     (guild_id, role_id))


def set_streamer_area(guild_id, user_id, category_id, create_voice_channel_id):
    with connect() as conn:
        conn.execute(
            "UPDATE streamer_profiles SET category_id=?, create_voice_channel_id=? WHERE guild_id=? AND user_id=?",
            (category_id, create_voice_channel_id, guild_id, user_id),
        )


def get_streamer_profile_by_create_voice(guild_id, channel_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM streamer_profiles WHERE guild_id=? AND create_voice_channel_id=?",
            (guild_id, channel_id),
        ).fetchone()
        return dict(row) if row else None


def add_streamer_channel(guild_id, user_id, channel_id, channel_kind='text'):
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO streamer_channels(guild_id,user_id,channel_id,channel_kind) VALUES(?,?,?,?)",
            (guild_id, user_id, channel_id, channel_kind),
        )


def get_streamer_channels(guild_id, user_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM streamer_channels WHERE guild_id=? AND user_id=? ORDER BY channel_id",
            (guild_id, user_id),
        ).fetchall()
        return [dict(r) for r in rows]


def get_streamer_channel(guild_id, user_id, channel_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM streamer_channels WHERE guild_id=? AND user_id=? AND channel_id=?",
            (guild_id, user_id, channel_id),
        ).fetchone()
        return dict(row) if row else None


def remove_streamer_channel(channel_id):
    with connect() as conn:
        conn.execute("DELETE FROM streamer_channels WHERE channel_id=?", (channel_id,))


def clear_game_memes_channel(game_id):
    """V27 migration: game areas no longer use a memes channel."""
    with connect() as conn:
        conn.execute("UPDATE games SET memes_channel_id=NULL WHERE id=?", (game_id,))


def get_temp_voice(channel_id):
    with connect() as conn:
        row = conn.execute('SELECT * FROM temp_voice_channels WHERE channel_id=?', (channel_id,)).fetchone()
        return dict(row) if row else None
