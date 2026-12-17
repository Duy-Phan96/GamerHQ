"""Tenant-scoped progress of the simple daily tasks (Dailies)."""
from __future__ import annotations

from contextlib import contextmanager

from database import db, tenants

# Additive and idempotent, created on first use like Profile V2: a tenant-pilot
# startup never runs init_db() and must not refuse an older store.
SCHEMA = """CREATE TABLE IF NOT EXISTS member_daily_tasks (
    guild_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    task TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0 CHECK(progress >= 0),
    completed_at INTEGER,
    awarded INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(guild_id, member_id, day, task)
);
"""


@contextmanager
def _connect():
    with db.connect() as conn:
        conn.execute(SCHEMA)
        yield conn


def _identity(guild_id, member_id):
    if any(type(value) is not int or value <= 0 for value in (guild_id, member_id)):
        raise ValueError("Invalid daily task identity.")
    tenants.require_guild(guild_id)
    return guild_id, member_id


def add_progress(guild_id, member_id, day, task, amount, goal, now):
    """Add progress up to the goal. Returns True only for the call that completes it."""
    identity = _identity(guild_id, member_id)
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO member_daily_tasks(guild_id, member_id, day, task) VALUES (?,?,?,?)",
            (*identity, day, task),
        )
        changed = conn.execute(
            "UPDATE member_daily_tasks SET progress=MIN(?, progress + ?),"
            " completed_at=CASE WHEN progress + ? >= ? THEN ? ELSE NULL END"
            " WHERE guild_id=? AND member_id=? AND day=? AND task=? AND completed_at IS NULL",
            (goal, max(0, int(amount)), max(0, int(amount)), goal, int(now), *identity, day, task),
        ).rowcount
        if not changed:
            return False
        row = conn.execute(
            "SELECT completed_at FROM member_daily_tasks WHERE guild_id=? AND member_id=? AND day=? AND task=?",
            (*identity, day, task),
        ).fetchone()
        return row["completed_at"] is not None


def day_progress(guild_id, member_id, day):
    """{task: (progress, completed)} for one member and day."""
    identity = _identity(guild_id, member_id)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT task, progress, completed_at FROM member_daily_tasks WHERE guild_id=? AND member_id=? AND day=?",
            (*identity, day),
        ).fetchall()
    return {row["task"]: (int(row["progress"]), row["completed_at"] is not None) for row in rows}


def mark_awarded(guild_id, member_id, day, task):
    identity = _identity(guild_id, member_id)
    with _connect() as conn:
        conn.execute(
            "UPDATE member_daily_tasks SET awarded=1 WHERE guild_id=? AND member_id=? AND day=? AND task=?",
            (*identity, day, task),
        )


def pending_awards(guild_id, day, limit=50):
    """Completed tasks whose XP delivery is not confirmed yet (retry after an outage)."""
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Invalid guild.")
    tenants.require_guild(guild_id)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT member_id, task FROM member_daily_tasks WHERE guild_id=? AND day=?"
            " AND completed_at IS NOT NULL AND awarded=0 ORDER BY member_id, task LIMIT ?",
            (guild_id, day, int(limit)),
        ).fetchall()
    return [(int(row["member_id"]), row["task"]) for row in rows]


def prune(guild_id, before_day):
    """Keep only recent days; old progress has no further use."""
    tenants.require_guild(guild_id)
    with _connect() as conn:
        conn.execute("DELETE FROM member_daily_tasks WHERE guild_id=? AND day<?", (guild_id, before_day))
