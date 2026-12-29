"""Where temporary event voice rooms live and who sees them (owner 2026-12-29).

A room opens under **Create Voice**. Everyone sees the room of a public event, but
only its players and staff can connect; a private event's room stays hidden.
Discord shows no custom message on a locked channel and does not tell the bot
about the attempt, so the channel status names the way in.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import discord

from database import db

log = logging.getLogger(__name__)
SKILL = "event-manager"
ROOM_RIGHTS = ("view_channel", "manage_channels")


def _create_voice_category(guild):
    from services.shared_event_category import configured_parents, voice_parent
    try:
        parent = voice_parent(guild, configured_parents(guild))
    except (ValueError, TypeError):
        return None
    if parent is None or guild.me is None:
        return None
    rights = parent.permissions_for(guild.me)
    return parent if all(getattr(rights, flag) for flag in ROOM_RIGHTS) else None


def parent_ids(guild, policy):
    """Accepted categories, the one for new rooms first.

    Rooms opened before the change, or while Create Voice was unavailable, stay
    valid in the Event Manager's own category until they are empty.
    """
    found = _create_voice_category(guild)
    configured = (policy.get("voiceCategoryId"), policy.get("categoryId"))
    return tuple(dict.fromkeys(([found.id] if found else []) + [int(raw) for raw in configured if raw]))


def is_public(guild_id, key):
    """Only a readable, active, public event opens its room to view; anything else stays hidden."""
    parts = key.split(":")
    if parts[0] != "voice" or len(parts) not in (2, 3):
        return False
    try:
        with db.connect() as conn:
            row = conn.execute("SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?",
                               (guild_id, SKILL, "event.v2:" + parts[1])).fetchone()
        event = json.loads(row[0]) if row else {}
        return event["status"] == "active" and event["config"]["visibility"] == "public"
    except (sqlite3.Error, KeyError, TypeError, ValueError):
        return False


def closed_to_everyone(overwrite):
    """Nobody gets in through @everyone, whether the room is shown or hidden."""
    return overwrite.view_channel is False or (overwrite.view_channel is True and overwrite.connect is False)


def staff_roles(guild):
    from services.onboarding_service import is_staff
    return [role for role in guild.roles if is_staff(role)]


async def _set(channel, target, reason, **fields):
    overwrite = channel.overwrites_for(target)
    if all(getattr(overwrite, field) is value for field, value in fields.items()):
        return
    overwrite.update(**fields)
    await channel.set_permissions(target, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)


async def show_locked(guild, channel):
    """Everyone sees the room, only staff (and the players, granted one by one) connect."""
    # The bot first: without its own Connect, Discord also withholds Manage Channels from it.
    for target in (guild.me, *staff_roles(guild)):
        await _set(channel, target, "Event voice for players and staff", view_channel=True, connect=True)
    await _set(channel, guild.default_role, "Event voice visible, players only", view_channel=True, connect=False)


async def hide(guild, channel):
    """The event is no longer public: undo show_locked."""
    await _set(channel, guild.default_role, "Event is private", view_channel=False, connect=None)
    for role in staff_roles(guild):
        await _set(channel, role, "Event is private", view_channel=None, connect=None)


def hint(guild):
    raw = db.get_setting(f"managed_channel:{guild.id}:public-events")
    board = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return "🔒 Join the event first" + (f" in #{board.name.split('・')[-1]}" if board is not None else "")


async def show_hint(guild, channel, state):
    """Set the status when the room opens and once more when the first player is in it.

    Never repeated after that, so players may write their own status. The hint is
    a convenience: a missing right must not keep players out of their room.
    """
    stage = "occupied" if channel.members else "empty"
    if state.get("hint") in (stage, "occupied"):
        return
    state["hint"] = stage
    try:
        await channel.edit(status=hint(guild), reason="Event voice hint")
    except (discord.HTTPException, OSError, TimeoutError) as error:
        log.warning("Event voice hint unavailable guild=%s error=%s code=%s", guild.id, type(error).__name__,
                    getattr(error, "code", None))
