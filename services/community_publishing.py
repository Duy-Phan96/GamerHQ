"""Manual, actor-bound publishing to reviewed public community destinations.

No scheduler, managed pins or new grants. Persist a one-shot intent before a
Discord write; an ambiguous outcome is not automatically retried by this service.
"""
from copy import copy
from dataclasses import dataclass
from datetime import timedelta
import json
import logging
import time

import discord
from database import db, tenants
from services.discord_permissions import permission_guild, missing
from services.operation_context import read_scope, read_once, gather_reads
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
DESTINATIONS = {
    'general': ('community', False),
    'announcements': ('start-here', False),
    'discussions': ('community', True),
    'hobbies': ('community', True),
}
READ = ('view_channel', 'read_message_history')
WRITE = (*READ, 'send_messages')


@dataclass(frozen=True)
class Destination:
    channel: object
    forum: bool
    tags: tuple
    require_tag: bool
    can_poll: bool = False


def staff_authority(permissions):
    return permissions.administrator or permissions.manage_messages or permissions.manage_threads


def can_open(guild, actor):
    """Cheap entry guard only. Every actual preview/publish uses fresh REST proof."""
    if guild is None or actor is None or getattr(actor, 'bot', False):
        return False
    member = guild.get_member(actor.id)
    if member is None:
        from services.tenant_routing import verified_actor
        member = verified_actor(guild, actor)
    return bool(member and (member.id == guild.owner_id or staff_authority(member.guild_permissions)))


def _same_guild(resource, guild):
    return getattr(getattr(resource, 'guild', None), 'id', None) == guild.id


def _effective(channel, scope, subject):
    detached = copy(channel)
    detached.guild = scope
    return detached.permissions_for(subject)


def _mapping(guild, channel_id):
    from services.channel_change_service import removed
    from services.structure_adoption_service import channel_mapping
    logical = channel_mapping(guild, channel_id)
    if logical not in DESTINATIONS or removed(guild, logical):
        raise ServerMessageError('Choose a linked public Community forum, general or announcements channel.')
    parent, forum = DESTINATIONS[logical]
    raw = db.get_setting(f'managed_category:{guild.id}:{parent}')
    if not raw or not raw.isdecimal():
        raise ServerMessageError('Link the intended category in Server Structure first.')
    return int(raw), forum


