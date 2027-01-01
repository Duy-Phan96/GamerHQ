"""Welcome post when someone joins (owner 2026-12-23), as a card with a picture since 2027-01-01.

Off until an admin turns it on under ``/server manage`` → **Members** → **Welcome
Post**. The post goes to the channel Discord uses for its own join messages, or to
``#introductions`` when none is set. It changes no roles, channels or permissions.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import discord

from database import db
from services.onboarding_service import shown_name
from services.server_service import ServerMessageError

DEFAULT_TEXT = (
    '👋 Hey {member},\n\n'
    'great that you found us! 🥳\n\n'
    '🎮 Casual or competitive, new or veteran: everyone is welcome at {server}! 🚀\n\n'
    '💬 Have fun finding mates, chatting and playing together!\n\n'
    '📖 {guide} shows you around.\n\n'
    '✨ **Good to have you here!**'
)
COLOUR = 0x7C4DFF
# Our own drawing, made with tools/welcome_picture.py. It names GamerHQ, so other servers get the card without it.
PICTURE = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'welcome-gamerhq.webp'
PICTURE_SERVER = 'gamerhq'
MAX_TEXT = 1000
CHANNEL_FIELDS = ('rules', 'choose-your-games', 'choose-your-roles', 'introductions', 'general',
                  'gaming-chat', 'guide', 'faq')
FIELDS = ('member', 'server') + CHANNEL_FIELDS

# When many accounts join at once (raid, shared invite) the channel stays readable.
BURST, BURST_SECONDS = 5, 600
REJOIN_SECONDS = 24 * 3600
_recent: dict[int, dict[int, float]] = {}


def enabled_key(guild):
    return f'welcome_post:{guild.id}'


def text_key(guild):
    return f'welcome_post_text:{guild.id}'


def is_enabled(guild):
    return db.get_setting(enabled_key(guild)) == '1'


def set_enabled(guild, value):
    if value and destination(guild) is None:
        raise ServerMessageError('No public channel found where the bot can write. Set the system messages '
                                 'channel in Discord or create #introductions first.')
    db.set_setting(enabled_key(guild), '1' if value else '0')


def template(guild):
    return db.get_setting(text_key(guild)) or DEFAULT_TEXT


def set_text(guild, text):
    """Store the owner's wording; an empty text restores the default."""
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise ServerMessageError(f'The text may have at most {MAX_TEXT} characters.')
    unknown = sorted(set(re.findall(r'\{([^{}]*)\}', text)) - set(FIELDS))
    if unknown:
        raise ServerMessageError('Unknown placeholder: ' + ', '.join('{' + name[:40] + '}' for name in unknown[:5]))
    db.set_setting(text_key(guild), '' if text == DEFAULT_TEXT else text)


def link(guild, name):
    from services.community_structure_service import core_channel
    try:
        channel = core_channel(guild, name)
    except (ServerMessageError, ValueError):
        channel = None
    return channel.mention if channel else f'#{shown_name(name)}'


def everyone_can_view(guild, channel):
    """What a member with only @everyone sees."""
    override = channel.overwrites_for(guild.default_role).view_channel
    return guild.default_role.permissions.view_channel if override is None else override


def render(guild, member):
    values = {'member': member.mention, 'server': discord.utils.escape_markdown(guild.name)}

    def replace(match):
        name = match[1]
        if name in values:
            return values[name]
        return link(guild, name) if name in CHANNEL_FIELDS else match[0]
    return re.sub(r'\{([^{}]*)\}', replace, template(guild))[:2000]


def card(guild, member):
    """The card: server on top, picture of the member on the right, text, banner below."""
    embed = discord.Embed(title=f'💙 WELCOME TO {discord.utils.escape_markdown(guild.name).upper()}! 💜'[:256],
                          description=render(guild, member), colour=COLOUR)
    icon = getattr(guild, 'icon', None)
    embed.set_author(name=guild.name, icon_url=icon.url if icon else None)
    embed.set_thumbnail(url=member.display_avatar.url)
    return embed


def message(guild, member, rights):
    """Content, card and banner as far as the bot's rights in the channel allow.

    The mention stands above the card because Discord does not notify for mentions inside one.
    """
    if not rights.embed_links:
        return {'content': render(guild, member)}
    result = {'content': member.mention, 'embed': card(guild, member)}
    if rights.attach_files and guild.name.casefold().startswith(PICTURE_SERVER):
        result['embed'].set_image(url=f'attachment://{PICTURE.name}')
        result['file'] = discord.File(PICTURE, filename=PICTURE.name)
    return result


def preview(guild, viewer):
    """The card for the admin menu, as an edit of the menu message."""
    shown = message(guild, viewer, guild.me.guild_permissions)
    return {'embed': shown.get('embed'), 'attachments': [shown['file']] if 'file' in shown else []}


def _usable(guild, channel):
    if channel is None or guild.me is None or not everyone_can_view(guild, channel):
        return False
    rights = channel.permissions_for(guild.me)
    return rights.view_channel and rights.send_messages


def destination(guild):
    """Public channel for the post, or None. A private channel is never used."""
    from services.community_structure_service import core_channel
    system = getattr(guild, 'system_channel', None)
    if _usable(guild, system):
        return system
    try:
        channel = core_channel(guild, 'introductions')
    except (ServerMessageError, ValueError):
        return None
    return channel if _usable(guild, channel) else None


def _claim(guild, member, now):
    """One post per member and day, and at most BURST posts per BURST_SECONDS."""
    recent = _recent.setdefault(guild.id, {})
    for member_id, at in list(recent.items()):
        if now - at >= REJOIN_SECONDS:
            del recent[member_id]
    if member.id in recent or sum(now - at < BURST_SECONDS for at in recent.values()) >= BURST:
        return False
    recent[member.id] = now
    return True


async def on_join(member, *, now=None):
    """Post the welcome; returns the message or None when nothing was posted."""
    guild = member.guild
    if member.bot or not is_enabled(guild):
        return None
    channel = destination(guild)
    if channel is None or not _claim(guild, member, time.monotonic() if now is None else now):
        return None
    from services import start_buttons
    buttons = start_buttons.view(guild)
    return await channel.send(**message(guild, member, channel.permissions_for(guild.me)),
                              **({'view': buttons} if buttons else {}), allowed_mentions=discord.AllowedMentions(
                                  everyone=False, roles=False, replied_user=False, users=[member]))


def status_text(guild):
    channel = destination(guild)
    custom = bool(db.get_setting(text_key(guild)))
    state = '✅ On' if is_enabled(guild) else '⏸️ Off'
    where = channel.mention if channel else '⚠️ no public channel where the bot can write'
    return ('# 👋 Welcome Post\n'
            'When someone joins, the bot posts a welcome card next to Discord\'s own join message.\n\n'
            f'**Status:** {state}\n**Channel:** {where}\n**Text:** {"your own" if custom else "default"}\n\n'
            'The card below is the preview. The start buttons and the ping of the new member come with it.\n\n'
            f'-# No post for bots, for a member who rejoins within a day, or beyond {BURST} joins in '
            f'{BURST_SECONDS // 60} minutes.')
