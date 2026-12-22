"""Owner-confirmed archive for the channels merged on 2026-12-22 (owner decision).

Nothing is deleted: each channel keeps its ID, history and pins, gets the prefix
``archived-`` and moves into a staff-only 📦 ARCHIVE category. The prefix keeps every
name-based lookup from adopting an archived channel again. The step runs only after
the owner's **Confirm Archive** and is one change with **Undo** in the Owner Change Log.
"""
from __future__ import annotations

import asyncio
import logging
import time

import discord

from database import db
from services import structure_adoption_service as structure
from services.onboarding_service import alias, is_staff, shown_name
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

ACTION = 'channels_archive'
CATEGORY = 'merged-archive'
CATEGORY_NAME = '📦 ARCHIVE'
PREFIX = 'archived-'
TTL = 300
# merged channel -> the channel that replaces it (logical keys)
MERGED = {
    'newbies': 'introductions',
    'community-events': 'public-events',
    'event-announcements': 'public-events',
    'streamer-events': 'public-events',
    'streamer-guide': 'streamer-lounge',
}
_locks = {}


def _category_key(guild):
    return f'managed_category:{guild.id}:{CATEGORY}'


def _stored(guild, name):
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}')
    if not raw and name == 'newbies':
        raw = db.get_setting(f'onboarding:{guild.id}:newbies')
    return guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None


def find(guild, name):
    """The stored channel, else the only text channel of that name. Never guesses."""
    found = _stored(guild, name)
    if found is not None:
        return found
    matches = [c for c in guild.text_channels if alias(c.name) == name]
    return matches[0] if len(matches) == 1 else None


def _blocker(guild, name, channel):
    """Why this channel is still needed, as one short sentence; None when it is free."""
    if name == 'streamer-guide':
        from services import streamer_area
        if not streamer_area.guide_in_lounge(guild):
            return 'the guide is not in #streamer-lounge yet, run Apply Template first'
    elif find(guild, MERGED[name]) is None:
        return f'#{shown_name(MERGED[name])} is missing, run Apply Template first'
    if getattr(getattr(guild, 'system_channel', None), 'id', None) == channel.id:
        return 'Discord still posts join messages here, use Review System Messages first'
    for field, label in (('rules_channel', 'rules'), ('public_updates_channel', 'Community updates')):
        if getattr(getattr(guild, field, None), 'id', None) == channel.id:
            return f'Discord uses it as the {label} channel, change that in Server Settings first'
    from services import public_event_cards
    if any(state.get('channelId') == channel.id for state in public_event_cards.records(guild.id).values()):
        return 'it still holds active event cards, they move to #events within a few minutes'
    return None


def plan(guild):
    """(ready, waiting): what can be archived now and what still needs a step."""
    ready, waiting = [], []
    for name, target in MERGED.items():
        channel = find(guild, name)
        if channel is None:
            continue
        reason = _blocker(guild, name, channel)
        if reason:
            waiting.append((name, channel, reason))
        else:
            ready.append((name, channel, target))
    return ready, waiting


def _authorize(guild, actor):
    if actor.id != guild.owner_id:
        raise ServerMessageError('Only the server owner can archive channels.')


def preview(guild, actor):
    _authorize(guild, actor)
    ready, waiting = plan(guild)
    return {'guild_id': guild.id, 'actor_id': actor.id, 'created': time.time(),
            'ready': [(name, channel.id, target) for name, channel, target in ready],
            'waiting': [(channel.id, reason) for _, channel, reason in waiting]}


def text(draft):
    lines = ['# Archive Merged Channels']
    if draft['ready']:
        lines += ['These channels were merged into another one:',
                  *(f'- <#{ident}> → #{shown_name(target)}' for _, ident, target in draft['ready']), '',
                  f'**Confirm Archive** moves them into the staff-only category {CATEGORY_NAME}. Members no longer '
                  'see them. History and pins stay, nothing is deleted. **Undo** is in the Owner Change Log.']
    else:
        lines.append('There is nothing to archive right now.')
    if draft['waiting']:
        lines += ['', '**Not ready yet:**', *(f'- <#{ident}>: {reason}.' for ident, reason in draft['waiting'])]
    return '\n'.join(lines)[:1990]


