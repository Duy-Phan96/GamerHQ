"""Recurring "find teammates" reminder in #gaming-chat (owner wish 2026-12-17).

Server Structure creates ``#gaming-chat`` in COMMUNITY after ``#general``; an
older copy in GAMES is moved there once by Apply Template (owner wish
2026-12-17). When the Recurring Posts Skill is enabled, the same follow-up adds
one daily reminder there that tells members how to find teammates.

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
GET_API = 'recurring-posts.get.v1'
UPDATE_API = 'recurring-posts.update.v1'
NAME = 'Find teammates'
SCHEDULE = {'type': 'daily', 'hour': 18, 'minute': 0, 'timezone': 'Europe/Berlin'}


def setting_key(guild):
    return f'gaming_chat_post:{guild.id}'


def _games_link(guild):
    from services.community_structure_service import core_channel
    try:
        games = core_channel(guild, 'choose-your-games')
    except Exception:
        games = None
    return f'<#{games.id}>' if games is not None else '#choose-your-games'


def content(guild):
    # Owner wording 2026-12-17 (friendlier ending 2026-12-18); the command instead of a ping since 2027-01-01,
    # because members cannot ping game roles and many games have none.
    return ('🎮 **Looking for someone to play with?**\n'
            'Type `/looking-for`, pick your game and how long you want to play. I post it and ping the players. '
            'No channel for your game? Just type its name, every game on Steam works.\n'
            f'-# Tip: pick your games in {_games_link(guild)} to get pinged when someone is looking.\n'
            '-# Talking about one game only? Use its own channel, that is also where its updates are posted.')


def _previous_contents(guild):
    """Earlier default texts; a post still showing one of them is updated, owner edits are kept."""
    where = _games_link(guild)
    return {('🎮 **Looking for someone to play with?**\n'
             'Ping the game role here (for example @Valorant) and add a few details: '
             'mode, rank and when you want to play.\n'
             f'-# Tip: pick your games in {where} to get pinged when someone is looking. '
             'Please use pings with care.\n'
             '-# Talking about one game only? Use its own channel, that is also where its updates are posted.'),
            ('🎮 **Looking for someone to play with?**\n'
             'Ping the game role here (for example @Valorant) and add a few details: '
             'mode, rank and when you want to play.\n'
             f'-# Tip: pick your games in {where} to get pinged when someone is looking. '
             'Please use pings with care.'),
            ('🎮 **Looking for teammates?**\n'
             'Write here what you want to play and ping the game role (for example @Valorant) '
             'or the people you usually play with.\n'
             f'-# Want to be pinged for your games? Pick them in {where}. Please no ping spam.'),
            ('🎮 **This is the place to find teammates.**\n'
             'Ping the game role here (for example @Valorant) and write what you want to play '
             '(game, mode, rank and when), so nobody has to ask.\n'
             f'-# Want to be pinged for your games? Pick them in {where}. Please no ping spam.')}


def _channel(guild):
    from services.community_structure_service import core_channel
    try:
        return core_channel(guild, 'gaming-chat')
    except Exception:
        return None


def _community(guild):
    from services.community_structure_service import core_category
    try:
        return core_category(guild, 'community')
    except Exception:
        return None  # Conflicting identities: never guess a destination.


def _misplaced(guild, channel):
    """Only a copy in GAMES moves; any other owner placement is kept."""
    from services.community_structure_service import alias
    category = getattr(channel, 'category', None)
    community = _community(guild)
    return (community is not None and category is not None and category.id != community.id
            and alias(category.name) in {'games', 'gaming'})


async def _move_to_community(guild, channel, changed):
    community = _community(guild)
    from services.community_structure_service import alias
    general = next((c for c in getattr(community, 'text_channels', ()) if alias(c.name) == 'general'), None)
    options = {'category': community, 'sync_permissions': False, 'reason': 'GamerHQ gaming chat placement'}
    if general is not None and isinstance(getattr(general, 'position', None), int):
        options['position'] = general.position + 1
    await channel.edit(**options)
    changed.append(f'[GAMING CHAT] Moved #{channel.name} to COMMUNITY (after #general)')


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
    """Read-only: follow-up notes for the template preview (possibly empty)."""
    notes = []
    channel = _channel(guild)
    if channel is None:
        return notes
    if _misplaced(guild, channel):
        notes.append('Gaming chat: move #gaming-chat to COMMUNITY (after #general)')
    if db.get_setting(setting_key(guild)):
        return notes
    runtime = getattr(bot, 'skill_runtime', None)
    if not await _enabled(runtime, guild) or await _existing(runtime, guild, channel, guild.owner_id):
        return notes
    notes.append('Gaming chat: add the daily "Find teammates" recurring post (18:00 Europe/Berlin)')
    return notes


async def ensure(guild, bot, actor_id, changed, failed):
    """Template follow-up. Never raises; reports into changed/failed."""
    channel = _channel(guild)
    if channel is not None and _misplaced(guild, channel):
        try:
            await _move_to_community(guild, channel, changed)
        except Exception as error:
            log.warning('Gaming chat move failed guild=%s (%s)', guild.id, type(error).__name__)
            failed.append('[GAMING CHAT] #gaming-chat could not be moved to COMMUNITY; check Manage Channels.')
    try:
        stored = db.get_setting(setting_key(guild))
        if stored:
            try:
                await _refresh_default_text(guild, bot, actor_id, stored, changed)
            except Exception as error:  # deleted or unavailable post: owner decision, keep quiet
                log.info('Gaming chat post text not refreshed guild=%s (%s)', guild.id, type(error).__name__)
            return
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


async def _refresh_default_text(guild, bot, actor_id, post_id, changed):
    """Update our own post to the current default wording, only while it is unedited."""
    runtime = getattr(bot, 'skill_runtime', None)
    if post_id in ('created', 'existing') or not await _enabled(runtime, guild):
        return
    response = await runtime.call_management(guild_id=guild.id, skill_id=SKILL, contract_id=GET_API,
                                             payload={'postId': post_id}, actor_id=actor_id)
    post = response.get('post') if isinstance(response, Mapping) else None
    if not isinstance(post, Mapping) or post.get('content') not in _previous_contents(guild):
        return
    payload = {'postId': post_id, 'name': post.get('name') or NAME, 'channelId': post.get('channelId'),
               'content': content(guild), 'schedule': dict(post.get('schedule') or SCHEDULE),
               'active': post.get('active', True)}
    await runtime.call_management(guild_id=guild.id, skill_id=SKILL, contract_id=UPDATE_API,
                                  payload=payload, actor_id=actor_id)
    changed.append(f'[GAMING CHAT] Updated the "{NAME}" post text')
