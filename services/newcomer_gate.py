"""Rules gate and tutorial for new members (owner decision 2026-12-21).

New members get two roles when the gate is enabled:

* ``📜 Rules Pending`` is denied every channel that @everyone can see, except the
  rules, welcome, guide, faq and tutorial channels. **Accept Rules** removes it, which
  opens the server.
* ``🌱 New Member`` is the only role that sees ``#tutorial`` (besides staff and the
  bot). **Finish Tutorial** removes it, so the channel disappears again.

Existing members never get either role, so enabling the gate changes nothing for
them. Disabling it stops new assignments and removes both roles from everyone.
"""
from __future__ import annotations

import logging
import time

import discord

from database import db
from services.community_structure_service import core_category, core_channel
from services.onboarding_service import alias, is_staff
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

PENDING_KEY, PENDING_NAME = 'rules-pending', '📜 Rules Pending'
NEWCOMER_KEY, NEWCOMER_NAME = 'new-member', '🌱 New Member'
TUTORIAL_KEY, TUTORIAL_NAME = 'tutorial', '🎓・tutorial'
TUTORIAL_TOPIC = 'Your first steps on the server. Only new members see this channel.'
# Channels a member who has not accepted the rules can still read.
OPEN_CHANNELS = ('rules', 'welcome', 'guide', 'faq', TUTORIAL_KEY)
REASON = 'GamerHQ rules gate for new members'

ACCEPT_ID = 'gamerhq:newcomer:accept'
TOUR_ID = 'gamerhq:newcomer:tour'
FINISH_ID = 'gamerhq:newcomer:finish'


def enabled_key(guild):
    return f'newcomer_gate:{guild.id}'


def role_key(guild, key):
    return f'managed_role:{guild.id}:{key}'


def channel_key(guild):
    return f'managed_channel:{guild.id}:{TUTORIAL_KEY}'


def panel_key(guild):
    return f'newcomer_panel:{guild.id}'


def is_enabled(guild):
    return db.get_setting(enabled_key(guild)) == '1'


def managed_role(guild, key):
    raw = db.get_setting(role_key(guild, key))
    role = guild.get_role(int(raw)) if raw and str(raw).isdigit() else None
    return role


def tutorial_channel(guild):
    raw = db.get_setting(channel_key(guild))
    channel = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    return channel if channel is not None and channel in guild.text_channels else None


def _safe_channel(guild, name):
    try:
        return core_channel(guild, name)
    except (ServerMessageError, ValueError):
        return None


def link(guild, name, fallback=None):
    channel = _safe_channel(guild, name)
    return channel.mention if channel else f'#{fallback or name}'


def open_channel_ids(guild):
    ids = set()
    for name in OPEN_CHANNELS:
        channel = tutorial_channel(guild) if name == TUTORIAL_KEY else _safe_channel(guild, name)
        if channel:
            ids.add(channel.id)
    for channel in (getattr(guild, 'rules_channel', None),):
        if channel:
            ids.add(channel.id)
    return ids


def everyone_can_view(guild, channel):
    """What a member with only @everyone sees; other roles do not matter for them."""
    value = guild.default_role.permissions.view_channel
    override = channel.overwrites_for(guild.default_role).view_channel
    return value if override is None else override


def channels_to_restrict(guild, pending=None):
    """Public channels a member with Rules Pending must not see yet."""
    open_ids = open_channel_ids(guild)
    result = []
    for channel in guild.channels:
        if isinstance(channel, discord.CategoryChannel) or channel.id in open_ids:
            continue
        if not everyone_can_view(guild, channel):
            continue
        if pending is not None and channel.overwrites_for(pending).view_channel is False:
            continue
        result.append(channel)
    return sorted(result, key=lambda c: (getattr(c.category, 'position', -1), c.position, c.id))


def tutorial_overwrites(guild, newcomer, pending=None):
    result = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        newcomer: discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False,
            add_reactions=False, use_application_commands=True),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            embed_links=True, manage_messages=True),
    }
    if pending is not None:
        # Pending members also hold New Member; never deny them the tutorial.
        result[pending] = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
    for role in guild.roles:
        if is_staff(role):
            result[role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True)
    return result


def status(guild):
    pending, newcomer = managed_role(guild, PENDING_KEY), managed_role(guild, NEWCOMER_KEY)
    tutorial = tutorial_channel(guild)
    start = None
    try:
        start = core_category(guild, 'start-here')
    except ServerMessageError:
        pass
    return {
        'enabled': is_enabled(guild),
        'pending': pending,
        'newcomer': newcomer,
        'tutorial': tutorial,
        'start_here': start,
        'restrict': channels_to_restrict(guild, pending),
        'waiting': len(pending.members) if pending else 0,
        'in_tutorial': len(newcomer.members) if newcomer else 0,
    }


