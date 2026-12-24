"""Bot-mediated controls scoped to persisted Create Voice rooms."""
from services.operation_context import measured
import asyncio
import json
import logging
import time

import discord
from database import db
from services.onboarding_service import is_staff
from services.music_bot_service import resolve_music_role, with_music_access, blocked_name

log = logging.getLogger(__name__)
_locks = {}


def global_generator(guild):
    """Resolve the reviewed Core voice entry; never replace a stale mapping by name."""
    from services.onboarding_service import alias
    from services.channel_change_service import removed
    category_raw = db.get_setting(f'managed_category:{guild.id}:voice-channels')
    channel_raw = db.get_setting(f'managed_channel:{guild.id}:create-voice')
    if removed(guild, 'create-voice') or db.get_setting(f'managed_category_removed:{guild.id}:voice-channels') == '1':
        return None, 'Create Voice was intentionally removed; review setup.'
    if category_raw:
        parent = guild.get_channel(int(category_raw)) if str(category_raw).isdigit() else None
        if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id:
            return None, 'Managed voice category mapping is unavailable; review setup.'
    else:
        matches = [c for c in guild.categories if alias(c.name) == 'voice-channels']
        if len(matches) != 1:
            return None, 'Voice category is missing or ambiguous; review setup.'
        parent = matches[0]
    if channel_raw:
        channel = guild.get_channel(int(channel_raw)) if str(channel_raw).isdigit() else None
        if (not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild.id
                or channel.category_id != parent.id or db.get_temp_voice(channel.id)):
            return None, 'Managed Create Voice binding is unavailable or moved; review setup.'
        return channel, ''
    matches = [c for c in getattr(parent, 'voice_channels', ()) if alias(c.name) == 'create-voice' and not db.get_temp_voice(c.id)]
    if len(matches) != 1:
        return None, 'Create Voice entry is missing or ambiguous; review setup.'
    return matches[0], ''


def creation_overwrites(member, generator, *, role=None, music=True, base=None):
    """Build the same reviewed permission payload used by creation and health."""
    from services.discord_permissions import unsupported_overwrite_bits
    from services.music_bot_service import music_overwrite
    guild, category = generator.guild, generator.category
    bot_member = guild.me
    # ``base``: rights of a generator that is more private than its category.
    overwrites = dict(category.overwrites if base is None else base)
    if role:
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)
    overwrites[member] = discord.PermissionOverwrite(
        view_channel=True, connect=True, speak=True, manage_channels=False, move_members=False)
    overwrites[bot_member] = discord.PermissionOverwrite(
        view_channel=True, connect=True, manage_channels=True, move_members=True)
    if music:
        music_role, _ = resolve_music_role(guild, persist=False)
        if music_role and not blocked_name(category):
            candidate = {**overwrites, music_role: music_overwrite('voice')}
            if not unsupported_overwrite_bits(bot_member.guild_permissions, candidate).value:
                overwrites = candidate
    return overwrites


def creation_issue(guild, generator):
    from services.discord_permissions import VOICE_CREATE, resource_issues, unsupported_overwrite_bits
    for resource in (generator.category, generator):
        issue = resource_issues(guild, resource, VOICE_CREATE)
        if issue:
            return issue
    # VOICE_CREATE already checks every bit in the new owner/bot overrides.
    # Inherited category flags are the remaining part of the required payload.
    unsupported = unsupported_overwrite_bits(guild.me.guild_permissions, generator.category.overwrites)
    if unsupported.value:
        return 'Temporary voice cannot copy category overwrite flags: ' + ', '.join(
            flag for flag, enabled in unsupported if enabled) + '. Review Host permissions and category overrides.'
    return ''


def room_lock(channel_id):
    return _locks.setdefault(channel_id, asyncio.Lock())


def staff(actor):
    return actor.id == actor.guild.owner_id or any(is_staff(role) for role in actor.roles)


def resolve(guild, actor, channel_id):
    if not actor or actor.guild.id != guild.id:
        raise ValueError('Current server membership is required.')
    actor = guild.get_member(actor.id)
    if not actor:
        raise ValueError('Current server membership is required.')
    channel = guild.get_channel(channel_id)
    row = db.get_temp_voice(channel_id)
    if not isinstance(channel, discord.VoiceChannel) or not row or row['game_id'] < 0:
        raise ValueError('This is not a GamerHQ Create Voice room. Streamer and lobby controls stay separate.')
    if channel.category and blocked_name(channel.category):
        raise ValueError('These controls cannot manage a protected category.')
    if actor.guild.id != guild.id or (row['host_id'] != actor.id and not staff(actor)):
        raise ValueError('Only this temporary room’s owner or staff can manage it.')
    return channel, row


