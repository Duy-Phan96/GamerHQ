"""Public read-only #faq, first channel in HELP & FEEDBACK (until 2026-12-22 in START HERE) (owner wish 2026-12-20).

The FAQ was first a message at the end of #guide; the owner wants its own text
channel. The server template creates it (blueprint ``❓・faq`` after #guide,
stored ID ``managed_channel:<guild>:faq``); every start keeps the single bot-owned FAQ
message up to date from ``data/faq/faq.md``. A channel the owner deletes is
marked removed by the structure observer and never created again.
"""
import hashlib
import logging
from pathlib import Path

import discord

from database import db
from services import progression_legends

log = logging.getLogger(__name__)

CHANNEL = 'faq'
LABEL = '❓・faq'
TITLE = '# ❓ FAQ'
SOURCE = Path(__file__).resolve().parents[1] / 'data' / 'faq' / 'faq.md'


def channel_key(guild):
    return f'managed_channel:{guild.id}:{CHANNEL}'


def message_key(guild):
    return f'faq_message:{guild.id}'


# Left out while the leaderboards are frozen (owner 2026-12-30).
LEADERBOARD_LINE = ' Legends compete for the **Top 100 Legends**.'


def text(*, leaderboards=True):
    source = SOURCE.read_text(encoding='utf-8').strip()
    return source if leaderboards else source.replace(LEADERBOARD_LINE, '')


def find(guild):
    """Stored identity first; a unique public same-name channel in HELP & FEEDBACK or START HERE is adopted."""
    from services.onboarding_service import alias, START_AREA
    raw = db.get_setting(channel_key(guild)) or ''
    stored = guild.get_channel(int(raw)) if raw.isdecimal() else None
    if isinstance(stored, discord.TextChannel):
        return stored
    matches = [c for c in guild.text_channels if alias(c.name) == CHANNEL]
    if len(matches) > 1:
        raise ValueError('MANUAL_REVIEW: several #faq channels exist. No duplicate was created.')
    if matches:
        category = getattr(matches[0], 'category', None)
        if category is None or alias(category.name) not in START_AREA:
            raise ValueError('MANUAL_REVIEW: #faq exists outside HELP & FEEDBACK. Move it there first.')
        return matches[0]
    return None


async def ensure(guild, changed, failed):
    """Apply Template step: the template creates #faq; adopt it and post the FAQ."""
    from services.channel_change_service import removed
    from services.onboarding_service import set_read_only
    if removed(guild, CHANNEL):
        return None
    try:
        channel = find(guild)
        if channel is None:
            return None
        if db.get_setting(channel_key(guild)) != str(channel.id):
            db.set_setting(channel_key(guild), channel.id)
            await set_read_only(channel)
        if await publish(guild):
            changed.append('[FAQ] FAQ posted in #faq')
        return channel
    except (ValueError, discord.HTTPException) as error:
        failed.append(f'[FAQ] {str(error)[:200]}')
        return None


async def publish(guild):
    """Create or edit the one FAQ message; never touches a missing channel."""
    from services.channel_change_service import removed
    from services.feature_guides import render
    from services.server_service import upsert_fixed_message
    if removed(guild, CHANNEL):
        return None
    raw = db.get_setting(channel_key(guild)) or ''
    channel = guild.get_channel(int(raw)) if raw.isdecimal() else None
    if not isinstance(channel, discord.TextChannel):
        return None
    try:
        source = text(leaderboards=progression_legends.is_open(guild.id))
    except OSError:
        # RC41: the image lacked data/faq; never break Apply Template or start.
        log.warning('FAQ text missing: %s', SOURCE)
        return None
    content = render(guild, source)
    hash_key = f'faq_hash:{guild.id}'
    digest = hashlib.sha256(content.encode()).hexdigest()
    if db.get_setting(hash_key) == digest and db.get_setting(message_key(guild)):
        return None
    try:
        message = await upsert_fixed_message(channel, setting_key=message_key(guild), content=content, pin=False,
                                             recover_match=lambda m: (m.content or '').startswith(TITLE),
                                             allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.warning('FAQ could not be published; review #faq.')
        return None
    db.set_setting(hash_key, digest)
    return message
