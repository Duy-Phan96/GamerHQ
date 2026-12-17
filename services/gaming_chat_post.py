"""Recurring "find teammates" reminder in #gaming-chat (owner wish 2026-12-17).

Server Structure creates ``#gaming-chat`` in GAMES. When the Recurring Posts
Skill is enabled, the same Apply Template follow-up adds one daily reminder
there that tells members to ping a game role or people to find teammates.

Idempotent: the post is created at most once per server (setting
``gaming_chat_post:<guild>``); an owner who edits, pauses or deletes it in
*Recurring Posts* keeps that decision. An existing post in the channel is
adopted instead of adding a second one.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping

from database import db

log = logging.getLogger(__name__)

SKILL = 'recurring-posts'
LIST_API = 'recurring-posts.list.v1'
CREATE_API = 'recurring-posts.create.v1'
NAME = 'Find teammates'
SCHEDULE = {'type': 'daily', 'hour': 18, 'minute': 0, 'timezone': 'Europe/Berlin'}


def setting_key(guild):
    return f'gaming_chat_post:{guild.id}'


def content(guild):
    from services.community_structure_service import core_channel
    try:
        games = core_channel(guild, 'choose-your-games')
    except Exception:
        games = None
    where = f'<#{games.id}>' if games is not None else '#choose-your-games'
    return ('🎮 **Looking for teammates?**\n'
            'Write here what you want to play and ping the game role (for example @Valorant) '
            'or the people you usually play with.\n'
            f'-# Want to be pinged for your games? Pick them in {where}. Please no ping spam.')


def _channel(guild):
    from services.community_structure_service import core_channel
    try:
        return core_channel(guild, 'gaming-chat')
    except Exception:
        return None


async def _enabled(runtime, guild):
    if runtime is None:
        return False
    status = await runtime.status(guild_id=guild.id, skill_id=SKILL)
    return bool(getattr(status, 'installed', False) and getattr(status, 'enabled', False))


async def _existing(runtime, guild, channel, actor_id):
    response = await runtime.call_management(guild_id=guild.id, skill_id=SKILL, contract_id=LIST_API,
                                             payload={}, actor_id=actor_id)
    posts = response.get('posts', ()) if isinstance(response, Mapping) else ()
    for post in posts:
        try:
            if isinstance(post, Mapping) and int(post.get('channelId', 0)) == channel.id:
                return str(post.get('id') or 'existing')
        except (TypeError, ValueError):
            continue
    return None


async def pending(guild, bot):
    """Read-only: the follow-up note for the template preview, or None."""
    if db.get_setting(setting_key(guild)):
        return None
    channel = _channel(guild)
    runtime = getattr(bot, 'skill_runtime', None)
    if channel is None or not await _enabled(runtime, guild):
        return None
    if await _existing(runtime, guild, channel, guild.owner_id):
        return None
    return 'Gaming chat: add the daily "Find teammates" recurring post (18:00 Europe/Berlin)'


async def ensure(guild, bot, actor_id, changed, failed):
    """Template follow-up. Never raises; reports into changed/failed."""
    try:
        if db.get_setting(setting_key(guild)):
            return
        channel = _channel(guild)
        runtime = getattr(bot, 'skill_runtime', None)
        if channel is None or not await _enabled(runtime, guild):
            return
        existing = await _existing(runtime, guild, channel, actor_id)
        if existing:
            db.set_setting(setting_key(guild), existing)
            return
        response = await runtime.call_management(
            guild_id=guild.id, skill_id=SKILL, contract_id=CREATE_API, actor_id=actor_id,
            payload={'name': NAME, 'channelId': channel.id, 'content': content(guild), 'schedule': dict(SCHEDULE)})
        post = response.get('post') if isinstance(response, Mapping) else None
        post_id = post.get('id') if isinstance(post, Mapping) else None
        db.set_setting(setting_key(guild), str(post_id or 'created'))
        changed.append(f'[GAMING CHAT] Daily "{NAME}" recurring post in #{channel.name} (18:00 Europe/Berlin)')
    except Exception as error:
        log.warning('Gaming chat recurring post failed guild=%s (%s)', guild.id, type(error).__name__)
        failed.append('[GAMING CHAT] The "Find teammates" recurring post could not be created; '
                      'add it in Skills → Recurring Posts.')
