"""Event calendar: one public, read-only post listing every public event session.

Owner wish 2026-12-20/21: one calendar of all upcoming events, like
``#streamer-calendar`` but for every public event. The bot creates
``#📅・event-calendar`` in the mapped EVENTS category on its first sync (an
existing channel of that name in EVENTS is adopted, never duplicated) and keeps
one pinned message current. The Event Manager Skill stays the authority; this
module only projects its public sessions for the next ``DAYS`` days, grouped by
day in server time, with times in each member's own time zone.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime

import discord

from database import db, tenants
from services.server_service import upsert_fixed_message

SKILL = "event-manager"
CHANNEL = "event-calendar"
CHANNEL_NAME = "📅・event-calendar"
HEADER = "# 📅 Event Calendar"
DAYS = 14
# Discord allows 40 components and 4,000 characters per message; the rest is for intro, frame and footer.
MAX_PARTS = 36
MAX_TEXT = 3400
log = logging.getLogger(__name__)


def channel_key(guild_id):
    return f"managed_channel:{guild_id}:{CHANNEL}"


def message_key(guild_id):
    return f"event_calendar_message:{guild_id}"


def digest_key(guild_id):
    return f"event_calendar_digest:{guild_id}"


def channel(guild):
    raw = db.get_setting(channel_key(guild.id)) or ""
    found = guild.get_channel(int(raw)) if raw.isdecimal() else None
    return found if isinstance(found, discord.TextChannel) else None


async def ensure_channel(guild):
    """Return the calendar channel; create it once in EVENTS. None if EVENTS is not mapped."""
    from services.event_announcements import channel_overwrites
    from services.onboarding_service import alias
    found = channel(guild)
    if found is not None:
        return found
    events = db.get_setting(f"managed_category:{guild.id}:events") or ""
    parent = guild.get_channel(int(events)) if events.isdecimal() else None
    if not isinstance(parent, discord.CategoryChannel):
        return None
    named = [c for c in guild.text_channels if alias(c.name) == CHANNEL]
    if len(named) > 1:
        raise ValueError("Several #event-calendar channels exist; review manually. Nothing was created.")
    if named:
        if named[0].category_id != parent.id:
            raise ValueError("#event-calendar exists outside EVENTS; move it there first.")
        found = named[0]
    else:
        kwargs = {}
        raw = db.get_setting(f"managed_channel:{guild.id}:public-events") or ""
        board = guild.get_channel(int(raw)) if raw.isdecimal() else None
        if isinstance(board, discord.TextChannel) and board.category_id == parent.id:
            kwargs["position"] = board.position
        found = await parent.create_text_channel(
            CHANNEL_NAME, overwrites=channel_overwrites(guild, parent.overwrites),
            topic="All upcoming public events. Join from the event card.", reason="GamerHQ event calendar", **kwargs)
    db.set_setting(channel_key(guild.id), str(found.id))
    try:
        # The #guide and FAQ link this channel; refresh them once it is known.
        from services import feature_guides
        await feature_guides.refresh(guild)
    except Exception:
        log.warning("Guide refresh after event calendar creation failed guild=%s", guild.id, exc_info=True)
    return found


@dataclass(frozen=True)
class Session:
    event_id: str
    title: str
    game: str
    owner_id: str
    start_at: int
    registered: int
    capacity: int
    recurring: bool
    official: bool = False
    languages: tuple = ()
    minutes: int = 0
    repeat: dict | None = None  # weekdays (0 is Monday), timezone and lastDate; None for one-time events


def _repeat(config):
    if config.get("kind") == "once":
        return None
    return {"weekdays": list(config.get("weekdays") or ()), "timezone": config.get("timezone"),
            "lastDate": config.get("lastDate") or None}


def sessions(snapshot, *, now=None, days=DAYS):
    """Every scheduled/active session of active public events that has not ended, within ``days``."""
    now = time.time() if now is None else now
    events, occurrences = snapshot["events"], snapshot["occurrences"]
    if not isinstance(events, list) or not isinstance(occurrences, list):
        raise ValueError("Invalid Event Manager list response.")
    public = {event["id"]: event for event in events
              if event.get("status") == "active" and event["config"].get("visibility") == "public"}
    result = []
    for row in occurrences:
        event = public.get(row.get("eventId"))
        if event is None or row.get("status") not in ("scheduled", "active") or type(row.get("startAt")) is not int:
            continue
        config = event["config"]
        duration = row.get("configSnapshot", config).get("durationMinutes") or 0
        if row["startAt"] + duration * 60 <= now or row["startAt"] > now + days * 86400:
            continue
        capacity = config.get("maxPlayers")
        result.append(Session(event["id"], str(config.get("name") or "")[:100], str(config.get("game") or "")[:100],
                              str(event.get("ownerId") or ""), row["startAt"], len(set(row.get("participants") or ())),
                              capacity if type(capacity) is int and capacity > 0 else 0,
                              config.get("kind") != "once", event.get("official") is True,
                              minutes=duration, repeat=_repeat(config)))
    return sorted(result, key=lambda item: (item.start_at, item.event_id))


def _tz():
    from services.lfg_service import SERVER_TZ
    return SERVER_TZ


def _safe(value, limit):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value)).replace("\n", " ")[:limit]


def is_streamer_session(guild, session):
    from services.streamer_area import is_slot
    try:
        return is_slot(guild, session)
    except Exception:
        return False


def day_label(start_at, now):
    tz = _tz()
    day = datetime.fromtimestamp(start_at, tz=tz).date()
    delta = (day - datetime.fromtimestamp(now, tz=tz).date()).days
    name = f"{day:%A}, {day.day} {day:%b}"
    return {0: f"Today · {name}", 1: f"Tomorrow · {name}"}.get(delta, name)


def entry(guild, session):
    """One event: title, then when, what and in which language; host, players and type in small print."""
    from services.event_languages import flags
    what = [f"🕒 **<t:{session.start_at}:t>**"]
    if session.game:
        what.append(f"🎮 {_safe(session.game, 50)}")
    if session.languages:
        what.append(flags(session.languages))
    who = []
    if str(session.owner_id).isdecimal():
        who.append(f"👤 <@{session.owner_id}>")
    if session.capacity:
        who.append(f"👥 {session.registered}/{session.capacity}")
    if is_streamer_session(guild, session):
        who.append("🎥 streamer")
    elif session.official:
        who.append("🏆 official")
    if session.recurring:
        who.append("🔁 weekly")
    lines = [f"### {_safe(session.title, 80)}", " · ".join(what)]
    return "\n".join(lines + ([f"-# {' · '.join(who)}"] if who else []))


def _entries(guild, items, links, now, *, dividers):
    """Components for as many sessions as fit into one message, and how many that were."""
    result, current, shown, parts, size = [], None, 0, 0, 0
    for session in items:
        label, text, link = day_label(session.start_at, now), entry(guild, session), links.get(session.event_id)
        chunk, cost = [], 3 if link else 1
        if label != current:
            if current and dividers:
                chunk.append(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))
            chunk.append(discord.ui.TextDisplay(f"## {label}"))
        cost += len(chunk)
        length = len(text) + (len(label) + 3 if label != current else 0)
        if parts + cost > MAX_PARTS or size + length > MAX_TEXT:
            break
        chunk.append(discord.ui.Section(text, accessory=discord.ui.Button(label="Details", url=link))
                     if link else discord.ui.TextDisplay(text))
        result += chunk
        current, shown, parts, size = label, shown + 1, parts + cost, size + length
    return result, shown


def render(guild, items, *, links=None, now=None, board=None, create=None):
    """The calendar as a layout message: every event with its own **Details** button to the event card."""
    links = links or {}
    now = time.time() if now is None else now
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.TextDisplay(
        f"{HEADER}\nAll public events of the next {DAYS} days, in your own time zone. "
        "**Details** opens the event card, where you can join."))
    if items:
        body, shown = _entries(guild, items, links, now, dividers=True)
        if shown < len(items):  # Dividers are the first thing to go when it gets full.
            body, shown = _entries(guild, items, links, now, dividers=False)
        if shown < len(items):
            body.append(discord.ui.TextDisplay(
                f"…and {len(items) - shown} more in {board.mention if board else '#events'}."))
    else:
        body = [discord.ui.TextDisplay("No events planned yet. Check back soon.")]
    view.add_item(discord.ui.Container(*body, accent_colour=discord.Colour.blurple()))
    view.add_item(discord.ui.TextDisplay(
        f"💡 Your idea for an event? Press **Create Event** in {create.mention if create else '#suggest-event'}."))
    return view


def is_calendar(message):
    """The bot's calendar post: the layout message, or the plain text one from before 2026-12-25."""
    if (message.content or "").startswith(HEADER):
        return True
    first = next(iter(getattr(message, "components", None) or ()), None)
    return str(getattr(first, "content", None) or "").startswith(HEADER)


