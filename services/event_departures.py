"""Take members who left the server out of the events they had joined.

Owner 2026-12-24: a player joined the server and a recurring event, left the server
and stayed on the event card. Runs in the 30-second event loop before the cards are
refreshed, so it also covers departures missed while the bot was offline.

Only Discord's exact "Unknown Member" answer counts as a departure; a missing cache
entry never does. The Event Manager removes the membership itself, the same way as
**Leave Event Permanently**. Hosts stay for staff review: removing one would hand the
event to another player or end it.
"""
from __future__ import annotations

import logging
import time

import discord

from services.event_calendar import SKILL, read_snapshot

UNKNOWN_MEMBER = 10007
MAX_LOOKUPS = 10  # Discord lookups per cycle; the rest follows in the next one

log = logging.getLogger(__name__)


def participations(snapshot, *, now=None):
    """Member ID -> IDs of the events they take part in, without hosts."""
    now = time.time() if now is None else now
    sessions = {}
    for row in snapshot["occurrences"]:
        if row["status"] in ("scheduled", "active"):
            sessions.setdefault(row["eventId"], []).append(row)
    result = {}
    for event in snapshot["events"]:
        config, owner = event["config"], event.get("ownerId")
        rows = [row for row in sessions.get(event["id"], ())
                if row["startAt"] + row.get("configSnapshot", config)["durationMinutes"] * 60 > now]
        if event["status"] == "deleted" or (config["kind"] == "once" and not rows):
            continue
        joined = {user for row in rows for user in row["participants"]} - set(event.get("revokedAccess", ()))
        players = joined | set(event["members"])
        if not owner and len(players) == 1:
            continue  # the Event Manager would end an event without any player
        for user in players - {owner}:
            result.setdefault(user, []).append(event["id"])
    return result


async def _departed(guild, member_id):
    try:
        await guild.fetch_member(member_id)
    except discord.NotFound as error:
        if error.code != UNKNOWN_MEMBER:
            raise
        return True
    return False


async def _remove(runtime, guild, event_id, member_id):
    async def call(operation, payload, **actor):
        return await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
            contract_id=f"event-manager.{operation}.v1", payload=payload, **actor)

    state = (await call("get", {"eventId": event_id}))["state"]
    if state.get("ownerId") == str(member_id):
        return False  # became the host since the list was read
    result = await call("leave-membership", {"eventId": event_id, "revision": state["revision"]}, actor_id=member_id)
    if "error" in result:
        raise ValueError(result["error"])
    log.info("Departed member removed from event guild=%s event=%s", guild.id, event_id)
    try:
        await call("reconcile", {"eventId": event_id})
    except Exception as error:
        # The Event Manager's own schedule retries access and the event chat.
        log.warning("Event reconciliation after a departure pending guild=%s error=%s",
                    guild.id, type(error).__name__)
    return True


async def sync(runtime, guild):
    """Remove departed members; returns how many event memberships ended."""
    if guild.unavailable:
        return 0
    snapshot = await read_snapshot(runtime, guild)
    if snapshot is None:
        return 0
    missing = [(int(user), events) for user, events in sorted(participations(snapshot).items())
               if user.isdecimal() and guild.get_member(int(user)) is None]
    removed = 0
    for member_id, events in missing[:MAX_LOOKUPS]:
        if not await _departed(guild, member_id):
            continue
        for event_id in events:
            try:
                removed += await _remove(runtime, guild, event_id, member_id)
            except Exception as error:
                log.warning("Departed member removal pending guild=%s event=%s error=%s",
                            guild.id, event_id, type(error).__name__)
    return removed