async def destination(guild, actor_id, channel_id):
    """Fresh proof of the exact destination; only public text/threads or mapped forums."""
    tenants.require_guild(guild.id)
    if guild.me is None:
        raise ServerMessageError('Bot membership could not be verified.')
    try:
        with read_scope():
            roles, actor, bot, channel = await gather_reads([
                read_once(('roles', guild.id), guild.fetch_roles),
                read_once(('publisher-actor', actor_id), lambda: guild.fetch_member(actor_id)),
                read_once(('publisher-bot', guild.me.id), lambda: guild.fetch_member(guild.me.id)),
                read_once(('channel', channel_id), lambda: guild.fetch_channel(channel_id)),
            ])
            if not _same_guild(channel, guild) or channel.id != channel_id:
                raise ServerMessageError('Destination identity changed; open a fresh command.')
            forum = isinstance(channel, discord.ForumChannel)
            thread = isinstance(channel, discord.Thread)
            if thread and (channel.type not in (discord.ChannelType.public_thread, discord.ChannelType.news_thread)
                           or channel.archived or channel.locked):
                raise ServerMessageError('Only open public threads are supported.')
            if not (forum or thread or isinstance(channel, discord.TextChannel)):
                raise ServerMessageError('Use this command in a public text channel or open public thread.')
            if forum:
                parent_id, is_forum = _mapping(guild, channel_id)
                if not is_forum or channel.category_id != parent_id:
                    raise ServerMessageError('Forum mapping changed; open a fresh command.')
            elif thread:
                parent_id = channel.parent_id
            else:
                parent_id = channel.category_id
            parent = (await read_once(('channel', parent_id), lambda: guild.fetch_channel(parent_id))
                      if parent_id is not None else None)
            if parent_id is not None and (not _same_guild(parent, guild) or parent.id != parent_id):
                raise ServerMessageError('Destination parent could not be verified.')
            if thread:
                if not isinstance(parent, (discord.TextChannel, discord.ForumChannel)):
                    raise ServerMessageError('Thread parent is not supported.')
                category_id = parent.category_id
                category = (await read_once(('channel', category_id), lambda: guild.fetch_channel(category_id))
                            if category_id is not None else None)
                if category_id is not None and (not _same_guild(category, guild) or category.id != category_id
                                                or not isinstance(category, discord.CategoryChannel)):
                    raise ServerMessageError('Thread category could not be verified.')
            else:
                category = parent
                if category is not None and not isinstance(category, discord.CategoryChannel):
                    raise ServerMessageError('Destination category could not be verified.')
    except (discord.HTTPException, TimeoutError, discord.InvalidData):
        raise ServerMessageError('Destination or current permissions could not be verified.') from None
    role_map = {r.id: r for r in roles}
    if (guild.id not in role_map or not all(_same_guild(x, guild) for x in (actor, bot))
            or actor.id != actor_id or getattr(actor, 'bot', False) or bot.id != guild.me.id):
        raise ServerMessageError('Destination identity or membership changed; open a fresh command.')
    scope = permission_guild(guild, role_map.get)
    actor, bot = copy(actor), copy(bot)
    actor.guild = bot.guild = scope
    # Public threads inherit their parent's permission overwrites. Never join,
    # unlock, unarchive, or write to a private thread.
    effective_channel = parent if thread else channel
    actor_rights = _effective(effective_channel, scope, actor)
    if (actor.id != guild.owner_id and not staff_authority(actor.guild_permissions)
            or missing(actor_rights, READ)
            or actor.id != guild.owner_id and not staff_authority(actor_rights)):
        raise ServerMessageError('Current moderator access is required.')
    for resource in (effective_channel, category):
        if resource is not None and (resource.overwrites_for(scope.default_role).view_channel is False
                or not _effective(resource, scope, scope.default_role).view_channel):
            raise ServerMessageError('Private destinations are not supported by this publisher.')
    bot_rights = _effective(effective_channel, scope, bot)
    required_write = (*READ, 'send_messages_in_threads') if thread else WRITE
    if missing(bot_rights, required_write):
        raise ServerMessageError('GamerHQ needs View Channel, Read Message History and Send Messages (in Threads if applicable) here.')
    if forum and _mapping(guild, channel_id) != (parent_id, True):
        raise ServerMessageError('Destination mapping changed; open a fresh command.')
    tags = tuple(t for t in channel.available_tags if not t.moderated) if forum else ()
    required = bool(forum and channel.flags.require_tag)
    if required and not tags:
        raise ServerMessageError('The forum has no available non-moderated tag.')
    return Destination(channel, forum, tags, required, not forum and bot_rights.create_polls)


@dataclass(frozen=True)
class PollDraft:
    question: str
    answers: tuple[str, ...]
    hours: int = 24
    multiple: bool = False


def native_poll(target, draft):
    if target.forum or not target.can_poll:
        raise ServerMessageError('Native polls require Create Polls permission in a text channel or open public thread.')
    if not draft.question.strip() or _units(draft.question) > 300:
        raise ServerMessageError('Enter a poll question of 1–300 characters.')
    if not 2 <= len(draft.answers) <= 10 or any(not a.strip() or _units(a) > 55 for a in draft.answers):
        raise ServerMessageError('Enter 2–10 answers, one per line, up to 55 characters each.')
    if len({a.strip().casefold() for a in draft.answers}) != len(draft.answers):
        raise ServerMessageError('Poll answers must be distinct.')
    if type(draft.hours) is not int or not 1 <= draft.hours <= 168:
        raise ServerMessageError('Enter a duration between 1 and 168 hours.')
    poll = discord.Poll(question=draft.question.strip(), duration=timedelta(hours=draft.hours),
                        multiple=draft.multiple)
    for answer in draft.answers:
        poll.add_answer(text=answer.strip())
    return poll


