"""Owner-approved bot posts from reviewed repository files.

Two sources, both shipped in the image and reviewed in a PR:

* ``data/release_announcements/<VERSION>.md``: the announcement of the running release.
* ``data/bot_posts/<name>.md``: any other post (for example a feature launch),
  with ``channel`` and a required ``expires`` date in its front matter.

After a deployment the bot posts a private preview to the Staff ``server-log``.
Nothing reaches a public channel until the server owner presses Send. Every post
is offered and sent at most once per guild; an uncertain send is never retried.
No token or secret is needed by whoever writes the file.
"""
import dataclasses
import datetime as dt
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import discord

from database import db
from services.response_service import SafeView

log = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parents[1] / 'data'
RELEASES = DATA / 'release_announcements'
POSTS = DATA / 'bot_posts'
ID_PATTERN = re.compile(r'(?:release|post|event)-[0-9A-Za-z.+_-]{1,80}')
NAME_PATTERN = re.compile(r'[0-9A-Za-z.+_-]{1,80}')
FOOTER_PREFIX = 'GamerHQ post · '
COMMUNITY_LIMIT = 3500
TECHNICAL_LIMIT = 1800
MAX_PREVIEWS = 5
# Public, managed channels a post may target. Never private or Staff channels.
CHANNELS = frozenset({'announcements', 'general', 'guide', 'community-events', 'event-announcements'})


@dataclass(frozen=True)
class Post:
    post_id: str
    channel: str
    title: str
    community: str
    technical: str
    # Logical names of channels this post introduces (front matter ``new_channels``).
    new_channels: tuple = ()


def _state_key(guild_id, post_id):
    return f'bot_post:{guild_id}:{post_id}'


def parse(text, post_id, *, require_expiry=False, today=None):
    meta, lines = {}, text.splitlines()
    if lines and lines[0].strip() == '---':
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == '---'), None)
        if end is None:
            return None
        for line in lines[1:end]:
            key, _, value = line.partition(':')
            meta[key.strip().lower()] = value.strip()
        lines = lines[end + 1:]
    channel = meta.get('channel', 'announcements')
    if channel not in CHANNELS:
        return None
    if require_expiry:
        try:
            if dt.date.fromisoformat(meta.get('expires', '')) < (today or dt.date.today()):
                return None
        except ValueError:
            return None
    title, sections, current = '', {'community': []}, 'community'
    for line in lines:
        if line.startswith('# ') and not title:
            title = line[2:].strip()
        elif line.startswith('## ') and line[3:].strip().lower() in {'community', 'technical'}:
            current = line[3:].strip().lower()
            sections[current] = []
        else:
            sections[current].append(line)
    community = '\n'.join(sections['community']).strip()
    technical = '\n'.join(sections.get('technical', [])).strip()
    if not title or not community:
        return None
    new_channels = tuple(name for name in (part.strip().lstrip('#') for part in
                                           meta.get('new_channels', '').split(','))
                         if NAME_PATTERN.fullmatch(name))[:10]
    return Post(post_id, channel, title[:200], community[:COMMUNITY_LIMIT], technical[:TECHNICAL_LIMIT],
                new_channels)


# Owner wish 2026-12-20: Discord does not add new channels to existing members'
# channel list while server onboarding is on. A post that introduces channels
# links them and says once how to see every new channel automatically.
NEW_CHANNELS_HINT = ('Not in your channel list yet? Click a link above, or open **Browse Channels** '
                     'at the top of the channel list. Tip: right-click the server name and turn on '
                     '**Show All Channels**, then new channels appear automatically.')


def new_channels_text(post):
    if not post.new_channels:
        return ''
    links = ' · '.join('{' + name + '}' for name in post.new_channels)
    return f'\n\n🆕 **New channels:** {links}\n{NEW_CHANNELS_HINT}'


def _read(path):
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return None


def release_post(version, *, root=None):
    if not NAME_PATTERN.fullmatch(version or ''):
        return None
    text = _read((root or RELEASES) / f'{version}.md')
    return parse(text, f'release-{version}') if text else None


def load(post_id, *, releases=None, posts=None, today=None):
    if not ID_PATTERN.fullmatch(post_id or ''):
        return None
    kind, _, name = post_id.partition('-')
    if kind == 'release':
        return release_post(name, root=releases)
    text = _read((posts or POSTS) / f'{name}.md')
    return parse(text, post_id, require_expiry=True, today=today) if text else None


def _event_key(guild_id, post_id):
    return f'bot_post_event:{guild_id}:{post_id}'


def load_for(guild_id, post_id):
    """Repository posts, plus event announcements prepared in this server (Announce Event)."""
    if (post_id or '').startswith('event-') and ID_PATTERN.fullmatch(post_id):
        text = db.get_setting(_event_key(guild_id, post_id))
        return parse(text, post_id) if text else None
    return load(post_id)


