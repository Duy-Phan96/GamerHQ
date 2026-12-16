"""Owner-approved community release announcements.

A reviewed text file ``data/release_announcements/<VERSION>.md`` ships with the
release. After a deployment the bot posts a private preview to the Staff
``server-log``; nothing reaches ``#announcements`` until the server owner presses
Send. Every version is sent at most once per guild; an uncertain send is never
retried automatically.
"""
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import discord

from database import db
from services.response_service import SafeView

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'release_announcements'
VERSION_PATTERN = re.compile(r'[0-9A-Za-z.+-]{1,64}')
FOOTER_PREFIX = 'Release '
COMMUNITY_LIMIT = 3500
TECHNICAL_LIMIT = 1800


@dataclass(frozen=True)
class Announcement:
    version: str
    title: str
    community: str
    technical: str


def _state_key(guild_id, version):
    return f'release_announcement:{guild_id}:{version}'


def load(version, *, root=None):
    """Parse ``# Title``, ``## Community`` and optional ``## Technical`` sections."""
    if not VERSION_PATTERN.fullmatch(version or ''):
        return None
    path = (root or ROOT) / f'{version}.md'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return None
    title, sections, current = '', {}, None
    for line in text.splitlines():
        if line.startswith('# ') and not title:
            title = line[2:].strip()
        elif line.startswith('## '):
            current = line[3:].strip().lower()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    body = {name: '\n'.join(lines).strip() for name, lines in sections.items()}
    community = body.get('community', '')
    if not title or not community:
        return None
    return Announcement(version, title[:200], community[:COMMUNITY_LIMIT],
                        body.get('technical', '')[:TECHNICAL_LIMIT])


def embeds(announcement):
    """Exactly what members see: community text first, short technical part second."""
    result = [discord.Embed(title=announcement.title, description=announcement.community,
                            colour=discord.Colour.blurple())]
    if announcement.technical:
        result.append(discord.Embed(title='🔧 Technical details', description=announcement.technical,
                                    colour=discord.Colour.dark_grey()))
    result[-1].set_footer(text=f'{FOOTER_PREFIX}{announcement.version}')
    return result


def announcement_channel(guild):
    """Only the persisted managed announcements channel; never discover by name."""
    raw = db.get_setting(f'managed_channel:{guild.id}:announcements')
    value = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if value is None or not isinstance(value, discord.TextChannel):
        return None
    permissions = value.permissions_for(guild.me)
    return value if permissions.view_channel and permissions.send_messages and permissions.embed_links else None


def _transition(guild_id, version, expected, new):
    with db.connect() as connection:
        cursor = connection.execute('UPDATE settings SET value=? WHERE key=? AND value=?',
                                    (new, _state_key(guild_id, version), expected))
        return cursor.rowcount == 1


def state(guild_id, version):
    return db.get_setting(_state_key(guild_id, version))


async def offer(guild, version, *, root=None):
    """Post one private preview per guild and version. Returns True when posted."""
    from services import server_log_service
    announcement = load(version, root=root)
    if announcement is None:
        return False
    destination = server_log_service.channel(guild)
    if destination is None:
        return False
    with db.connect() as connection:
        cursor = connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                                    (_state_key(guild.id, version), 'offered'))
        if cursor.rowcount != 1:
            return False
    try:
        await destination.send(
            content=('📣 **Release announcement preview**: nothing has been posted yet. Only the '
                     'server owner can send it to the announcements channel, exactly as shown below.'),
            embeds=embeds(announcement), view=AnnouncementReviewView(),
            allowed_mentions=discord.AllowedMentions.none())
        return True
    except Exception:
        log.warning('Release announcement preview unavailable; no automatic resend.')
        return False


def _version_from(message):
    for embed in getattr(message, 'embeds', None) or []:
        text = getattr(getattr(embed, 'footer', None), 'text', None) or ''
        if text.startswith(FOOTER_PREFIX):
            candidate = text[len(FOOTER_PREFIX):]
            if VERSION_PATTERN.fullmatch(candidate):
                return candidate
    return None


async def _finish(interaction, text):
    await interaction.response.edit_message(content=text, view=None)


class AnnouncementReviewView(SafeView):
    """Stateless persistent entry; the version comes from the bot's own preview footer."""

    def __init__(self):
        super().__init__(timeout=None)

    async def _context(self, interaction):
        guild = interaction.guild
        if guild is None or interaction.user.id != guild.owner_id:
            await interaction.response.send_message(
                'Only the server owner can send or skip release announcements.', ephemeral=True)
            return None
        message = interaction.message
        version = _version_from(message) if message and message.author == guild.me else None
        if version is None or state(guild.id, version) != 'offered':
            current = state(guild.id, version) if version else None
            await interaction.response.send_message(
                f'This preview is no longer open (status: {current or "unknown"}). Nothing was sent.',
                ephemeral=True)
            return None
        return guild, version

    @discord.ui.button(label='Send to announcements', style=discord.ButtonStyle.success,
                       custom_id='gamerhq:release-announcement:send')
    async def send(self, interaction, button):
        context = await self._context(interaction)
        if context is None:
            return
        guild, version = context
        announcement = load(version)
        destination = announcement_channel(guild)
        if announcement is None or destination is None:
            return await interaction.response.send_message(
                'The announcement text or the managed announcements channel is unavailable. '
                'Nothing was sent; check Server Management → Health.', ephemeral=True)
        if not _transition(guild.id, version, 'offered', 'sending'):
            return await interaction.response.send_message('Already handled. Nothing was sent again.', ephemeral=True)
        try:
            posted = await destination.send(embeds=embeds(announcement),
                                            allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            _transition(guild.id, version, 'sending', 'failed')
            log.warning('Release announcement send failed or is uncertain; no automatic resend.')
            return await _finish(interaction,
                f'⚠️ Sending {version} failed or is uncertain. Check {destination.mention} before posting manually; '
                'the bot will not resend.')
        _transition(guild.id, version, 'sending', f'sent:{posted.id}')
        await _finish(interaction, f'✅ Release {version} announced in {destination.mention}: {posted.jump_url}')

    @discord.ui.button(label='Skip', style=discord.ButtonStyle.secondary,
                       custom_id='gamerhq:release-announcement:skip')
    async def skip(self, interaction, button):
        context = await self._context(interaction)
        if context is None:
            return
        guild, version = context
        if not _transition(guild.id, version, 'offered', 'skipped'):
            return await interaction.response.send_message('Already handled.', ephemeral=True)
        await _finish(interaction, f'Release {version} announcement skipped. Nothing was posted.')
