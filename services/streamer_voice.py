"""Voice only for streamers and staff (owner 2026-12-24), part of 🎥 STREAMERS.

- **🔊 Streamer Lounge**: one fixed voice room.
- **➕ Create Streamer Voice**: joining it opens an own temporary room, with the same controls
  as every Create Voice room (`#manage-voice`), deleted when it is empty (cogs/voice.py).

Rooms copy the rights of the generator, not of the category: STREAMERS itself is public.
"""
from __future__ import annotations

import discord

from database import db
from services import streamer_area as area
from services.server_service import ServerMessageError

LOUNGE = 'streamer-voice-lounge'
CREATE = 'streamer-create-voice'
CHANNELS = {LOUNGE: '🔊 Streamer Lounge', CREATE: '➕ Create Streamer Voice'}


def channel(guild, name):
    raw = db.get_setting(area.channel_key(guild.id, name))
    found = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return found if isinstance(found, discord.VoiceChannel) else None


def generator(guild):
    """The reviewed entry, only while its category still belongs to the Streamer area."""
    if not area.active(guild):
        return None
    found, parent = channel(guild, CREATE), area.category(guild)
    return found if found is not None and parent is not None and found.category_id == parent.id else None


def member_overwrite():
    return discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)


def overwrites(guild, streamer_role, current=None):
    """Merge our targets into the existing overwrites; unrelated entries are kept."""
    result = dict(current or {})
    result[guild.default_role] = discord.PermissionOverwrite(view_channel=False, connect=False)
    result[streamer_role] = member_overwrite()
    for staff in area._staff_roles(guild):
        result[staff] = member_overwrite()
    result[guild.me] = discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True,
                                                   move_members=True)
    return result


async def ensure(guild, parent, streamer_role, changed):
    for name, label in CHANNELS.items():
        found = channel(guild, name)
        if found is None:
            named = [c for c in guild.channels if isinstance(c, discord.VoiceChannel)
                     and c.name == label and not db.get_temp_voice(c.id)]
            if len(named) > 1:
                raise ServerMessageError(f'Several voice channels are named {label}; review manually.')
            if named and named[0].category_id != parent.id:
                raise ServerMessageError(f'{label} exists outside STREAMERS; move it there or rename it.')
            if named:
                found = named[0]
            else:
                found = await guild.create_voice_channel(
                    label, category=parent, overwrites=overwrites(guild, streamer_role),
                    reason='GamerHQ Streamer Hub')
                changed.append(f'[STREAMERS] ✅ Created voice channel {label} (streamers and staff only)')
            db.set_setting(area.channel_key(guild.id, name), found.id)
        rights = overwrites(guild, streamer_role, found.overwrites)
        if found.overwrites != rights:
            from services.channel_change_service import edit
            await edit(found, overwrites=rights, reason='GamerHQ Streamer Hub access')


def missing(guild):
    return [label for name, label in CHANNELS.items() if channel(guild, name) is None]


# ---------------------------------------------------------------- temporary rooms

def room_key(channel_id):
    return f'temp_voice_streamer:{channel_id}'


def is_room(channel_id):
    return db.get_setting(room_key(channel_id)) == '1'


def is_grant(channel_obj, overwrite):
    """The streamer role's own access: exact on both channels, never more than that in a room."""
    guild = channel_obj.guild
    if any(found is not None and found.id == channel_obj.id for found in (channel(guild, n) for n in CHANNELS)):
        return overwrite == member_overwrite()
    if not is_room(channel_obj.id) or not db.get_temp_voice(channel_obj.id):
        return False
    # Lock and Make Private take rights away in a room; more than ours is never accepted.
    return not overwrite.pair()[0].value & ~member_overwrite().pair()[0].value
