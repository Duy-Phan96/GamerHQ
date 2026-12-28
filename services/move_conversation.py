"""Move messages to another public channel or forum: copy, verify, then delete (#658).

Discord has no native move. Copies are bot posts that show the writer's name,
picture and time. An original is deleted only after every copy was read back and
every original is still unchanged. No new permission, no webhook, no stored text.
"""
from dataclasses import dataclass, field
import io
import json
import logging
import time

import discord

from database import db, tenants
from services import community_publishing as posts
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
LIMIT = 25                          # options of one Discord select menu
MAX_BYTES = 25 * 1024 * 1024        # all files of one move together
STALE_AFTER = 60 * 60               # an interrupted copy no longer blocks its messages
GAME_CHANNELS = ('counting', 'monster-hunt', 'coin-and-dice')
HTTP = (discord.HTTPException, TimeoutError, OSError)


@dataclass(frozen=True)
class Listing:
    messages: tuple         # movable, oldest first
    skipped: dict           # reason -> number
    more: bool              # newer messages exist beyond this list


@dataclass
class Result:
    link: str
    moved: int
    remaining: list = field(default_factory=list)   # jump links of originals that could not be deleted
    notice: bool = True


def problem(message, limit=None):
    """Why this message cannot be moved without losing something; empty = movable."""
    if message.author.bot or message.webhook_id:
        return 'posted by a bot'
    if message.type not in (discord.MessageType.default, discord.MessageType.reply):
        return 'system messages'
    if message.pinned:
        return 'pinned'
    if message.flags.has_thread or message.id == message.channel.id:
        return 'start of a thread or topic'
    if (message.poll or message.stickers or message.components or message.flags.voice
            or getattr(message, 'message_snapshots', None)):
        return 'polls, stickers, voice or forwarded messages'
    if not message.content and not message.attachments:
        return 'text not readable for the bot'
    if sum(item.size for item in message.attachments) > min(MAX_BYTES, limit or MAX_BYTES):
        return 'files too large'
    return ''


def fingerprint(message):
    return (message.id, message.author.id, message.content, message.edited_at, bool(message.pinned),
            tuple((item.id, item.filename, item.size) for item in message.attachments))


async def _member(guild, member_id):
    return guild.get_member(member_id) or await guild.fetch_member(member_id)


def _rights(channel, member):
    return channel.permissions_for(member)


async def source(guild, actor_id, channel_id):
    """Fresh proof: public channel, actor and bot may delete messages here."""
    from services import counting
    target = await posts.destination(guild, actor_id, channel_id)
    if target.forum:
        raise ServerMessageError('Open the topic and choose a message there.')
    if any(getattr(counting.channel(guild, name), 'id', None) == channel_id for name in GAME_CHANNELS):
        raise ServerMessageError('Messages in minigame channels belong to the game and cannot be moved.')
    try:
        actor = await _member(guild, actor_id)
    except HTTP:
        raise ServerMessageError('Your access could not be verified. Try again.') from None
    if not _rights(target.channel, actor).manage_messages:
        raise ServerMessageError('You need Manage Messages in this channel.')
    if not _rights(target.channel, guild.me).manage_messages:
        raise ServerMessageError('GamerHQ needs Manage Messages in this channel.')
    return target.channel


async def target(guild, actor_id, origin, channel_id):
    """Fresh proof of a public destination that is not more open than the source."""
    if channel_id == origin.id:
        raise ServerMessageError('Choose a different channel than the current one.')
    found = await posts.destination(guild, actor_id, channel_id)
    rights = _rights(found.channel, guild.me)
    if not (rights.embed_links and rights.attach_files):
        raise ServerMessageError('GamerHQ needs Embed Links and Attach Files in the destination.')
    if origin.is_nsfw() and not found.channel.is_nsfw():
        raise ServerMessageError('Messages from an age-restricted channel can only move to another one.')
    return found


async def candidates(guild, actor_id, channel_id, message_id):
    """The chosen message and the ones after it, as they are right now."""
    channel = await source(guild, actor_id, channel_id)
    try:
        first = await channel.fetch_message(message_id)
        rows = [first] + [row async for row in channel.history(after=first, limit=LIMIT, oldest_first=True)]
    except HTTP:
        raise ServerMessageError('The messages could not be read. Try again.') from None
    more, rows = len(rows) > LIMIT, rows[:LIMIT]
    reason = problem(first, guild.filesize_limit)
    if reason:
        raise ServerMessageError(f'This message cannot be moved ({reason}).')
    movable, skipped = [], {}
    for row in rows:
        reason = problem(row, guild.filesize_limit)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
        else:
            movable.append(row)
    return Listing(tuple(movable), skipped, more)


def copy_embed(message, copies, guild_id):
    embed = discord.Embed(description=message.content or None, timestamp=message.created_at)
    embed.set_author(name=message.author.display_name[:256], icon_url=message.author.display_avatar.url)
    embed.set_footer(text='Moved message')
    reference = message.reference
    if message.type == discord.MessageType.reply and reference and reference.message_id:
        moved = copies.get(reference.message_id)
        link = moved.jump_url if moved else (
            f'https://discord.com/channels/{guild_id}/{reference.channel_id}/{reference.message_id}')
        embed.add_field(name='Reply to', value=f'[this message]({link})')
    return embed


async def _files(message):
    return [discord.File(io.BytesIO(await item.read()), filename=item.filename, description=item.description,
                         spoiler=item.is_spoiler()) for item in message.attachments]


def _matches(copy, message):
    return (len(copy.embeds) >= 1 and (copy.embeds[0].description or '').strip() == message.content.strip()
            and sorted(item.size for item in copy.attachments) == sorted(item.size for item in message.attachments))