async def read_snapshot(runtime, guild):
    """The Event Manager's own list, or None while it does not run this server's events."""
    tenants.require_guild(guild.id)
    from hosts.gamerhq.event_cutover import owns_events
    if not (runtime.registry.contains(SKILL) and owns_events(guild.id)
            and await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
            and runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)):
        return None
    return await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
                                         contract_id="event-manager.list.v1", payload={})


async def sync(runtime, guild):
    """Refresh the calendar post when its content changed; create the channel once."""
    snapshot = await read_snapshot(runtime, guild)
    if snapshot is None:
        return None
    target = await ensure_channel(guild)
    if target is None:
        return None
    from services.streamer_schedule import card_links
    try:
        links = card_links(guild)
    except Exception:
        links = {}
    raw = db.get_setting(f"managed_channel:{guild.id}:public-events") or ""
    board = guild.get_channel(int(raw)) if raw.isdecimal() else None
    raw = db.get_setting(f"managed_channel:{guild.id}:create-event") or ""
    create = guild.get_channel(int(raw)) if raw.isdecimal() else None
    from services.event_languages import attach
    items = [attach(guild.id, item) for item in sessions(snapshot)]
    view = render(guild, items, links=links, board=board, create=create)
    stamp = hashlib.sha256(f"{target.id}:{json.dumps(view.to_components(), sort_keys=True)}".encode()).hexdigest()
    if db.get_setting(digest_key(guild.id)) == stamp and db.get_setting(message_key(guild.id)):
        return "UNCHANGED"
    await upsert_fixed_message(target, setting_key=message_key(guild.id), content=None, view=view, pin=True,
                               recover_match=is_calendar,
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(digest_key(guild.id), stamp)
    return "PUBLISHED"
