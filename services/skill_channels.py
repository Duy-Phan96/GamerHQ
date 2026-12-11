"""Host-owned, tenant-scoped discovery of Discord message destinations.

Use a request-local REST inventory, not @everyone visibility or a long-lived
Gateway cache. Never edit Discord permissions here.
"""
from copy import copy
from dataclasses import dataclass

import discord

from database import tenants
from services import channel_inventory
from services.discord_permissions import permission_guild, missing, permission_names
from services.operation_context import read_once, gather_reads
from skill_runtime.contracts.errors import HostPermissionDeniedError, ResourceNotFoundError, TransientHostError

MESSAGE_PERMISSIONS = ('view_channel', 'send_messages')


@dataclass(frozen=True)
class MessageChannel:
    id: int
    name: str
    category: str
    private: bool


def is_message_channel(channel):
    return getattr(channel, 'type', None) in (discord.ChannelType.text, discord.ChannelType.news)


def _same_guild(resource, guild):
    return getattr(getattr(resource, 'guild', None), 'id', None) == guild.id


async def _snapshot(guild, actor_id=None, channel_id=None):
    tenants.require_guild(guild.id)
    bot = guild.me
    if bot is None:
        raise HostPermissionDeniedError('Bot membership could not be verified.')
    reads = [
        read_once(('roles', guild.id), guild.fetch_roles),
        read_once(('skill-channel-member', guild.id, bot.id), lambda: guild.fetch_member(bot.id)),
        (read_once(('skill-channels', guild.id), lambda: channel_inventory.fetch(guild)) if channel_id is None else
         read_once(('skill-channel', guild.id, channel_id), lambda: guild.fetch_channel(channel_id))),
    ]
    if actor_id is not None:
        reads.append(read_once(('skill-channel-member', guild.id, actor_id), lambda: guild.fetch_member(actor_id)))
    try:
        roles, member, channels, *actors = await gather_reads(reads)
    except (discord.Forbidden, discord.NotFound, discord.InvalidData) as exc:
        raise HostPermissionDeniedError('Channel or membership is not available in this server.') from exc
    except (discord.HTTPException, TimeoutError) as exc:
        raise TransientHostError('Discord channel permissions could not be verified. Retry.') from exc
    role_map = {role.id: role for role in roles}
    if guild.id not in role_map or not _same_guild(member, guild) or member.id != bot.id:
        raise HostPermissionDeniedError('Bot membership or role inventory could not be verified.')
    actor = actors[0] if actors else None
    if actor_id is not None and (not _same_guild(actor, guild) or actor.id != actor_id):
        raise HostPermissionDeniedError('Discord management access is required.')
    scope = permission_guild(guild, role_map.get)
    member = copy(member)
    member.guild = scope
    if actor is not None:
        actor = copy(actor)
        actor.guild = scope
        if not (actor.guild_permissions.administrator or actor.guild_permissions.manage_guild):
            raise HostPermissionDeniedError('Discord management access is required.')
    channels = [channels] if channel_id is not None else channels
    return scope, member, actor, [channel for channel in channels if _same_guild(channel, guild)]


def _effective(channel, scope, subject):
    detached = copy(channel)
    detached.guild = scope
    return detached.permissions_for(subject)


def _eligible(channel, scope, bot, actor):
    return (is_message_channel(channel)
            and not missing(_effective(channel, scope, bot), MESSAGE_PERMISSIONS)
            and (actor is None or _effective(channel, scope, actor).view_channel))


async def message_channels(guild, *, actor_id):
    """Return only authorized, sendable text/news channels; no hidden metadata."""
    if actor_id is None:
        raise HostPermissionDeniedError('Discord management access is required.')
    scope, bot, actor, channels = await _snapshot(guild, actor_id)
    categories = {channel.id: channel for channel in channels if channel.type == discord.ChannelType.category}
    choices = []
    for channel in channels:
        if not _eligible(channel, scope, bot, actor):
            continue
        category = categories.get(channel.category_id)
        category_name = (category.name if category is not None and
                         _effective(category, scope, actor).view_channel else '')
        private = not _effective(channel, scope, scope.default_role).view_channel
        choices.append(MessageChannel(channel.id, channel.name, category_name, private))
    return tuple(sorted(choices, key=lambda value: (value.category.casefold(), value.name.casefold(), value.id)))


async def require_message_channel(guild, *, channel_id, actor_id=None, embed=False):
    """Revalidate a destination by ID; never trust a previously displayed option."""
    scope, bot, actor, channels = await _snapshot(guild, actor_id, channel_id)
    channel = next((item for item in channels if item.id == channel_id), None)
    if channel is None or not is_message_channel(channel):
        raise ResourceNotFoundError('Choose a text or announcement channel in this server.')
    if actor is not None and not _effective(channel, scope, actor).view_channel:
        raise HostPermissionDeniedError('This destination is not available to the current manager.')
    flags = (*MESSAGE_PERMISSIONS, 'embed_links') if embed else MESSAGE_PERMISSIONS
    absent = missing(_effective(channel, scope, bot), flags)
    if absent:
        raise HostPermissionDeniedError('Bot channel permissions are missing: ' + permission_names(absent) + '.')
    return channel


async def require_readable_text_channel(guild, *, channel_id):
    scope, bot, _, channels = await _snapshot(guild, channel_id=channel_id)
    channel = next((item for item in channels if item.id == channel_id), None)
    if channel is None or not is_message_channel(channel):
        raise ResourceNotFoundError('Discord channel was not found in this server.')
    if not _effective(channel, scope, bot).view_channel:
        raise HostPermissionDeniedError('Bot channel permission View Channel is missing.')
    return channel


async def visible_channel_resources(guild, *, actor_id):
    """Actor-aware projection for generic management clients, not send-only fields."""
    if actor_id is None:
        raise HostPermissionDeniedError('Discord management access is required.')
    scope, bot, actor, channels = await _snapshot(guild, actor_id)
    visible = {}
    for channel in channels:
        bot_rights = _effective(channel, scope, bot)
        if bot_rights.view_channel and _effective(channel, scope, actor).view_channel:
            visible[channel.id] = (channel, bot_rights)
    result = []
    for channel, rights in visible.values():
        category = visible.get(getattr(channel, 'category_id', None))
        result.append({
            'id': str(channel.id),
            'name': str(channel.name),
            'kind': str(channel.type),
            'position': int(channel.position),
            'categoryId': str(category[0].id) if category else None,
            'categoryName': str(category[0].name) if category else None,
            'private': not _effective(channel, scope, scope.default_role).view_channel,
            'canSendMessages': is_message_channel(channel) and not missing(rights, MESSAGE_PERMISSIONS),
        })
    return sorted(result, key=lambda item: (item['categoryName'] or '', item['position'], item['name'].lower()))