def forget(channel_id):
    db.remove_temp_voice(channel_id)
    db.set_setting(f'temp_voice_lock:{channel_id}', '')
    db.set_setting(block_key(channel_id), '')
    db.set_setting(private_key(channel_id), '')
    db.set_setting(f'temp_voice_streamer:{channel_id}', '')


async def restrict_legacy_owner(channel):
    row = db.get_temp_voice(channel.id)
    if not row or row['game_id'] < 0:
        return
    owner = next((target for target in channel.overwrites if target.id == row['host_id']), None)
    if owner:
        overwrite = channel.overwrites_for(owner)
        if overwrite.manage_channels or overwrite.move_members:
            overwrite.manage_channels = overwrite.move_members = False
            await channel.set_permissions(owner, overwrite=overwrite, reason='GamerHQ bot-mediated temporary voice controls')


async def empty_cleanup(channel):
    async with room_lock(channel.id):
        if not db.get_temp_voice(channel.id) or channel.members:
            return
        try:
            await channel.delete(reason='Empty GamerHQ temporary voice')
        except discord.NotFound:
            pass
        forget(channel.id)


def block_key(channel_id):
    return f'temp_voice_blocks:{channel_id}'


def blocks(channel_id):
    raw = db.get_setting(block_key(channel_id))
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError('Saved room exclusions need staff review.')
    if (not isinstance(data, dict) or any(not k.isdecimal() or
            (v is not None and type(v) is not bool) for k, v in data.items())):
        raise ValueError('Saved room exclusions need staff review.')
    return data


def save_blocks(channel_id, data):
    db.set_setting(block_key(channel_id), json.dumps(data) if data else '')


def block_target(guild, row, member):
    if member is None or member.guild.id != guild.id:
        raise ValueError('Select a current server member.')
    if member.id == row['host_id'] or member.bot or staff(member):
        raise ValueError('Owner, staff and bots cannot be removed with these controls.')


def review_block(guild, actor, channel_id, target_id):
    channel, row = resolve(guild, actor, channel_id)
    member = guild.get_member(int(target_id))
    block_target(guild, row, member)
    if not channel.permissions_for(member).view_channel and str(member.id) not in blocks(channel.id):
        raise ValueError('That member cannot access this room.')
    return member


def private_key(channel_id):
    return f'temp_voice_private:{channel_id}'