# ------------------------------------------------ operation record (IDs only, never text)

def _key(guild_id, operation_id):
    return f'move_conversation:{guild_id}:{operation_id}'


def _claim(guild_id, operation_id, message_ids, channel_id):
    """One move per message, also after a restart."""
    tenants.require_guild(guild_id)
    prefix = _key(guild_id, '')
    with db.connect() as conn:
        for row in conn.execute('SELECT value FROM settings WHERE substr(key,1,?)=?', (len(prefix), prefix)).fetchall():
            other = json.loads(row[0])
            if not set(other['messages']) & set(message_ids):
                continue
            if other['state'] == 'copied':
                raise ServerMessageError(f'Some of these messages were already copied to <#{other["channel"]}>. '
                                         'Compare them there and delete the originals by hand.')
            if time.time() - other['at'] < STALE_AFTER:
                raise ServerMessageError('These messages are already being moved.')
        record = dict(state='copying', at=int(time.time()), messages=list(message_ids), channel=channel_id)
        conn.execute('INSERT INTO settings(key,value) VALUES (?,?)',
                     (_key(guild_id, operation_id), json.dumps(record)))
    return record


def _release(guild_id, operation_id):
    with db.connect() as conn:
        conn.execute('DELETE FROM settings WHERE key=?', (_key(guild_id, operation_id),))


async def _undo_copies(topic, copies):
    """Remove only copies whose IDs Discord confirmed to us. True = nothing left behind."""
    if topic is not None:
        try:
            await topic.delete()
            return True
        except HTTP:
            return False
    clean = True
    for copy in copies.values():
        try:
            await copy.delete()
        except discord.NotFound:
            pass
        except HTTP:
            clean = False
    return clean


async def _unchanged(channel, messages):
    for message in messages:
        try:
            current = await channel.fetch_message(message.id)
        except discord.NotFound:
            return False
        if fingerprint(current) != fingerprint(message) or problem(current):
            return False
    return True


async def move(guild, actor_id, channel_id, messages, destination_id, operation_id, *, title='', tag_ids=()):
    """Copy oldest first, verify everything, then delete. Any doubt keeps the originals."""
    messages = sorted(messages, key=lambda row: row.id)
    if not 1 <= len(messages) <= LIMIT:
        raise ServerMessageError(f'Choose 1 to {LIMIT} messages.')
    if sum(item.size for row in messages for item in row.attachments) > MAX_BYTES:
        raise ServerMessageError('The files are too large for one move (25 MB together). Move fewer messages.')
    origin = await source(guild, actor_id, channel_id)
    found = await target(guild, actor_id, origin, destination_id)
    tags = posts.validate(found, 'move', title, tag_ids) if found.forum else ()
    try:
        if not await _unchanged(origin, messages):
            raise ServerMessageError('A message was changed or deleted in the meantime. Start again. Nothing was moved.')
    except HTTP:
        raise ServerMessageError('The messages could not be read. Nothing was moved.') from None
    record = _claim(guild.id, operation_id, [row.id for row in messages], destination_id)
    copies, topic, place = {}, None, found.channel
    silent = discord.AllowedMentions.none()
    try:
        for message in messages:
            content = dict(embed=copy_embed(message, copies, guild.id), files=await _files(message), allowed_mentions=silent)
            if found.forum and topic is None:
                created = await found.channel.create_thread(name=title.strip(), applied_tags=list(tags),
                                                            reason='Conversation moved by a moderator', **content)
                topic = place = created.thread
                copies[message.id] = created.message
            else:
                copies[message.id] = await place.send(**content)
        for message in messages:
            if not _matches(await place.fetch_message(copies[message.id].id), message):
                raise ServerMessageError('A copy is not complete.')
        if not await _unchanged(origin, messages):
            raise ServerMessageError('A message was changed or deleted during the move.')
        # Rights can be withdrawn while the copies are written.
        await source(guild, actor_id, channel_id)
    except (*HTTP, ServerMessageError) as error:
        log.warning('Move conversation stopped before deleting guild=%s operation=%s error=%s',
                    guild.id, operation_id, type(error).__name__)
        clean = await _undo_copies(topic, copies)
        _release(guild.id, operation_id)
        reason = str(error) if isinstance(error, ServerMessageError) else 'Discord did not accept a copy.'
        uncertain = not clean or not isinstance(error, (ServerMessageError, discord.HTTPException))
        raise ServerMessageError(f'{reason} All original messages are still here.' + (
            f' A copy may be left in <#{place.id}>, please check there before trying again.' if uncertain else '')) from None
    link = copies[messages[0].id].jump_url
    record.update(state='copied', channel=place.id)
    db.set_setting(_key(guild.id, operation_id), json.dumps(record))
    remaining = []
    for message in messages:
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except HTTP:
            remaining.append(message)
    if remaining:
        # Keep the record: these originals have a copy and must not be moved twice.
        record['messages'] = [row.id for row in remaining]
        db.set_setting(_key(guild.id, operation_id), json.dumps(record))
    else:
        _release(guild.id, operation_id)
    result = Result(link, len(messages), [row.jump_url for row in remaining])
    try:
        await origin.send(f'💬 This conversation has been moved to <#{place.id}>. [Continue there]({link})!',
                          allowed_mentions=silent)
    except HTTP:
        result.notice = False
    from services.server_log_service import emit
    await emit(guild, f'move-conversation:{operation_id}', 'Conversation moved',
               f'Moderator: <@{actor_id}>\nFrom: <#{channel_id}>\nTo: <#{place.id}>\nMessages: {len(messages)}'
               + (f'\nOriginals not deleted: {len(remaining)}' if remaining else '') + f'\n[View]({link})',
               management=False)
    return result
