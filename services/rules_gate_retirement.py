"""Remove what the dropped rules gate and tutorial left in Discord (owner 2026-12-23).

The gate was tried on Staging only. **Apply Template** deletes its two roles and
``#tutorial``. Only resources whose ID the bot stored when it set them up are touched,
and only while they still look like the bot's own: a role without permissions, a
channel in which nobody but the bot has written. Deleting a role also removes it from
its members and from all channel permissions. Nothing here creates anything.
"""
from __future__ import annotations

import logging

import discord

from database import db
from services.onboarding_service import alias

log = logging.getLogger(__name__)

ROLES = {'rules-pending': '📜 Rules Pending', 'new-member': '🌱 New Member'}
CHANNEL = 'tutorial'
REASON = 'GamerHQ rules gate and tutorial dropped'


def _role_key(guild, key):
    return f'managed_role:{guild.id}:{key}'


def _channel_key(guild):
    return f'managed_channel:{guild.id}:{CHANNEL}'


def _stored(key, lookup):
    raw = db.get_setting(key)
    return lookup(int(raw)) if raw and str(raw).isdigit() else None


def _roles(guild):
    for key, name in ROLES.items():
        role = _stored(_role_key(guild, key), guild.get_role)
        if role is not None:
            yield key, name, role


def _channel(guild):
    channel = _stored(_channel_key(guild), guild.get_channel)
    return channel if channel is not None and channel in guild.text_channels else None


def pending(guild):
    notes = [f'Dropped rules gate: delete role {role.name} ({len(role.members)} members lose it)'
             for _, _, role in _roles(guild)]
    channel = _channel(guild)
    if channel is not None:
        notes.append(f'Dropped tutorial: delete #{channel.name}')
    return notes


async def ensure(guild, changed, failed):
    """Template step. Never raises; reports into changed/failed."""
    # The old switch must not come back to life with an older image.
    if db.get_setting(f'newcomer_gate:{guild.id}'):
        db.set_setting(f'newcomer_gate:{guild.id}', '')
    for key, name, role in list(_roles(guild)):
        if role.managed or role.permissions.value or alias(role.name) != alias(name):
            failed.append(f'[RULES GATE] Role {role.name} was changed by hand; delete it yourself if you do not need it.')
            continue
        try:
            await role.delete(reason=REASON)
        except discord.HTTPException:
            log.warning('Rules gate role not deleted guild=%s key=%s', guild.id, key, exc_info=True)
            failed.append(f'[RULES GATE] Could not delete role {role.name}; check the bot role position.')
            continue
        db.set_setting(_role_key(guild, key), '')
        changed.append(f'[RULES GATE] Deleted role {role.name}')
    channel = _channel(guild)
    if channel is None:
        return
    try:
        foreign = alias(channel.name) != CHANNEL
        async for message in channel.history(limit=None):
            foreign = foreign or guild.me is None or message.author.id != guild.me.id
            if foreign:
                break
        if foreign:
            failed.append(f'[RULES GATE] #{channel.name} was renamed or has messages from others; '
                          'delete it yourself if you do not need it.')
            return
        await channel.delete(reason=REASON)
    except discord.HTTPException:
        log.warning('Tutorial channel not deleted guild=%s', guild.id, exc_info=True)
        failed.append(f'[RULES GATE] Could not delete #{channel.name}; check the bot permissions.')
        return
    db.set_setting(_channel_key(guild), '')
    db.set_setting(f'newcomer_panel:{guild.id}', '')
    changed.append(f'[RULES GATE] Deleted #{channel.name}')