def _policy(guild):
    result = {guild.default_role: discord.PermissionOverwrite(view_channel=False, send_messages=False),
              guild.me: discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                    send_messages=True, manage_channels=True)}
    for role in guild.roles:
        if is_staff(role):
            result[role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
    return result


async def _category(guild):
    raw = db.get_setting(_category_key(guild))
    found = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if found is None:
        found = await guild.create_category(CATEGORY_NAME, overwrites=_policy(guild),
                                            reason='GamerHQ archive for merged channels')
        db.set_setting(_category_key(guild), found.id)
    if found.overwrites_for(guild.default_role).view_channel is not False:
        raise ServerMessageError(f'{CATEGORY_NAME} is visible to members. Make it private first; nothing was archived.')
    return found


def _snapshot(guild, name, channel):
    from services import managed_message_service as managed
    keys = [f'managed_channel:{guild.id}:{name}']
    if name == 'newbies':
        keys.append(f'onboarding:{guild.id}:newbies')
    messages = [state['key'] for state in managed.records(guild)
                if state.get('channel_id') == channel.id and not state.get('retired')]
    return {'name': channel.name, 'category_id': channel.category_id, 'position': channel.position,
            'permissions': {str(target.id): [part.value for part in rights.pair()]
                            for target, rights in channel.overwrites.items()},
            'settings': {key: db.get_setting(key) or '' for key in keys},
            'messages': messages}


def _retire(keys, value):
    from services import managed_message_service as managed
    for key in keys:
        state = managed.load(key)
        if state:
            state['retired'] = value
            managed.store(state)


async def archive(guild, actor, draft):
    """Archive exactly the reviewed channels. Returns (archived names, problems)."""
    _authorize(guild, actor)
    if draft['guild_id'] != guild.id or draft['actor_id'] != actor.id or time.time() - draft['created'] > TTL:
        raise ServerMessageError('This preview expired. Open Archive Merged Channels again.')
    from services.channel_change_service import edit
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        if preview(guild, actor)['ready'] != draft['ready'] or not draft['ready']:
            raise ServerMessageError('The channels changed since the preview. Open Archive Merged Channels again.')
        parent = await _category(guild)
        before, after, problems = {}, {}, []
        for name, ident, _ in draft['ready']:
            channel = guild.get_channel(ident)
            old = _snapshot(guild, name, channel)
            new_name = PREFIX + name
            try:
                await edit(channel, name=new_name, category=parent, overwrites=_policy(guild),
                           reason='GamerHQ owner-confirmed archive of a merged channel')
            except discord.HTTPException:
                problems.append(f'#{old["name"]} could not be archived')
                continue
            for key in old['settings']:
                db.set_setting(key, '')
            _retire(old['messages'], True)
            before[str(ident)] = old
            after[str(ident)] = {'name': new_name, 'category_id': parent.id}
        if before:
            change = structure.record_change(
                guild, 'layout', 'channel-archive', None, actor.id, ACTION,
                {'name': 'Merged channels', 'resources': before},
                {'name': 'Merged channels', 'resources': after}, reversible=True)
            await structure._announce(guild, change, 'Merged Channels Archived',
                                      f'{len(before)} channels moved to {CATEGORY_NAME}. Nothing was deleted.')
    return [old['name'] for old in before.values()], problems


def _overwrites(guild, permissions):
    """Rights of roles and members that still exist."""
    result = {}
    for ident, (allow, deny) in permissions.items():
        target = guild.get_role(int(ident)) or guild.get_member(int(ident))
        if target is not None:
            result[target] = discord.PermissionOverwrite.from_pair(
                discord.Permissions(allow), discord.Permissions(deny))
    return result


async def undo(guild, change):
    """Put every archived channel back: name, category, position, rights and links."""
    from services.channel_change_service import edit
    before, after = change['before']['resources'], change['after']['resources']
    problems = 0
    for ident, old in before.items():
        channel = guild.get_channel(int(ident))
        if channel is None or channel.category_id != after[ident]['category_id']:
            continue  # Deleted or moved by the owner since then.
        parent = guild.get_channel(old['category_id']) if old['category_id'] else None
        if old['category_id'] and parent is None:
            problems += 1
            continue
        try:
            await edit(channel, name=old['name'], category=parent, position=old['position'],
                       overwrites=_overwrites(guild, old['permissions']),
                       reason='GamerHQ owner undo: archive of merged channels')
        except discord.HTTPException:
            problems += 1
            continue
        for key, value in old['settings'].items():
            db.set_setting(key, value)
        _retire(old['messages'], False)
    if problems:
        raise ValueError(f'{problems} channels could not be put back. Press Undo again or move them by hand.')
