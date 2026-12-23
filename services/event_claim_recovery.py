"""Clear Event Manager effect claims left behind by a bot process that no longer runs.

Event Manager takes a per-event claim (``effect.v1:<event>``) while it synchronizes
Discord resources and releases it in ``finally``. A process that stops in between
(restart, server move) leaves the claim, and every later synchronization of that
event fails with ``ManagementConflictError``. The Skill documents that the Host
recovery must first prove that no old worker remains (2026-12-23: Production
``effect.v1:series-1`` blocked the event since the server move).

Proof used here: the Host runs one bot process per database, and a claim older than
this process start (and older than ``MIN_AGE`` seconds) cannot belong to a running
worker. Only that exact claim value is deleted; event data is not touched.
"""
from __future__ import annotations

import json
import logging
import time

from database import db, tenants

SKILL = "event-manager"
PREFIX = "effect.v1:"
MIN_AGE = 600
PROCESS_STARTED = int(time.time())

log = logging.getLogger(__name__)


def clear_stale(guild_id, *, now=None, process_started=None):
    tenants.require_guild(guild_id)
    now = int(time.time()) if now is None else now
    started = PROCESS_STARTED if process_started is None else process_started
    cleared = []
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT storage_key, value_json FROM skill_storage WHERE guild_id=? AND skill_id=? "
            "AND substr(storage_key, 1, ?)=?", (guild_id, SKILL, len(PREFIX), PREFIX)).fetchall()
        for row in rows:
            try:
                value = json.loads(row["value_json"])
                claimed_at = value["startedAt"]
            except (TypeError, ValueError, KeyError):
                continue
            if (type(claimed_at) not in (int, float) or claimed_at >= started
                    or now - claimed_at < MIN_AGE):
                continue
            deleted = conn.execute(
                "DELETE FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=? AND value_json=?",
                (guild_id, SKILL, row["storage_key"], row["value_json"])).rowcount
            if deleted:
                cleared.append(row["storage_key"])
    for key in cleared:
        log.warning("Cleared interrupted Event Manager claim from an earlier process guild=%s key=%s", guild_id, key)
    return cleared
