"""Streamer collab search cards (owner 2026-12-23/24): streamers of similar size find each other.

A search card is one bot post in the private ``#streamer-lounge`` forum, tagged
**Collab**, so streamers and staff see it and nobody else. It says who is searching,
for which team size, stream language, games and length (a week or more). Other streamers answer with
**I'm Interested** and talk in the post itself. No new channel, role or permission,
and nothing is sent to the website.

One open card per streamer. The link comes from the Streamer Card, which also suggests
the language (owner 2026-12-24: the project has its own). A Discord form holds five
fields, so the usual viewers are part of the idea text.
"""
from __future__ import annotations

import asyncio
import json

import discord

from database import db, tenants
from services import streamer_area as area
from services.event_languages import (LANGUAGES, LIMIT, clean as language_codes, label as language_label,
                                      of_streamer)
from services.server_service import ServerMessageError

TAG = 'Collab'
TEAMS = {'2': '2 streamers', '3': '3 streamers', '4': '4 streamers', '5+': '5 or more streamers'}
LENGTHS = {'1': '1 week', '2': '2 weeks', '3': '3 weeks', '4': '4 weeks', 'long': 'Longer than 4 weeks',
           'any': 'Flexible'}
TEXTS = {'games': 100, 'idea': 500}
SHOWN = 20
_locks: dict[tuple[int, int], asyncio.Lock] = {}


def _lock(guild_id, owner_id):
    return _locks.setdefault((guild_id, owner_id), asyncio.Lock())


def card_key(guild_id, owner_id):
    return f'streamer_collab:{guild_id}:{owner_id}'


def post_key(guild_id, thread_id):
    return f'streamer_collab_post:{guild_id}:{thread_id}'


def load(guild_id, owner_id):
    """The member's open search card, or None."""
    raw = db.get_setting(card_key(guild_id, owner_id))
    data = json.loads(raw) if raw else None
    return data if data and data.get('open') else None


def _store(guild_id, owner_id, data):
    db.set_setting(card_key(guild_id, owner_id), json.dumps(data))


def owner_of(guild_id, thread_id):
    """Owner of the open card in this post; None for a closed or replaced card."""
    raw = db.get_setting(post_key(guild_id, thread_id))
    data = load(guild_id, int(raw)) if raw else None
    return int(raw) if data and data['thread_id'] == thread_id else None


def is_staff(member):
    from services.onboarding_service import is_staff as staff_role
    return member.id == member.guild.owner_id or any(staff_role(role) for role in member.roles)


def payload(team, length, languages, games, idea):
    if team not in TEAMS or length not in LENGTHS:
        raise ValueError('Choose a team size and a length from the lists.')
    chosen = language_codes(languages)
    if not chosen:
        raise ValueError('Choose the stream language of the project.')
    values = {'team': team, 'length': length, 'languages': list(chosen)}
    for key, raw in (('games', games), ('idea', idea)):
        text = (raw or '').strip()
        if not 1 <= len(text) <= TEXTS[key]:
            raise ValueError(f'Provide {key} (1–{TEXTS[key]} characters).')
        values[key] = text
    return values


def _clean(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value))


def render(name, data, profile, *, is_open=True):
    """(content, embed, view). The plain line is what Discord previews in the forum list."""
    languages = language_label(data['languages'] if 'languages' in data else profile.get('languages'))
    summary = ' · '.join(filter(None, (
        '🔎 **Open**' if is_open else '✅ **Search closed**', f'Team of {TEAMS[data["team"]]}',
        LENGTHS[data['length']], _clean(' '.join(data['games'].split())), languages)))
    embed = discord.Embed(title=f'🤝 {_clean(name)[:80]} {"is" if is_open else "was"} looking for a collab team',
                          description=_clean(data['idea']),
                          color=discord.Color.purple() if is_open else discord.Color.dark_grey())
    embed.add_field(name='Team size, everyone included', value=TEAMS[data['team']])
    embed.add_field(name='Length', value=LENGTHS[data['length']])
    embed.add_field(name='Games', value=_clean(data['games']), inline=False)
    if languages:
        embed.add_field(name='Stream language', value=languages, inline=False)
    interested = data.get('interested', [])
    names = ', '.join(f'<@{user_id}>' for user_id in interested[:SHOWN]) or ('Nobody yet. Be the first!' if is_open else 'Nobody')
    if len(interested) > SHOWN:
        names += f' and {len(interested) - SHOWN} more'
    embed.add_field(name=f'Interested ({len(interested)})', value=names, inline=False)
    embed.set_footer(text='Only streamers and staff see this post.')
    view = CollabCardView() if is_open else discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label='Stream', style=discord.ButtonStyle.link, url=profile['link']))
    return summary, embed, view