async def offer_event(guild, post_id, text):
    """Private preview of an event announcement; the owner edits, sends or skips it as usual."""
    from services import server_log_service
    post = parse(text, post_id)
    if post is None or not post_id.startswith('event-') or not ID_PATTERN.fullmatch(post_id):
        raise ValueError('The event announcement could not be prepared.')
    destination = server_log_service.channel(guild)
    if destination is None:
        raise ValueError('The Staff server-log is missing, so no preview can be shown. Nothing was posted.')
    with db.connect() as connection:
        cursor = connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                                    (_state_key(guild.id, post_id), 'offered'))
        if cursor.rowcount != 1:
            return None
    db.set_setting(_event_key(guild.id, post_id), text)
    return await destination.send(
        content=(f'📣 **Event announcement preview for #{post.channel}**: nothing has been posted yet. '
                 'The server owner can **Edit**, **Send** or **Skip** it.'),
        embeds=embeds(guild, post), view=PostReviewView(), allowed_mentions=discord.AllowedMentions.none())


def _override_key(guild_id, post_id):
    return f'bot_post_override:{guild_id}:{post_id}'


def for_guild(guild_id, post):
    """The owner's edited wording (Edit before Send) replaces the file text for this server."""
    if post is None:
        return None
    raw = db.get_setting(_override_key(guild_id, post.post_id))
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return post
    fields = {k: str(data[k]) for k in ('title', 'community', 'technical') if isinstance(data.get(k), str)}
    return dataclasses.replace(post, **fields)


def save_override(guild_id, post_id, title, community, technical):
    db.set_setting(_override_key(guild_id, post_id),
                   json.dumps({'title': title, 'community': community, 'technical': technical}))


def pending(version, *, releases=None, posts=None, today=None):
    """Release announcement first, then unexpired ad-hoc posts in name order."""
    result = [release_post(version, root=releases)]
    for path in sorted((posts or POSTS).glob('*.md')):
        if NAME_PATTERN.fullmatch(path.stem):
            result.append(load(f'post-{path.stem}', posts=posts, today=today))
    return [post for post in result if post is not None]


def resolve(guild, text):
    """``{channel-name}`` placeholders become mentions; ``{progression-board}`` too."""
    from cogs.server import resolve_channel_placeholders
    if '{progression-board}' in text:
        raw = db.get_setting('progression_board_channel_id')
        board = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
        text = text.replace('{progression-board}', board.mention if board else 'the Progression board')
    return resolve_channel_placeholders(guild, text)


def embeds(guild, post, *, public=False):
    """Community text for members; the technical part only in the private staff preview.

    Owner wish 2026-12-17: normal members do not need technical details, so
    Send posts the community text alone and the technical part stays in server-log.
    """
    result = [discord.Embed(title=post.title, description=resolve(guild, post.community + new_channels_text(post)),
                            colour=discord.Colour.blurple())]
    if post.technical and not public:
        result.append(discord.Embed(title='🔧 Technical details (staff only, not posted)',
                                    description=resolve(guild, post.technical),
                                    colour=discord.Colour.dark_grey()))
    if not public:
        # The footer identifies the preview for its buttons; members do not need it
        # (owner wish 2026-12-17, like the member cards).
        result[-1].set_footer(text=f'{FOOTER_PREFIX}{post.post_id}')
    return result


def target_channel(guild, name):
    """Only the persisted managed channel; never discover by name."""
    if name not in CHANNELS:
        return None
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}')
    value = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if value is None or not isinstance(value, discord.TextChannel):
        return None
    permissions = value.permissions_for(guild.me)
    return value if permissions.view_channel and permissions.send_messages and permissions.embed_links else None


def _transition(guild_id, post_id, expected, new):
    with db.connect() as connection:
        cursor = connection.execute('UPDATE settings SET value=? WHERE key=? AND value=?',
                                    (new, _state_key(guild_id, post_id), expected))
        return cursor.rowcount == 1


def state(guild_id, post_id):
    return db.get_setting(_state_key(guild_id, post_id))


async def offer(guild, version, **sources):
    """Post one private preview per guild and post. Returns the number posted."""
    from services import server_log_service
    destination = server_log_service.channel(guild)
    if destination is None:
        return 0
    posted = 0
    for post in pending(version, **sources):
        if posted >= MAX_PREVIEWS:
            break
        preview_key = f'bot_post_preview:{guild.id}:{post.post_id}'
        with db.connect() as connection:
            cursor = connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                                        (_state_key(guild.id, post.post_id), 'offered'))
            if cursor.rowcount != 1:
                # A preview from before the Edit button (2026-12-17) is offered once
                # more so the owner can edit it; either preview's buttons work once.
                if state(guild.id, post.post_id) != 'offered':
                    continue
                cursor = connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                                            (preview_key, 'reoffered'))
                if cursor.rowcount != 1:
                    continue
            else:
                connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                                   (preview_key, 'offered'))
        try:
            await destination.send(
                content=(f'📣 **Post preview for #{post.channel}**: nothing has been posted yet. Only the '
                         'server owner can send it, exactly as shown below.'),
                embeds=embeds(guild, post), view=PostReviewView(),
                allowed_mentions=discord.AllowedMentions.none())
            posted += 1
        except Exception:
            log.warning('Bot post preview unavailable; no automatic resend.')
    return posted