def _units(value):
    return len(value.encode('utf-16-le')) // 2


def validate(target, content, title='', tag_ids=(), *, complete=True):
    if not isinstance(content, str) or not content.strip() or _units(content) > 2000:
        raise ServerMessageError('Enter 1–2000 Discord characters for the content.')
    if not target.forum:
        if title or tag_ids:
            raise ServerMessageError('Text posts do not have a forum title or tags.')
        return ()
    if not isinstance(title, str) or not title.strip() or _units(title) > 100:
        raise ServerMessageError('Enter a forum title of 1–100 characters.')
    if len(tag_ids) > 5 or len(set(tag_ids)) != len(tag_ids):
        raise ServerMessageError('Select up to five distinct forum tags.')
    current = {t.id: t for t in target.tags}
    if any(t not in current for t in tag_ids):
        raise ServerMessageError('A selected tag is no longer available. Open a fresh preview.')
    if complete and target.require_tag and not tag_ids:
        raise ServerMessageError('Select at least one forum tag.')
    return tuple(current[t] for t in tag_ids)


def _record_key(guild_id, intent_id):
    return f'community_publish:{guild_id}:{intent_id}'


def _reserve(guild_id, intent_id, actor_id, channel_id):
    tenants.require_guild(guild_id)
    record = dict(actorId=actor_id, channelId=channel_id, state='reserved', at=int(time.time()))
    with db.connect() as conn:
        result = conn.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                              (_record_key(guild_id, intent_id), json.dumps(record)))
        if result.rowcount != 1:
            raise ServerMessageError('This preview was already used. Check the destination before starting again.')
    return record


async def publish(guild, actor_id, channel_id, intent_id, content, title='', tag_ids=(), *, poll=None, expected_forum=None):
    target = await destination(guild, actor_id, channel_id)
    if expected_forum is not None and target.forum != expected_forum:
        raise ServerMessageError('Destination type changed; open a fresh command.')
    native = native_poll(target, poll) if poll is not None else None
    tags = validate(target, content, title, tag_ids) if native is None else ()
    record = _reserve(guild.id, intent_id, actor_id, channel_id)
    key = _record_key(guild.id, intent_id)
    try:
        if target.forum:
            result = await target.channel.create_thread(name=title.strip(), content=content,
                applied_tags=list(tags), allowed_mentions=discord.AllowedMentions.none(),
                reason='Confirmed community post')
            thread_id, message_id = result.thread.id, result.message.id
        else:
            kwargs = {'poll': native} if native is not None else {'content': content}
            result = await target.channel.send(**kwargs, allowed_mentions=discord.AllowedMentions.none())
            thread_id, message_id = None, result.id
        record.update(state='published', threadId=thread_id, messageId=message_id, kind='poll' if native is not None else 'post')
        db.set_setting(key, json.dumps(record))
    except Exception:
        # The request may already have reached Discord. No automatic application retry.
        # The reservation remains durable even if saving the receipt failed.
        log.warning('Community publish outcome unverified guild=%s actor=%s intent=%s',
                    guild.id, actor_id, intent_id)
        raise ServerMessageError('Delivery could not be confirmed. Check the destination; do not retry blindly.') from None
    link = f'https://discord.com/channels/{guild.id}/{thread_id or channel_id}/{message_id}'
    from services.server_log_service import emit
    audited = await emit(guild, f'community-publish:{intent_id}', 'Community post published',
        f'Actor: <@{actor_id}>\nDestination: <#{channel_id}>\n[View post]({link})', management=False)
    return link, audited
