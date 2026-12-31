"""Streamer Hub weekly schedule: one public, read-only post listing streamer slots.

Owner decision 2026-12-17: every approved streamer gets a recurring slot in which
they play with the community. The slot is an ordinary official Event Manager
event (join, reminders and on-demand temporary voice stay as they are) whose
organizer holds the managed Streamer role. This module only projects those
events into one fixed message; the Event Manager Skill stays the authority.
"""
from __future__ import annotations

import hashlib
from datetime import datetime

import discord

from database import db, tenants
from services.server_service import upsert_fixed_message

SKILL = "event-manager"
CHANNEL = "streamer-calendar"  # Logical key of #streamer-schedule.
HEADER = "# 📅 Streamer Schedule"
LIMIT = 1990
OLD_HEADER = "# 📅 Streamer Calendar"  # Until 2026-12-22.


def channel_key(guild_id):
    return f"managed_channel:{guild_id}:{CHANNEL}"


def message_key(guild_id):
    return f"stream_schedule_message:{guild_id}"


def digest_key(guild_id):
    return f"stream_schedule_digest:{guild_id}"


def channel(guild):
    raw = db.get_setting(channel_key(guild.id))
    found = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return found if isinstance(found, discord.TextChannel) else None


def slots(guild, cards):
    """Official public events whose organizer currently holds the Streamer role."""
    from services.streamer_area import is_slot
    return sorted((card for card in cards.values() if is_slot(guild, card)),
                  key=lambda card: (card.start_at, card.event_id))


def repeat_days(snapshot):
    """Repeat weekdays per event; the first session may be on another day."""
    return {event["id"]: sorted(int(day) for day in event["config"].get("weekdays") or ())
            for event in snapshot["events"]}


def render(guild, slot_cards, *, links=None, guide=None, applications="the applications board", days=None):
    from services.event_languages import flags
    links, days = links or {}, days or {}
    lines = [HEADER, "",
             "Our streamers play **with** the community. Every slot is a regular event: "
             "join it, get a reminder and hop into voice when the stream starts.", ""]
    if not slot_cards:
        lines.append("No streamer slots yet. Check back soon.")
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    footer = ["", f"**Want to stream here?** Press **Join as a Streamer** in {applications}. Streamers request "
              "their slot in " + (guide.mention if guide else "the streamer guide") + "."]
    # Whole lines only: cutting the text would break a Join link and drop the footer.
    room = LIMIT - len("\n".join(lines + footer)) - 60
    shown = 0
    for card in slot_cards:
        repeats = days.get(card.event_id) or [datetime.fromtimestamp(card.start_at, tz=_tz()).weekday()]
        day = "Every day" if len(repeats) == 7 else " + ".join(weekdays[index] for index in repeats)
        title = discord.utils.escape_markdown(discord.utils.escape_mentions(card.title))[:80]
        game = discord.utils.escape_markdown(discord.utils.escape_mentions(card.game or ""))[:60]
        repeat = "every week" if card.recurring else "once"
        line = (f"**{day if card.recurring else 'Next'} · <t:{card.start_at}:t>** · 🎥 <@{card.owner_id}> · {title}"
                + (f" {flags(card.languages)}" if card.languages else "")
                + (f" ({game})" if game else "")
                + f"\n↳ next <t:{card.start_at}:R>, {repeat}")
        if card.event_id in links:
            line += f" · [Join]({links[card.event_id]})"
        if len(line) + 1 > room:
            break
        room -= len(line) + 1
        shown += 1
        lines.append(line)
    if shown < len(slot_cards):
        lines.append(f"… and {len(slot_cards) - shown} more")
    return "\n".join(lines + footer)


def _tz():
    from services.lfg_service import SERVER_TZ
    return SERVER_TZ


def card_links(guild):
    from services import public_event_cards as cards
    result = {}
    for event_id, state in cards.records(guild.id).items():
        channel_id, message_id = state.get("channelId"), state.get("messageId")
        if type(channel_id) is int and type(message_id) is int:
            result[event_id] = f"https://discord.com/channels/{guild.id}/{channel_id}/{message_id}"
    return result


async def sync(runtime, guild):
    """Refresh the schedule post when its content changed. No-op without a channel."""
    tenants.require_guild(guild.id)
    target = channel(guild)
    if target is None:
        return None
    from hosts.gamerhq.event_cutover import owns_events
    from services import public_event_cards as cards
    if not (runtime.registry.contains(SKILL) and owns_events(guild.id)
            and await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
            and runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)):
        return None
    snapshot = await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
                                             contract_id="event-manager.list.v1", payload={})
    from services import streamer_area
    # The request button is in #streamer-guide; the lounge is only the fallback without it.
    guide = streamer_area.channel(guild, streamer_area.GUIDE) or streamer_area.forum(guild)
    try:
        links = card_links(guild)
    except Exception:
        links = {}
    from services.event_languages import attach
    from services.welcome_post import link
    slot_cards = [attach(guild.id, card) for card in slots(guild, cards.project(snapshot))]
    content = render(guild, slot_cards, links=links, guide=guide, applications=link(guild, "applications"),
                     days=repeat_days(snapshot))
    stamp = hashlib.sha256(f"{target.id}:{content}".encode()).hexdigest()
    if db.get_setting(digest_key(guild.id)) == stamp and db.get_setting(message_key(guild.id)):
        return "UNCHANGED"
    await upsert_fixed_message(target, setting_key=message_key(guild.id), content=content, pin=True,
                               recover_match=lambda message: (message.content or "").startswith((HEADER, OLD_HEADER)),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(digest_key(guild.id), stamp)
    return "PUBLISHED"