def status_text(guild):
    s = status(guild)
    state = '✅ On' if s['enabled'] else '⏸️ Off'
    lines = [
        '# 📜 Rules Gate & Tutorial',
        f'**Status:** {state}',
        'New members first see only rules, welcome, guide, FAQ and #tutorial. **Accept Rules** opens '
        'the server; **Finish Tutorial** hides #tutorial again. Existing members are not affected.',
        '',
        f"• Rules Pending role: {s['pending'].mention if s['pending'] else 'will be created'}"
        f" · waiting: {s['waiting']}",
        f"• New Member role: {s['newcomer'].mention if s['newcomer'] else 'will be created'}"
        f" · in tutorial: {s['in_tutorial']}",
        f"• Tutorial channel: {s['tutorial'].mention if s['tutorial'] else 'will be created in START HERE'}",
        f"• Public channels still to hide for Rules Pending: {len(s['restrict'])}",
    ]
    if s['start_here'] is None and s['tutorial'] is None:
        lines.append('⚠️ START HERE category not found. Run Update Server in /server manage first.')
    return '\n'.join(lines)[:1950]


def preview_text(guild):
    s = status(guild)
    names = [f'#{discord.utils.escape_markdown(c.name)[:40]}' for c in s['restrict'][:25]]
    more = len(s['restrict']) - len(names)
    lines = ['# Preview: turn on Rules Gate', 'Nothing changes until you press **Confirm Enable**.', '']
    if not s['pending']:
        lines.append(f'• Create role **{PENDING_NAME}** (no permissions).')
    if not s['newcomer']:
        lines.append(f'• Create role **{NEWCOMER_NAME}** (no permissions).')
    if not s['tutorial']:
        lines.append(f'• Create **#{TUTORIAL_NAME}** in START HERE, visible to New Member, staff and the bot.')
    lines.append('• Post or refresh the tutorial panel (Accept Rules, Take the Tour, Finish Tutorial).')
    lines.append(f"• Hide {len(s['restrict'])} public channels for {PENDING_NAME} "
                 '(one channel permission each, nothing else changes):')
    if names:
        lines.append('  ' + ', '.join(names) + (f' +{more} more' if more > 0 else ''))
    lines.append('• From now on, new members get both roles when they join. Existing members are not changed.')
    return '\n'.join(lines)[:1950]


async def _ensure_role(guild, key, name):
    role = managed_role(guild, key)
    if role:
        return role, False
    matches = [r for r in guild.roles if alias(r.name) == alias(name)]
    if len(matches) > 1:
        raise ServerMessageError(f'Multiple {name} roles exist; review them manually.')
    if matches:
        role = matches[0]
        if role.permissions.value or role.managed:
            raise ServerMessageError(f'Existing role {name} has permissions; review it manually.')
        created = False
    else:
        role = await guild.create_role(name=name, permissions=discord.Permissions.none(),
                                       mentionable=False, hoist=False, reason=REASON)
        created = True
    db.set_setting(role_key(guild, key), str(role.id))
    return role, created


async def _ensure_tutorial(guild, newcomer, pending):
    channel = tutorial_channel(guild)
    desired = tutorial_overwrites(guild, newcomer, pending)
    if channel:
        # Additive: keep unrelated custom overwrites on the managed channel.
        merged = {**channel.overwrites, **desired}
        if channel.overwrites != merged:
            await channel.edit(overwrites=merged, reason=REASON)
        return channel, False
    category = core_category(guild, 'start-here')
    if category is None:
        raise ServerMessageError('START HERE category not found. Run Update Server in /server manage first.')
    matches = [c for c in category.text_channels if alias(c.name) == TUTORIAL_KEY]
    if len(matches) > 1:
        raise ServerMessageError('Multiple #tutorial channels exist; review them manually.')
    if matches:
        channel = matches[0]
        await channel.edit(overwrites={**channel.overwrites, **desired}, topic=TUTORIAL_TOPIC, reason=REASON)
    else:
        channel = await category.create_text_channel(TUTORIAL_NAME, topic=TUTORIAL_TOPIC,
                                                     overwrites=desired, reason=REASON)
    db.set_setting(channel_key(guild), str(channel.id))
    return channel, True


def panel_text(guild):
    return (
        '# 🎓 Welcome! Your first steps\n'
        'Only new members see this channel. Take it step by step:\n\n'
        f"**1. 📜 Rules** — read {link(guild, 'rules')} and press **Accept Rules** below. "
        'This opens the rest of the server for you.\n'
        f"**2. 👋 Say hello** — introduce yourself in {link(guild, 'introductions')}.\n"
        f"**3. 💬 Main chat** — join the conversation in {link(guild, 'general')}.\n"
        f"**4. 🎮 Your games** — pick what you play in {link(guild, 'choose-your-games')}. "
        'This unlocks the game channels.\n'
        f"**5. 🎯 Play together** — find teammates in {link(guild, 'gaming-chat')} and check the events.\n"
        '**6. 🛒 Marketplace** — deals and free games live in the MARKETPLACE category.\n\n'
        '**Take the Tour** shows everything once more. When you are done, press **Finish Tutorial** '
        'and this channel disappears. Questions? Ask in '
        f"{link(guild, 'need-support')}."
    )[:1950]


