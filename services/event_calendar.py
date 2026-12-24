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
LIMIT = 1990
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
                              config.get("kind") != "once", event.get("official") is True))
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


def line(guild, session, links):
    from services.event_languages import flags
    marks = ("🎥 " if is_streamer_session(guild, session) else "🏆 " if session.official else "")
    text = f"**<t:{session.start_at}:t>** · {marks}{_safe(session.title, 80)}"
    if session.languages:
        text += f" {flags(session.languages)}"
    if session.game:
        text += f" ({_safe(session.game, 50)})"
    if session.recurring:
        text += " 🔁"
    if str(session.owner_id).isdecimal():
        text += f" · <@{session.owner_id}>"
    if session.capacity:
        text += f" · 👥 {session.registered}/{session.capacity}"
    if session.event_id in links:
        text += f" · [Join]({links[session.event_id]})"
    return text


def render(guild, items, *, links=None, now=None, board=None, create=None):
    links = links or {}
    now = time.time() if now is None else now
    where = board.mention if board else "#events"
    head = [HEADER,
            f"All public events of the next {DAYS} days. Times are shown in your own time zone. "
            f"Press **Join** to open the event card, join and get a reminder.",
            "-# 🏆 official · 🎥 streamer · 🔁 weekly · flag = spoken language", ""]
    foot = ["", f"💡 Your idea for an event? Press **Create Event** in {create.mention if create else '#suggest-event'}."]
    if not items:
        return "\n".join(head + ["No events planned yet. Check back soon."] + foot)
    body, current, shown = [], None, 0
    budget = LIMIT - len("\n".join(head + foot)) - 80
    for session in items:
        label = day_label(session.start_at, now)
        chunk = ([f"**{label}**"] if label != current else []) + [line(guild, session, links)]
        if len("\n".join(body + chunk)) > budget:
            break
        if label != current and body:
            chunk.insert(0, "")
        body += chunk
        current, shown = label, shown + 1
    if shown < len(items):
        body += ["", f"…and {len(items) - shown} more in {where}."]
    return "\n".join(head + body + foot)[:LIMIT]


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
    content = render(guild, items, links=links, board=board, create=create)
    stamp = hashlib.sha256(f"{target.id}:{content}".encode()).hexdigest()
    if db.get_setting(digest_key(guild.id)) == stamp and db.get_setting(message_key(guild.id)):
        return "UNCHANGED"
    await upsert_fixed_message(target, setting_key=message_key(guild.id), content=content, pin=True,
                               recover_match=lambda message: (message.content or "").startswith(HEADER),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(digest_key(guild.id), stamp)
    return "PUBLISHED"
