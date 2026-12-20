"""Feature guides in the public guide channel, synchronized from reviewed files.

Each ``data/guides/<NN>-<key>.md`` is one bot-owned message in the managed guide
channel. On startup the bot creates a missing guide, edits a changed one in place
and leaves unchanged ones alone, so a release never adds duplicates. The first line
(the guide title) identifies the message; keep it stable. Owner customizations via
the managed message editor are preserved by the shared upsert.
"""
import hashlib
import logging
import re
from pathlib import Path

import discord

from database import db

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'guides'
NAME_PATTERN = re.compile(r'\d{2}-[a-z0-9-]{1,40}')
MESSAGE_LIMIT = 1900
PLACEHOLDER = re.compile(r'\{([a-z0-9-]{1,60})\}')


def render(guild, text):
    """Resolve channel links; a channel that does not exist yet reads as plain ``#name``.

    Members must never see raw ``{placeholder}`` text (seen 2026-12-20 when the
    Streamer channels were created after the startup sync). The hash then changes
    once the channel exists, so the next sync turns it into a real link.
    """
    from services.bot_posts import resolve
    return PLACEHOLDER.sub(lambda match: '#' + match.group(1), resolve(guild, text))


def guides(*, root=None):
    result = []
    for path in sorted((root or ROOT).glob('*.md')):
        if not NAME_PATTERN.fullmatch(path.stem):
            continue
        text = path.read_text(encoding='utf-8').strip()
        if text.startswith('# ') and len(text) <= MESSAGE_LIMIT:
            result.append((path.stem.split('-', 1)[1], text))
    return result


def _keys(guild, key):
    return f'feature_guide:{guild.id}:{key}', f'feature_guide_hash:{guild.id}:{key}'


async def sync(guild, *, root=None, create=True):
    """Create or update changed guides. Returns the keys that were written.

    ``create=False`` only edits guides that were already posted (used after
    structure steps, so they never add messages outside the startup sync).
    """
    from services.community_structure_service import core_channel
    from services.server_service import upsert_fixed_message
    try:
        channel = core_channel(guild, 'guide')
    except Exception:
        return []
    if channel is None:
        return []
    written = []
    for key, text in guides(root=root):
        content = render(guild, text)
        setting_key, hash_key = _keys(guild, key)
        digest = hashlib.sha256(content.encode()).hexdigest()
        if db.get_setting(hash_key) == digest and db.get_setting(setting_key):
            continue
        title = text.splitlines()[0]
        stored = db.get_setting(setting_key)
        if not create and not stored:
            continue

        def match(message, title=title, stored=stored):
            return (stored is not None and str(message.id) == stored) or (message.content or '').startswith(title)
        try:
            await upsert_fixed_message(channel, setting_key=setting_key, content=content, pin=False,
                                       recover_match=match, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.warning('Feature guide %s could not be synchronized; review the guide channel.', key)
            continue
        db.set_setting(hash_key, digest)
        written.append(key)
    return written


async def refresh(guild):
    """Best-effort re-sync after a step that creates channels the guides link to."""
    try:
        return await sync(guild, create=False)
    except Exception:
        log.warning('Feature guides could not be refreshed; they update on the next start.')
        return []
