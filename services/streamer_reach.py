"""Get Featured (owner 2026-12-24): GamerHQ shows a streamer on its own channels, only with their OK.

Streamers never have to mention GamerHQ on stream. Whoever wants more reach presses **Get
Featured** in ``#streamer-guide`` and chooses what GamerHQ may do; a private chat with the
event team opens, so the consent is in writing. The bot itself streams and posts nothing.

Hidden until ``data/support/gamerhq_channels.json`` holds GamerHQ's own channel links.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

import discord

from services import streamer_area as area

log = logging.getLogger(__name__)
CHANNELS = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'gamerhq_channels.json'
HOSTS = {'twitch': 'twitch.tv', 'tiktok': 'tiktok.com', 'youtube': 'youtube.com', 'reddit': 'reddit.com'}
NAMES = {'twitch': 'Twitch', 'tiktok': 'TikTok', 'youtube': 'YouTube', 'reddit': 'Reddit'}


def links():
    """Valid links of GamerHQ's own channels by platform."""
    try:
        data = json.loads(CHANNELS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        log.warning('GamerHQ channel links are unreadable; Get Featured stays hidden')
        return {}
    result = {}
    for platform, allowed in HOSTS.items():
        url = data.get(platform) if isinstance(data, dict) else None
        parts = urlsplit(url) if isinstance(url, str) else None
        host = (parts.hostname or '') if parts else ''
        if parts and parts.scheme == 'https' and (host == allowed or host.endswith('.' + allowed)):
            result[platform] = url
    return result


def _named(found, platforms):
    # The links themselves are in #vote-for-gamerhq (Follow us, owner 2026-12-24).
    return ' and '.join(NAMES[name] for name in platforms if name in found)


def options():
    """What a streamer can agree to right now: choice -> label."""
    found, result = links(), {}
    if 'twitch' in found:
        result['twitch'] = 'Show my stream on the GamerHQ Twitch'
    clips = ' and '.join(NAMES[name] for name in ('tiktok', 'youtube') if name in found)
    if clips:
        result['clips'] = f'Post clips of my stream on {clips}'
    return result


def guide_section():
    found = links()
    offers = [text for text in (
        f'show your stream on our {_named(found, ("twitch",))}' if 'twitch' in found else '',
        f'post clips on our {_named(found, ("tiktok", "youtube"))}' if {'tiktok', 'youtube'} & set(found) else '',
    ) if text]
    if not offers:
        return ''
    return ('\n\n**Want more reach?**\n'
            'You never have to mention GamerHQ on stream. If you would like us to feature you, talk to our Event '
            f'Managers: press **Get Featured**. We can {" and ".join(offers)}. We only do this if you are fine '
            'with it, and you can change your mind at any time.')


class FeaturedModal(discord.ui.Modal, title='Get Featured'):
    note = discord.ui.TextInput(label='Anything we should know?', required=False, max_length=300,
                                style=discord.TextStyle.paragraph,
                                placeholder='Best days, games, what we should leave out')

    def __init__(self, guild_id, actor_id, choices):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id = guild_id, actor_id
        self.choice = discord.ui.Select(min_values=1, max_values=len(choices), options=[
            discord.SelectOption(label=label, value=value) for value, label in choices.items()])
        self.clear_items()
        self.add_item(discord.ui.Label(text='What may GamerHQ do?', component=self.choice,
                                       description='Only what you choose here. You can change it later in the chat.'))
        self.add_item(self.note)

    async def on_submit(self, interaction):
        from cogs.tickets import reply_error, reply_opened_ticket
        from services import ticket_service as tickets
        await interaction.response.defer(ephemeral=True)
        try:
            if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
                raise ValueError('This form belongs to another member.')
            card = area.load_card(self.guild_id, self.actor_id) or {}
            item, created = await tickets.open_feature_request(
                interaction.guild, interaction.user, self.choice.values, card.get('link', ''), str(self.note))
            await reply_opened_ticket(interaction, item, created, request=True)
        except Exception as error:
            await reply_error(interaction, error)


async def open_form(interaction):
    from services import ticket_service as tickets
    guild, choices = interaction.guild, options()
    if guild is None or not area.is_streamer(interaction.user):
        text = 'Get Featured is for members with the Streamer role.'
    elif not choices:
        text = 'Get Featured is not open yet.'
    elif area.load_card(guild.id, interaction.user.id) is None:
        text = 'Set up your Streamer Card first, so the team has your link.'
    elif tickets.event_request_role(guild) is None:
        text = 'Get Featured opens once the event team is set up. Please ask an admin.'
    else:
        return await interaction.response.send_modal(FeaturedModal(guild.id, interaction.user.id, choices))
    await interaction.response.send_message(text, ephemeral=True)