def steps_after_accept(guild):
    return (
        '✅ **Rules accepted. The server is open for you now.**\n\n'
        f"Next: say hello in {link(guild, 'introductions')}, chat in {link(guild, 'general')} and "
        f"pick your games in {link(guild, 'choose-your-games')}. The steps stay here in #tutorial "
        'until you press **Finish Tutorial**.'
    )


async def post_panel(guild, channel):
    from cogs.newcomer import NewcomerPanel
    raw = db.get_setting(panel_key(guild))
    message = None
    if raw and str(raw).isdigit():
        try:
            message = await channel.fetch_message(int(raw))
        except (discord.NotFound, discord.Forbidden):
            message = None
    content = panel_text(guild)
    if message:
        if message.content != content:
            await message.edit(content=content, view=NewcomerPanel(),
                               allowed_mentions=discord.AllowedMentions.none())
        return message
    message = await channel.send(content=content, view=NewcomerPanel(), allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(panel_key(guild), str(message.id))
    try:
        await message.pin(reason=REASON)
    except discord.HTTPException:
        pass
    return message


async def restrict(channel, pending):
    overwrite = channel.overwrites_for(pending)
    if overwrite.view_channel is False:
        return False
    overwrite.view_channel = False
    await channel.set_permissions(pending, overwrite=overwrite, reason=REASON)
    return True


async def enable(guild, actor_id):
    """Owner/admin confirmed: create roles and tutorial, hide public channels, turn on."""
    pending, _ = await _ensure_role(guild, PENDING_KEY, PENDING_NAME)
    newcomer, _ = await _ensure_role(guild, NEWCOMER_KEY, NEWCOMER_NAME)
    tutorial, _ = await _ensure_tutorial(guild, newcomer, pending)
    await post_panel(guild, tutorial)
    changed, failed = 0, []
    for channel in channels_to_restrict(guild, pending):
        try:
            changed += await restrict(channel, pending)
        except discord.HTTPException:
            failed.append(channel)
    db.set_setting(enabled_key(guild), '1')
    log.warning('GamerHQ rules gate enabled guild=%s actor=%s hidden=%s failed=%s',
                guild.id, actor_id, changed, len(failed))
    return {'hidden': changed, 'failed': failed, 'tutorial': tutorial}


async def disable(guild, actor_id):
    """Stop gating; release everyone who is still waiting or in the tutorial."""
    db.set_setting(enabled_key(guild), '')
    released = 0
    for key in (PENDING_KEY, NEWCOMER_KEY):
        role = managed_role(guild, key)
        for member in list(role.members) if role else []:
            try:
                await member.remove_roles(role, reason='GamerHQ rules gate turned off')
                released += 1
            except discord.HTTPException:
                pass
    log.warning('GamerHQ rules gate disabled guild=%s actor=%s released=%s', guild.id, actor_id, released)
    return released


async def on_join(member):
    guild = member.guild
    if member.bot or not is_enabled(guild):
        return False
    roles = [r for r in (managed_role(guild, PENDING_KEY), managed_role(guild, NEWCOMER_KEY)) if r]
    if not roles:
        return False
    await member.add_roles(*roles, reason=REASON)
    return True


async def on_channel_create(channel):
    """Keep new public channels hidden for Rules Pending while the gate is on."""
    guild = channel.guild
    if isinstance(channel, discord.CategoryChannel) or not is_enabled(guild):
        return False
    pending = managed_role(guild, PENDING_KEY)
    if not pending or channel.id in open_channel_ids(guild) or not everyone_can_view(guild, channel):
        return False
    return await restrict(channel, pending)


async def accept(member):
    pending = managed_role(member.guild, PENDING_KEY)
    if not pending or pending not in member.roles:
        return False
    await member.remove_roles(pending, reason='GamerHQ rules accepted')
    db.set_setting(f'newcomer_accepted:{member.guild.id}:{member.id}', str(int(time.time())))
    return True


async def finish(member):
    """Finishing also accepts the rules, so nobody can end up locked out."""
    guild = member.guild
    roles = [r for r in (managed_role(guild, PENDING_KEY), managed_role(guild, NEWCOMER_KEY)) if r and r in member.roles]
    if not roles:
        return False
    await member.remove_roles(*roles, reason='GamerHQ tutorial finished')
    db.set_setting(f'newcomer_accepted:{guild.id}:{member.id}',
                   db.get_setting(f'newcomer_accepted:{guild.id}:{member.id}') or str(int(time.time())))
    return True