async def _post(guild, thread_id):
    """(thread, starter message), or (None, None) when the post was deleted."""
    try:
        thread = guild.get_thread(thread_id) or await guild.fetch_channel(thread_id)
        message = await thread.fetch_message(thread_id)
    except discord.NotFound:
        return None, None
    if thread.archived:
        await thread.edit(archived=False, reason='GamerHQ collab search card')
    return thread, message


async def _edit(message, rendered):
    content, embed, view = rendered
    await message.edit(content=content, embed=embed, view=view,
                       allowed_mentions=discord.AllowedMentions.none())


async def save(guild, member, values):
    """Create the member's search card, or update the open one in place. Returns the message."""
    tenants.require_guild(guild.id)
    if not area.is_streamer(member):
        raise PermissionError('Collab search cards are for members with the Streamer role.')
    profile = area.load_card(guild.id, member.id)
    if not profile:
        raise ValueError('Set up your Streamer Card first. Your stream link comes from there.')
    forum = area.forum(guild)
    if forum is None:
        raise ValueError('The streamer lounge is not set up yet. Ask an admin.')
    async with _lock(guild.id, member.id):
        previous = load(guild.id, member.id)
        if previous:
            _, message = await _post(guild, previous['thread_id'])
            if message is not None:
                data = {**previous, **values}
                _store(guild.id, member.id, data)
                await _edit(message, render(member.display_name, data, profile))
                return message
        data = {**values, 'open': True, 'interested': [], 'notified': []}
        content, embed, view = render(member.display_name, data, profile)
        tag = next((tag for tag in forum.available_tags if tag.name == TAG), None)
        created = await forum.create_thread(
            name=f'🤝 {member.display_name[:60]} is looking for a collab team', content=content, embed=embed,
            view=view, applied_tags=[tag] if tag else [], allowed_mentions=discord.AllowedMentions.none(),
            reason='GamerHQ collab search card')
        db.set_setting(post_key(guild.id, created.thread.id), member.id)
        _store(guild.id, member.id, {**data, 'thread_id': created.thread.id})
        return created.message


async def toggle_interest(guild, member, thread_id):
    """Add or withdraw the member's interest. Returns True when interested now."""
    tenants.require_guild(guild.id)
    if not area.is_streamer(member):
        raise PermissionError('Collab search cards are for members with the Streamer role.')
    owner_id = owner_of(guild.id, thread_id)
    if owner_id is None:
        raise ValueError('This search is closed.')
    if owner_id == member.id:
        raise ValueError('This is your own search card. Others can press this button.')
    owner = guild.get_member(owner_id)
    if owner is None or not area.is_streamer(owner):
        await close(guild, thread_id)
        raise ValueError('This streamer is no longer available, so the search is closed now.')
    async with _lock(guild.id, owner_id):
        data = load(guild.id, owner_id)
        if data is None or data['thread_id'] != thread_id:
            raise ValueError('This search is closed.')
        interested = data['interested']
        joined = member.id not in interested
        data['interested'] = [*interested, member.id] if joined else [i for i in interested if i != member.id]
        # The owner is pinged once per person, however often the button is pressed.
        tell = joined and member.id not in data['notified']
        if tell:
            data['notified'] = [*data['notified'], member.id]
        thread, message = await _post(guild, thread_id)
        if message is None:
            raise ValueError('This post no longer exists.')
        _store(guild.id, owner_id, data)
        await _edit(message, render(owner.display_name, data, area.load_card(guild.id, owner_id)))
        if tell:
            profile = area.load_card(guild.id, member.id)
            link = f'\nTheir stream: <{profile["link"]}>' if profile else ''
            await thread.send(f'{owner.mention}, {member.mention} is interested in your collab. '
                              f'Plan it here together!{link}',
                              allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[owner]))
        return joined


async def close(guild, thread_id, actor=None):
    """Close the search; the post stays so the team can keep talking there."""
    tenants.require_guild(guild.id)
    owner_id = owner_of(guild.id, thread_id)
    if owner_id is None:
        raise ValueError('This search is already closed.')
    if actor is not None and actor.id != owner_id and not is_staff(actor):
        raise PermissionError('Only the streamer who is searching or staff can close this.')
    async with _lock(guild.id, owner_id):
        data = load(guild.id, owner_id)
        if data is None or data['thread_id'] != thread_id:
            raise ValueError('This search is already closed.')
        _store(guild.id, owner_id, {**data, 'open': False})
        thread, message = await _post(guild, thread_id)
        if message is not None:
            name = getattr(guild.get_member(owner_id), 'display_name', 'A streamer')
            await _edit(message, render(name, data, area.load_card(guild.id, owner_id), is_open=False))
            await thread.edit(name=f'✅ Closed: {name[:60]} was looking for a collab team',
                              reason='GamerHQ collab search closed')


# ---------------------------------------------------------------- Discord UI

ERRORS = (ValueError, PermissionError, ServerMessageError, discord.HTTPException)


