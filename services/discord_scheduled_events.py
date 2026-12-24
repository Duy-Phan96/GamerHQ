"""Mirror public events into Discord's own server event list (owner choice 2026-12-21).

Discord shows scheduled events at the top of the channel list with an
**Interested** button and its own notifications. For every active public event
the bot keeps one Discord scheduled event at the event's next session; when that
session is over it moves to the following one. The Event Manager Skill stays
the authority: this is a projection like the public cards and ``#event-calendar``.

Needs the optional **Manage Events** permission. Without it the sync does
nothing. Only Discord events whose IDs this module stored are edited or
deleted; events created by people stay untouched.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone

import discord

from database import db, tenants

SKILL = "event-manager"
LEAD = 60  # Discord refuses start times in the past.
MAX_WRITES = 5  # per 30-second cycle, keeps clear of rate limits.
log = logging.getLogger(__name__)


def prefix(guild_id):
    return f"discord_scheduled_event:{guild_id}:"


def key(guild_id, event_id):
    from services.public_event_cards import card_token
    return prefix(guild_id) + card_token(guild_id, event_id)


def records(guild_id):
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        rows = conn.execute("SELECT key,value FROM settings WHERE key LIKE ? AND value != ''",
                            (prefix(guild_id) + "%",)).fetchall()
    result = {}
    for row in rows:
        state = json.loads(row["value"])
        if row["key"] == key(guild_id, state.get("eventId", "")):
            result[state["eventId"]] = state
    return result


def save(guild_id, event_id, state):
    db.set_setting(key(guild_id, event_id), json.dumps(state, sort_keys=True) if state else "")


def allowed(guild):
    me = getattr(guild, "me", None)
    return bool(me is not None and me.guild_permissions.manage_events)


def desired(snapshot, *, now=None):
    """event_id -> (config, next session start) for active public events; in-progress sessions included."""
    now = time.time() if now is None else now
    events = {event["id"]: event for event in snapshot["events"]
              if event.get("status") == "active" and event["config"].get("visibility") == "public"}
    result = {}
    for row in snapshot["occurrences"]:
        event = events.get(row.get("eventId"))
        if event is None or row.get("status") not in ("scheduled", "active") or type(row.get("startAt")) is not int:
            continue
        minutes = row.get("configSnapshot", event["config"]).get("durationMinutes") or 60
        if row["startAt"] + minutes * 60 <= now:
            continue
        current = result.get(event["id"])
        if current is None or row["startAt"] < current[1]:
            result[event["id"]] = (event, row["startAt"], minutes)
    return result


def payload(guild, event, start_at, minutes, *, place=None, card_url=None, languages=()):
    config = event["config"]
    text = str(config.get("description") or "").strip()
    if languages:
        from services.event_languages import label
        text = f"💬 {label(languages)}\n" + text
    if config.get("game"):
        text = f"🎮 {config['game']}\n" + text
    if card_url:
        text += f"\n\nJoin and get a reminder: {card_url}"
    data = {"name": str(config.get("name") or "Event")[:100], "start": start_at,
            "end": start_at + max(15, int(minutes)) * 60, "description": text.strip()[:1000]}
    if place is not None:
        data["channel"] = place.id
    else:
        data["location"] = (card_url or "GamerHQ Discord · #events")[:100]
    return data


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _kwargs(guild, data):
    kwargs = {"name": data["name"], "description": data["description"],
              "start_time": datetime.fromtimestamp(data["start"], timezone.utc),
              "end_time": datetime.fromtimestamp(data["end"], timezone.utc)}
    if "channel" in data:
        channel = guild.get_channel(data["channel"])
        kwargs["entity_type"] = (discord.EntityType.stage_instance if isinstance(channel, discord.StageChannel)
                                 else discord.EntityType.voice)
        kwargs["channel"] = channel
    else:
        kwargs["entity_type"] = discord.EntityType.external
        kwargs["location"] = data["location"]
    return kwargs


async def _existing(guild, scheduled_id):
    found = guild.get_scheduled_event(scheduled_id)
    if found is not None:
        return found
    try:
        return await guild.fetch_scheduled_event(scheduled_id)
    except discord.NotFound:
        return None


async def _remove(guild, event_id, state):
    try:
        found = await _existing(guild, int(state["id"]))
        if found is not None and found.status in (discord.EventStatus.scheduled, discord.EventStatus.active):
            await found.delete(reason="GamerHQ event ended or is no longer public")
    except discord.NotFound:
        pass
    save(guild.id, event_id, None)


async def _upsert(guild, event_id, data, state):
    found = await _existing(guild, int(state["id"])) if state else None
    if found is not None and found.status == discord.EventStatus.active:
        return False  # Running in Discord; the next session follows once it ends.
    if found is not None and found.status == discord.EventStatus.scheduled:
        try:
            await found.edit(**_kwargs(guild, data), reason="GamerHQ event changed")
        except discord.HTTPException:
            await found.delete(reason="GamerHQ event moved")
            found = None
    else:
        found = None
    if found is None:
        found = await guild.create_scheduled_event(**_kwargs(guild, data), privacy_level=discord.PrivacyLevel.guild_only,
                                                   reason="GamerHQ public event")
    save(guild.id, event_id, {"eventId": event_id, "id": str(found.id), "digest": digest(data)})
    return True


async def sync(runtime, guild, *, now=None):
    """Create, move or remove Discord scheduled events. Returns the number of writes, or None."""
    tenants.require_guild(guild.id)
    if not allowed(guild):
        return None
    from hosts.gamerhq.event_cutover import owns_events
    if not (runtime.registry.contains(SKILL) and owns_events(guild.id)
            and await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
            and runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)):
        return None
    now = time.time() if now is None else now
    snapshot = await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
                                             contract_id="event-manager.list.v1", payload={})
    from services import event_languages, event_reminders, event_voice_place
    wanted = desired(snapshot, now=now)
    stored = records(guild.id)
    writes = 0
    for event_id, state in stored.items():
        if event_id not in wanted and writes < MAX_WRITES:
            await _remove(guild, event_id, state)
            writes += 1
    for event_id, (event, start_at, minutes) in sorted(wanted.items(), key=lambda item: item[1][1]):
        if writes >= MAX_WRITES:
            break
        state = stored.get(event_id)
        if start_at <= now + LEAD:
            continue  # In progress or about to start: leave Discord's entry as it is.
        try:
            card_url = event_reminders.public_card_url(guild, event_id)
        except Exception:
            card_url = None
        data = payload(guild, event, start_at, minutes, place=event_voice_place.resolve(guild, event_id),
                       card_url=card_url, languages=event_languages.for_state(guild.id, event))
        if state and state.get("digest") == digest(data):
            continue
        try:
            if await _upsert(guild, event_id, data, state):
                writes += 1
        except discord.Forbidden:
            log.warning("Discord scheduled events need Manage Events guild=%s", guild.id)
            return writes
        except discord.HTTPException as error:
            log.warning("Discord scheduled event sync failed guild=%s event=%s status=%s",
                        guild.id, event_id, getattr(error, "status", None))
            writes += 1
    return writes