def _post_id_from(message):
    for embed in getattr(message, 'embeds', None) or []:
        text = getattr(getattr(embed, 'footer', None), 'text', None) or ''
        if text.startswith(FOOTER_PREFIX) and ID_PATTERN.fullmatch(text[len(FOOTER_PREFIX):]):
            return text[len(FOOTER_PREFIX):]
    return None


class PostReviewView(SafeView):
    """Stateless persistent entry; the post comes from the bot's own preview footer."""

    def __init__(self):
        super().__init__(timeout=None)

    async def _context(self, interaction):
        guild = interaction.guild
        if guild is None or interaction.user.id != guild.owner_id:
            await interaction.response.send_message('Only the server owner can send or skip bot posts.',
                                                    ephemeral=True)
            return None
        message = interaction.message
        post_id = _post_id_from(message) if message and message.author == guild.me else None
        current = state(guild.id, post_id) if post_id else None
        if current != 'offered':
            await interaction.response.send_message(
                f'This preview is no longer open (status: {current or "unknown"}). Nothing was sent.',
                ephemeral=True)
            return None
        return guild, post_id

    @discord.ui.button(label='Send', style=discord.ButtonStyle.success, custom_id='gamerhq:bot-post:send')
    async def send(self, interaction, button):
        context = await self._context(interaction)
        if context is None:
            return
        guild, post_id = context
        post = for_guild(guild.id, load_for(guild.id, post_id))
        destination = target_channel(guild, post.channel) if post else None
        if destination is None:
            return await interaction.response.send_message(
                'The post text or its managed channel is unavailable. Nothing was sent; '
                'check Server Management → Health.', ephemeral=True)
        if not _transition(guild.id, post_id, 'offered', 'sending'):
            return await interaction.response.send_message('Already handled. Nothing was sent again.', ephemeral=True)
        try:
            sent = await destination.send(embeds=embeds(guild, post, public=True), allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            _transition(guild.id, post_id, 'sending', 'failed')
            log.warning('Bot post send failed or is uncertain; no automatic resend.')
            return await interaction.response.edit_message(
                content=(f'⚠️ Sending failed or is uncertain. Check {destination.mention} before posting '
                         'manually; the bot will not resend.'), view=None)
        _transition(guild.id, post_id, 'sending', f'sent:{sent.id}')
        await interaction.response.edit_message(content=f'✅ Posted in {destination.mention}: {sent.jump_url}',
                                                view=None)

    @discord.ui.button(label='Edit', style=discord.ButtonStyle.primary, custom_id='gamerhq:bot-post:edit')
    async def edit(self, interaction, button):
        context = await self._context(interaction)
        if context is None:
            return
        guild, post_id = context
        post = for_guild(guild.id, load_for(guild.id, post_id))
        if post is None:
            return await interaction.response.send_message('The post text is unavailable. Nothing changed.',
                                                           ephemeral=True)
        await interaction.response.send_modal(PostEditModal(post))

    @discord.ui.button(label='Skip', style=discord.ButtonStyle.secondary, custom_id='gamerhq:bot-post:skip')
    async def skip(self, interaction, button):
        context = await self._context(interaction)
        if context is None:
            return
        guild, post_id = context
        if not _transition(guild.id, post_id, 'offered', 'skipped'):
            return await interaction.response.send_message('Already handled.', ephemeral=True)
        await interaction.response.edit_message(content='Skipped. Nothing was posted.', view=None)


class PostEditModal(discord.ui.Modal, title='Edit post before sending'):
    """Owner wish 2026-12-17: adjust the wording; the preview shows the result, Send posts it."""

    def __init__(self, post):
        super().__init__(timeout=900)
        self.post_id = post.post_id
        self.title_input = discord.ui.TextInput(label='Title', default=post.title[:256], max_length=256)
        self.community = discord.ui.TextInput(label='Community text', style=discord.TextStyle.paragraph,
                                              default=post.community[:4000], max_length=4000)
        self.technical = discord.ui.TextInput(label='Technical details (empty = none)', required=False,
                                              style=discord.TextStyle.paragraph,
                                              default=(post.technical or '')[:4000], max_length=4000)
        for item in (self.title_input, self.community, self.technical):
            self.add_item(item)

    async def on_submit(self, interaction):
        guild = interaction.guild
        if guild is None or interaction.user.id != guild.owner_id:
            return await interaction.response.send_message('Only the server owner can edit bot posts.',
                                                           ephemeral=True)
        if state(guild.id, self.post_id) != 'offered':
            return await interaction.response.send_message('This preview is no longer open. Nothing changed.',
                                                           ephemeral=True)
        save_override(guild.id, self.post_id, str(self.title_input.value).strip(),
                      str(self.community.value).strip(), str(self.technical.value).strip())
        post = for_guild(guild.id, load_for(guild.id, self.post_id))
        await interaction.response.edit_message(embeds=embeds(guild, post), view=PostReviewView())