async def _answer(interaction, action, text):
    """Run one action behind a private deferred reply."""
    await interaction.response.defer(ephemeral=True)
    try:
        result = await action
        await interaction.followup.send(text(result), ephemeral=True)
    except ERRORS as error:
        await interaction.followup.send(f'⚠️ {str(error)[:300]}', ephemeral=True)


def _select(options, chosen):
    return discord.ui.Select(options=[discord.SelectOption(label=text, value=value, default=value == chosen)
                                      for value, text in options.items()])


class CollabModal(discord.ui.Modal, title='Find Collab Partners'):
    def __init__(self, guild_id, actor_id, existing=None, languages=()):
        super().__init__(timeout=600)
        self.guild_id, self.actor_id = guild_id, actor_id
        existing = existing or {}
        self.spoken = language_codes(existing.get('languages', languages))

        def field(key, text, placeholder, style=discord.TextStyle.short):
            return discord.ui.Label(text=text, component=discord.ui.TextInput(
                style=style, placeholder=placeholder, max_length=TEXTS[key], default=existing.get(key)))
        self.team = discord.ui.Label(text='Team size, you included', component=_select(TEAMS, existing.get('team')))
        self.length = discord.ui.Label(text='How long should it run?',
                                       component=_select(LENGTHS, existing.get('length')))
        self.languages = discord.ui.Label(
            text=f'Stream language of the project (max. {LIMIT})', component=discord.ui.Select(
                placeholder='Choose one or two languages', min_values=1, max_values=LIMIT,
                options=[discord.SelectOption(label=name, description=own if own != name else None, emoji=flag,
                                              value=code, default=code in self.spoken)
                         for code, (flag, name, own) in LANGUAGES.items()]))
        self.games = field('games', 'Games', 'Valorant, Minecraft')
        self.idea = field('idea', 'Your idea, times and usual viewers',
                          'Two evenings a week, duo ranked with both chats. I usually have about 15 viewers.', discord.TextStyle.paragraph)
        for item in (self.team, self.length, self.languages, self.games, self.idea):
            self.add_item(item)

    async def on_submit(self, interaction):
        async def action():
            if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
                raise PermissionError('This form belongs to another member.')
            values = payload(*(next(iter(item.component.values), '') for item in (self.team, self.length)),
                             # Discord does not keep the order of choice: a known main language stays first.
                             sorted(self.languages.component.values, key=lambda code: (
                                 self.spoken.index(code) if code in self.spoken else LIMIT)),
                             *(item.component.value for item in (self.games, self.idea)))
            return await save(interaction.guild, interaction.user, values)
        await _answer(interaction, action(), lambda message: f'✅ Your search card is up: {message.jump_url}')


async def open_form(interaction):
    """Button **Find Collab Partners** in the pinned streamer guide."""
    guild, member = interaction.guild, interaction.user
    if not guild or not area.is_streamer(member):
        text = 'Collab search cards are for members with the Streamer role. Join as a Streamer first.'
    elif area.load_card(guild.id, member.id) is None:
        text = 'Set up your Streamer Card first. Your stream link comes from there.'
    else:
        return await interaction.response.send_modal(CollabModal(
            guild.id, member.id, load(guild.id, member.id), of_streamer(guild.id, member.id)))
    await interaction.response.send_message(text, ephemeral=True)


class CloseView(discord.ui.View):
    def __init__(self, thread_id):
        super().__init__(timeout=300)
        self.thread_id = thread_id

    @discord.ui.button(label='Yes, Close Search', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        self.stop()
        await _answer(interaction, close(interaction.guild, self.thread_id, interaction.user),
                      lambda _: '✅ Search closed. The post stays, so you can keep talking there.')


class CollabCardView(discord.ui.View):
    """Persistent buttons; the post they sit in tells which card is meant."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="I'm Interested", emoji='🙋', style=discord.ButtonStyle.success,
                       custom_id='gamerhq:streamer:collab:interest')
    async def interest(self, interaction, button):
        await _answer(interaction, toggle_interest(interaction.guild, interaction.user, interaction.channel_id),
                      lambda joined: ('✅ You are on the list. Say hi in this post! Press the button again to withdraw.'
                                      if joined else '✅ You are off the list again.'))

    @discord.ui.button(label='Close Search', custom_id='gamerhq:streamer:collab:close')
    async def close_search(self, interaction, button):
        owner_id = owner_of(interaction.guild_id, interaction.channel_id)
        if owner_id is None:
            text = 'This search is already closed.'
        elif interaction.user.id != owner_id and not is_staff(interaction.user):
            text = 'Only the streamer who is searching or staff can close this.'
        else:
            return await interaction.response.send_message(
                'Close this search? The post stays, but nobody can press **I\'m Interested** any more.',
                view=CloseView(interaction.channel_id), ephemeral=True)
        await interaction.response.send_message(text, ephemeral=True)
