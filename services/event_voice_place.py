"""Host-only fixed meeting place for an event (an existing voice channel).

The Event Manager Skill stays the authority for the event itself. A fixed
place is a presentation choice on top: cards, reminders and the Join Event
Voice button point to an existing voice channel such as "Chill Lounge"
instead of a temporary event voice. The place is not private; members who
can see the channel can join it.
"""
from __future__ import annotations

import sqlite3

import discord

from database import db, tenants

VOICE_TYPES = (discord.ChannelType.voice, discord.ChannelType.stage_voice)


def key(guild_id, event_id):
    return f"event_voice_place:{guild_id}:{event_id}"


def get(guild_id, event_id):
    tenants.require_guild(guild_id)
    try:
        raw = db.get_setting(key(guild_id, event_id)) or ""
    except sqlite3.Error:
        return None  # presentation hint only; the temporary event voice stays the default
    return int(raw) if raw.isdecimal() and 0 < int(raw) < 2**64 else None


def set_place(guild_id, event_id, channel_id):
    tenants.require_guild(guild_id)
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("Invalid event identity.")
    db.set_setting(key(guild_id, event_id), str(int(channel_id)) if channel_id else "")


def resolve(guild, event_id):
    """Return the stored voice channel only while it still exists in this guild."""
    channel_id = get(guild.id, event_id)
    if channel_id is None:
        return None
    channel = guild.get_channel(channel_id)
    if (not isinstance(channel, (discord.VoiceChannel, discord.StageChannel))
            or getattr(getattr(channel, "guild", None), "id", None) != guild.id):
        return None
    return channel


def url(guild_id, channel_id):
    return f"https://discord.com/channels/{guild_id}/{channel_id}"
