"""Community numbers of the last 7 days for the public website: totals only, no names or IDs.

Everything is counted from records the Skills already keep in the Host's
``skill_storage``. A number without a usable record is None, never an estimate.
Read-only.
"""
from __future__ import annotations

import json
import time

from database import db, tenants
from services import progression_ranks

DAYS = 7
TOP_GAMES = 5


def _rows(guild_id, skill_id, prefix, since=0):
    """Stored values under ``prefix`` (ends with ':') last written at or after ``since``."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? "
            "AND storage_key>=? AND storage_key<? AND updated_at>=?",
            (guild_id, skill_id, prefix, prefix[:-1] + ";", since)).fetchall()
    return [json.loads(row["value_json"]) for row in rows]


async def _voice_window(runtime, guild):
    """Minutes behind one counted voice window, or None while Progression does not run."""
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        return None
    result = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_ranks.GET_CONFIG_API, payload={})
    voice = result["config"]["xpSources"].get("voice") or {}
    return int(voice.get("windowMinutes", 10)) if voice.get("enabled") else None


def _voice_hours(guild_id, window, since, now):
    """One receipt is one full window a member spent in voice, whatever XP it gave."""
    windows = sum(1 for receipt in _rows(guild_id, "progression", "receipt.v1:", since)
                  if receipt.get("source") == "voice" and since <= receipt["occurredAt"] <= now)
    return windows * window // 60


def _achievements(guild_id, since, now):
    """First unlocks; repeats of a repeatable achievement have no stored date of their own."""
    return sum(1 for unlocks in _rows(guild_id, "progression", "achievement-unlocks.v1:", since)
               for unlocked_at in unlocks.values() if since <= unlocked_at <= now)


def _events(guild_id, since, now):
    """Public sessions that ended, with someone besides the host signed up.

    Read from storage because the Skill's list leaves out one-time events three days after they end.
    """
    from hosts.gamerhq.event_cutover import owns_events
    if not owns_events(guild_id):
        return None
    events = {event["id"]: event for event in _rows(guild_id, "event-manager", "event.v2:")}
    count = 0
    for session in _rows(guild_id, "event-manager", "occurrence.v2:", since):
        event = events.get(session["eventId"])
        if session["status"] != "completed" or event is None or event["config"].get("visibility") != "public":
            continue
        end = session["startAt"] + session.get("configSnapshot", event["config"])["durationMinutes"] * 60
        if since <= end <= now and set(session["participants"]) - {event.get("ownerId")}:
            count += 1
    return count


def _games(guild):
    """Most chosen games: members holding the role of a game that can be chosen today."""
    rows = []
    for game in db.get_selector_games():
        role = guild.get_role(int(game["role_id"]))
        players = sum(1 for member in role.members if not member.bot) if role else 0
        if players:
            rows.append({"name": game["name"], "players": players})
    return sorted(rows, key=lambda row: (-row["players"], row["name"].casefold()))[:TOP_GAMES]


async def read(runtime, guild):
    tenants.require_guild(guild.id)
    now = int(time.time())
    since = now - DAYS * 86400
    window = await _voice_window(runtime, guild)
    return {
        "days": DAYS,
        "voiceHours": None if window is None else _voice_hours(guild.id, window, since, now),
        "achievements": _achievements(guild.id, since, now),
        "events": _events(guild.id, since, now),
        "games": _games(guild),
    }