def private_state(channel_id):
    """Saved original role visibility and the member grants added while private."""
    raw = db.get_setting(private_key(channel_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError('Saved private-room state needs staff review.')
    roles, members = data.get('roles') if isinstance(data, dict) else None, data.get('members') if isinstance(data, dict) else None
    if (not isinstance(roles, dict) or not isinstance(members, list)
            or any(not str(k).isdecimal() or (v is not None and type(v) is not bool) for k, v in roles.items())
            or any(not str(m).isdecimal() for m in members)):
        raise ValueError('Saved private-room state needs staff review.')
    return {'roles': roles, 'members': [str(m) for m in members]}


def save_private(channel_id, state):
    db.set_setting(private_key(channel_id), json.dumps(state) if state else '')


def is_private(channel_id):
    return private_state(channel_id) is not None


async def grant_private_access(channel, member, state, reason):
    """Let one invited member see and join a private room; remembered for Make Public."""
    overwrite = channel.overwrites_for(member)
    if overwrite.view_channel is True and overwrite.connect is not False:
        return
    if str(member.id) not in state['members']:
        state['members'].append(str(member.id))
        # Store before the edit so Make Public can always remove the grant.
        save_private(channel.id, state)
    overwrite.view_channel = True
    if overwrite.connect is None:
        overwrite.connect = True
    await channel.set_permissions(member, overwrite=overwrite, reason=reason)


async def make_private(guild, channel, row, reason):
    """Hide the room from everyone except its owner, current occupants, invitees and staff."""
    state = private_state(channel.id)
    music, _ = resolve_music_role(guild, persist=False)
    overwrites = dict(channel.overwrites)
    if state is None:
        state = {'roles': {}, 'members': []}
        for target in {guild.default_role} | {r for r in guild.roles if r in overwrites}:
            if target == music or is_staff(target):
                continue
            state['roles'][str(target.id)] = channel.overwrites_for(target).view_channel
        # The @everyone deny also hides the room from staff roles without Administrator.
        for target in guild.roles:
            if target != music and is_staff(target) and not target.permissions.administrator:
                state['roles'][str(target.id)] = channel.overwrites_for(target).view_channel
        save_private(channel.id, state)
    for target in guild.roles:
        if str(target.id) in state['roles']:
            overwrite = channel.overwrites_for(target)
            overwrite.view_channel = is_staff(target)
            overwrites[target] = overwrite
    if music in channel.overwrites:
        overwrites = with_music_access(guild, overwrites, parent=channel.category)
    await channel.edit(overwrites=overwrites, reason=reason)
    for member in list(channel.members):
        if member.id != row['host_id'] and not member.bot and str(member.id) not in blocks(channel.id):
            await grant_private_access(channel, member, state, reason)


async def make_public(guild, channel, reason):
    state = private_state(channel.id)
    if state is None:
        return False
    overwrites = dict(channel.overwrites)
    for target in guild.roles:
        if str(target.id) in state['roles']:
            overwrite = channel.overwrites_for(target)
            overwrite.view_channel = state['roles'][str(target.id)]
            if overwrite.is_empty() and target != guild.default_role:
                overwrites.pop(target, None)
            else:
                overwrites[target] = overwrite
    for member_id in state['members']:
        member = guild.get_member(int(member_id))
        if member is None or member not in overwrites:
            continue
        overwrite = channel.overwrites_for(member)
        overwrite.view_channel = None
        if overwrite.connect is True:
            overwrite.connect = None
        if overwrite.is_empty():
            overwrites.pop(member, None)
        else:
            overwrites[member] = overwrite
    await channel.edit(overwrites=overwrites, reason=reason)
    save_private(channel.id, None)
    return True


_invite_cooldowns = {}


def reserve_invitation(guild_id, actor_id, target_id):
    # Bounded per-guild sender/recipient cooldown, shared across temporary rooms.
    now = time.monotonic()
    for key, until in list(_invite_cooldowns.items()):
        if until <= now:
            _invite_cooldowns.pop(key, None)
    keys = ((guild_id, 'sender', actor_id), (guild_id, 'recipient', target_id))
    if any(key in _invite_cooldowns for key in keys) or len(_invite_cooldowns) > 2046:
        raise ValueError('Please wait before sending another voice invitation.')
    _invite_cooldowns[keys[0]] = now + 30
    _invite_cooldowns[keys[1]] = now + 300


async def notify_player(guild, actor, channel, member, *, granted=False):
    if member.bot or member.id == actor.id:
        raise ValueError('Select another server member.')
    permissions = channel.permissions_for(member)
    if not granted and (not permissions.view_channel or not permissions.connect):
        raise ValueError('This player cannot currently join the room. Review its access settings first.')
    if str(member.id) in blocks(channel.id):
        raise ValueError('Unblock this player before inviting them.')
    if not granted:
        reserve_invitation(guild.id, actor.id, member.id)
    try:
        await member.send(
            f'You have been invited to a temporary voice room by a member of {guild.name}.\n'
            f'https://discord.com/channels/{guild.id}/{channel.id}',
            allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, PermissionError):  # Closed DMs, or DMs refused in two-server mode.
        if granted:
            return '✅ Player can now see and join this private room. Their DMs are closed, so share the room link.'
        return 'Could not deliver a private invitation. Share the room link manually.'
    except (discord.HTTPException, TimeoutError):
        return 'Invitation delivery could not be confirmed. Please do not retry immediately.'
    if granted:
        return '✅ Player can now see and join this private room. Invitation sent.'
    return '✅ Private voice invitation sent.'


async def apply_exclusion(guild, row, channel, member, action, reason):
    target = str(member.id)
    data = blocks(channel.id)
    overwrite = channel.overwrites_for(member)
    if action == 'unblock':
        if target not in data:
            raise ValueError('This player has no GamerHQ-managed block in this room.')
        original = data[target]
        if overwrite.connect is not False and overwrite.connect is not original:
            raise ValueError('The player’s permissions changed. Staff review is required.')
        if overwrite.connect is False:
            if original is True and (not channel.category or
                    not channel.category.permissions_for(member).view_channel or
                    not channel.category.permissions_for(member).connect):
                raise ValueError('Original explicit access needs staff review.')
            overwrite.connect = original
            await channel.set_permissions(member, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)
        data.pop(target)
        save_blocks(channel.id, data)
        return '✅ Player unblocked. Normal room permissions apply.'
    block_target(guild, row, member)
    if action == 'remove' and (not member.voice or not member.voice.channel or member.voice.channel.id != channel.id):
        raise ValueError('That member is not in this temporary room.')
    if target not in data:
        if not channel.permissions_for(member).view_channel or overwrite.connect is False:
            raise ValueError('That player has no access or is already restricted by another permission.')
        data[target] = overwrite.connect
        # Write before the permission mutation so retry/unblock retain the original value.
        save_blocks(channel.id, data)
    elif overwrite.connect is not False and overwrite.connect is not data[target]:
        raise ValueError('The player’s permissions changed. Staff review is required.')
    if overwrite.connect is not False:
        overwrite.connect = False
        await channel.set_permissions(member, overwrite=overwrite, reason=reason)
    current = guild.get_member(member.id)
    if current and current.id != row['host_id'] and not current.bot and not staff(current):
        if current.voice and current.voice.channel and current.voice.channel.id == channel.id:
            await current.move_to(None, reason=reason)
    return '✅ Player blocked from this room until unblocked.'


@measured('temp_voice_service_act')
async def act(guild, actor, channel_id, action, value=None):
    async with room_lock(channel_id):
        channel, row = resolve(guild, actor, channel_id)
        if action != 'invite':
            await restrict_legacy_owner(channel)
        reason = f'GamerHQ temporary voice {action}: actor {actor.id}'
        if action == 'rename':
            name = str(value).strip()
            if not 1 <= len(name) <= 100:
                raise ValueError('Use a name between 1 and 100 characters.')
            await channel.edit(name=name, reason=reason)
        elif action == 'limit':
            try:
                limit = int(value)
            except (ValueError, TypeError):
                raise ValueError('Use a whole number from 0 (unlimited) to 99.')
            if not 0 <= limit <= 99:
                raise ValueError('Use a whole number from 0 (unlimited) to 99.')
            await channel.edit(user_limit=limit, reason=reason)
        elif action in {'lock', 'unlock'}:
            setting = f'temp_voice_lock:{channel.id}'
            saved = db.get_setting(setting)
            overwrites = dict(channel.overwrites)
            if action == 'lock' and not saved:
                music, _ = resolve_music_role(guild)
                targets = {guild.default_role} | {r for r in guild.roles if r in overwrites}
                original = {}
                for target in targets:
                    if target == music or is_staff(target):
                        continue
                    overwrite = channel.overwrites_for(target)
                    original[str(target.id)] = overwrite.connect
                    overwrite.connect = False
                    overwrites[target] = overwrite
                # Store before edit: interrupted edits are safe to retry/unlock.
                db.set_setting(setting, json.dumps(original))
                # Do not introduce a Music Bots grant that creation could not safely apply.
                if music in channel.overwrites:
                    overwrites = with_music_access(guild, overwrites, parent=channel.category)
                await channel.edit(overwrites=overwrites, reason=reason)
            elif action == 'lock':
                # Reapply saved targets if an earlier Discord edit failed.
                for target in guild.roles:
                    if str(target.id) in json.loads(saved):
                        overwrite = channel.overwrites_for(target); overwrite.connect = False
                        overwrites[target] = overwrite
                music, _ = resolve_music_role(guild, persist=False)
                if music in channel.overwrites:
                    overwrites = with_music_access(guild, overwrites, parent=channel.category)
                await channel.edit(overwrites=overwrites, reason=reason)
            elif saved:
                original = json.loads(saved)
                for target in guild.roles:
                    if str(target.id) in original:
                        overwrite = channel.overwrites_for(target)
                        overwrite.connect = original[str(target.id)]
                        overwrites[target] = overwrite
                await channel.edit(overwrites=overwrites, reason=reason)
                db.set_setting(setting, '')
        elif action in {'invite', 'remove', 'block', 'unblock'}:
            member = guild.get_member(int(value))
            if member is None or member.guild.id != guild.id:
                raise ValueError('Select a current server member.')
            if action == 'invite':
                state = private_state(channel.id)
                if state is not None and not member.bot and member.id != actor.id:
                    if str(member.id) in blocks(channel.id):
                        raise ValueError('Unblock this player before inviting them.')
                    reserve_invitation(guild.id, actor.id, member.id)
                    await grant_private_access(channel, member, state, reason)
                    return await notify_player(guild, actor, channel, member, granted=True)
                return await notify_player(guild, actor, channel, member)
            result = await apply_exclusion(guild, row, channel, member, action, reason)
            log.warning('GamerHQ voice timestamp=%s actor=%s channel=%s action=%s target=%s',
                        int(time.time()), actor.id, channel.id, action, member.id)
            return result
        elif action == 'private':
            await make_private(guild, channel, row, reason)
            return ('🔒 Room is now private. Only you, people already inside, staff and players you '
                    'invite can see and join it. Use **Invite a player** to add someone.')
        elif action == 'public':
            if not await make_public(guild, channel, reason):
                return 'This room is already public.'
            return '🔓 Room is public again. Everyone who could see it before can see and join it.'
        elif action == 'close':
            await channel.delete(reason=reason)
            forget(channel.id)
        else:
            raise ValueError('Unknown control.')
        logger = log.warning if action in {'remove', 'close'} else log.info
        logger('GamerHQ voice timestamp=%s actor=%s channel=%s action=%s target=%s', int(time.time()), actor.id, channel.id, action, value if action in {'invite', 'remove'} else '')
        return '✅ Voice updated.' if action != 'close' else '✅ Temporary voice closed.'
