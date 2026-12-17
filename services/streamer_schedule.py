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
CHANNEL = "stream-schedule"
CHANNEL_NAME = "📅・stream-schedule"
HEADER = "# 📅 Stream Schedule"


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


def streamer_role_id(guild):
    raw = db.get_setting(f"managed_role:{guild.id}:streamer")
    return int(raw) if raw and raw.isdecimal() else None


def slots(guild, cards):
    """Official public events whose organizer currently holds the Streamer role."""
    role_id = streamer_role_id(guild)
    if role_id is None:
        return []
    result = []
    for card in cards.values():
        if not card.official or not str(card.owner_id).isdecimal():
            continue
        member = guild.get_member(int(card.owner_id))
        if member is None or not any(role.id == role_id for role in member.roles):
            continue
        result.append(card)
    return sorted(result, key=lambda card: (card.start_at, card.event_id))


def render(guild, slot_cards, *, links=None, create_event=None):
    links = links or {}
    lines = [HEADER, "",
             "Our streamers play **with** the community. Every slot is a regular event: "
             "join it, get a reminder and hop into voice when the stream starts.", ""]
    if not slot_cards:
        lines.append("No streamer slots yet. Check back soon.")
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    for card in slot_cards[:20]:
        day = weekdays[datetime.fromtimestamp(card.start_at, tz=_tz()).weekday()]
        title = discord.utils.escape_markdown(discord.utils.escape_mentions(card.title))[:80]
        game = discord.utils.escape_markdown(discord.utils.escape_mentions(card.game or ""))[:60]
        repeat = "every week" if card.recurring else "once"
        line = (f"**{day if card.recurring else 'Next'} · <t:{card.start_at}:t>** · 🎥 <@{card.owner_id}> · {title}"
                + (f" ({game})" if game else "")
                + f"\n↳ next <t:{card.start_at}:R>, {repeat}")
        if card.event_id in links:
            line += f" · [Join]({links[card.event_id]})"
        lines.append(line)
    lines += ["", "**Streamer and want your own slot?** "
              + (f"Press **Create Event** in {create_event.mention}" if create_event else "Press **Create Event**")
              + " and send the short slot request. The event team sets it up and hands it to you."]
    return "\n".join(lines)[:1990]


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
    from services.community_structure_service import core_channel
    try:
        create_event = core_channel(guild, "create-event")
    except Exception:
        create_event = None
    try:
        links = card_links(guild)
    except Exception:
        links = {}
    content = render(guild, slots(guild, cards.project(snapshot)), links=links, create_event=create_event)
    stamp = hashlib.sha256(f"{target.id}:{content}".encode()).hexdigest()
    if db.get_setting(digest_key(guild.id)) == stamp and db.get_setting(message_key(guild.id)):
        return "UNCHANGED"
    await upsert_fixed_message(target, setting_key=message_key(guild.id), content=content, pin=True,
                               recover_match=lambda message: (message.content or "").startswith(HEADER),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(digest_key(guild.id), stamp)
    return "PUBLISHED"


def read_only_overwrites(guild, category=None):
    from services.onboarding_service import is_staff
    base = dict(category.overwrites) if category else {}
    base[guild.default_role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
        send_messages=False, add_reactions=True, create_public_threads=False, create_private_threads=False,
        send_messages_in_threads=False)
    base[guild.me] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
        send_messages=True, embed_links=True, manage_messages=True)
    for role in guild.roles:
        if is_staff(role):
            base[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
    return base


async def setup(guild):
    """Owner/admin action: ensure the Streamer role and the schedule channel. Idempotent."""
    tenants.require_guild(guild.id)
    from services import streamer_hub_service as hub
    from services.onboarding_service import alias
    from services.server_service import ServerMessageError
    role = await hub.ensure_role(guild)
    existing = channel(guild)
    if existing is not None:
        return role, existing, False
    named = [c for c in guild.text_channels if alias(c.name) == CHANNEL]
    if len(named) > 1:
        raise ServerMessageError("Several stream-schedule channels exist. Remove the extra one, then run setup again.")
    if named:
        found = named[0]
        if found.overwrites_for(guild.default_role).view_channel is False:
            raise ServerMessageError("The existing stream-schedule channel is private. Review it before linking.")
        db.set_setting(channel_key(guild.id), found.id)
        return role, found, False
    from services.community_structure_service import core_category
    category = core_category(guild, "events")
    created = await guild.create_text_channel(CHANNEL_NAME, category=category,
        overwrites=read_only_overwrites(guild, category), reason="GamerHQ Streamer Hub schedule")
    db.set_setting(channel_key(guild.id), created.id)
    return role, created, True
