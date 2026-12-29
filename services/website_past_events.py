"""Public event sessions of the last weeks for the public website: no names or IDs.

One entry per session that ended with someone besides the host signed up. Read
from the Event Manager's stored records, because its own list leaves out
one-time events three days after they end. Read-only.
"""
from __future__ import annotations

import time

from database import tenants
from services import event_languages, website_pulse
from services.event_calendar import SKILL, Session

DAYS = 60


def sessions(guild_id, *, now=None, days=DAYS):
    """Newest first, or None while the Event Manager does not run this server's events."""
    from hosts.gamerhq.event_cutover import owns_events
    tenants.require_guild(guild_id)
    if not owns_events(guild_id):
        return None
    now = int(time.time()) if now is None else now
    since = now - days * 86400
    # One-time events are retired as "deleted" after they took place; every other deletion was a decision to remove it.
    events = {event["id"]: event for event in website_pulse.stored(guild_id, SKILL, "event.v2:")
              if event["status"] != "deleted" or event.get("deletionReason") == "retention_expired"}
    result = []
    for row in website_pulse.stored(guild_id, SKILL, "occurrence.v2:", since):
        event = events.get(row["eventId"])
        if event is None or row["status"] != "completed":
            continue
        # As it was at that session; an event that was or became private stays private.
        config = {**event["config"], **row.get("configSnapshot", {})}
        if {event["config"].get("visibility"), config.get("visibility")} != {"public"}:
            continue
        players = set(row["participants"])
        if not since <= row["startAt"] + config["durationMinutes"] * 60 <= now or not players - {event.get("ownerId")}:
            continue
        game = str(config.get("game") or "")
        if "legacy" in event and game.isdecimal():  # Imported events stored the number of a game, not its name.
            game = ""
        result.append(event_languages.attach(guild_id, Session(
            event["id"], str(config.get("name") or "")[:100], game[:100], str(event.get("ownerId") or ""),
            row["startAt"], len(players), config.get("maxPlayers") or 0, config.get("kind") != "once",
            event.get("official") is True)))
    return sorted(result, key=lambda item: (-item.start_at, item.event_id))
