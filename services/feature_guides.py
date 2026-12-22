"""Feature guides in the public guide channel, synchronized from reviewed files.

Since 2026-12-21 (owner) #guide holds only the main guide; ``data/guides`` has no
guide files and ``retire_legacy`` removes the old separate messages once.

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
from services.onboarding_service import shown_name

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'guides'
NAME_PATTERN = re.compile(r'\d{2}-[a-z0-9-]{1,40}')
MESSAGE_LIMIT = 1900
# Guides that were removed from data/guides; their bot message is deleted once.
RETIRED = ('streamer-hub', 'faq', 'missing-channels', 'xp-and-ranks', 'hobbies', 'member-cards',
           'gaming-chat', 'private-voice', 'event-requests', 'events', 'streamers')
# Old bot-owned messages that no longer belong in #guide (owner 2026-12-20):
# Temporary Voice lives in #manage-voice, the FAQ in #faq, the Streamer Hub
# guide was replaced by Streamers on GamerHQ.
LEGACY_TITLES = ('# 🔊 Temporary Voice', '# 🎥 Streamer Hub', '# ❓ FAQ')
MAIN_TITLE = '# 📘 GamerHQ Guide'
CLEANUP_KEY = 'guide_cleanup:{guild}:v2'
PLACEHOLDER = re.compile(r'\{([a-z0-9-]{1,60})\}')


def render(guild, text):
    """Resolve channel links; a channel that does not exist yet reads as plain ``#name``.

    Members must never see raw ``{placeholder}`` text (seen 2026-12-20 when the
    Streamer channels were created after the startup sync). The hash then changes
    once the channel exists, so the next sync turns it into a real link.
    """
    from services.bot_posts import resolve
    return PLACEHOLDER.sub(lambda match: '#' + shown_name(match.group(1)), resolve(guild, text))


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
    if create:
        await retire_legacy(guild, channel)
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


async def retire_legacy(guild, channel):
    """Leave exactly one bot message in #guide: the main GamerHQ Guide (owner 2026-12-21).

    Runs once per cleanup version. Every other message written by this bot in
    #guide (old feature guides, FAQ, Temporary Voice, duplicate main guides) is
    deleted; member messages stay. The main guide's old editor customization is
    dropped once so the bot keeps it current from now on.
    """
    marker = CLEANUP_KEY.format(guild=guild.id)
    if db.get_setting(marker) == '1':
        return []
    me = getattr(guild, 'me', None)
    if me is None:
        return []
    keep = str(db.get_setting(f'central_guide:{guild.id}') or '')
    removed = []
    try:
        mine = [message async for message in channel.history(limit=100)
                if getattr(message.author, 'id', None) == me.id]
        if not any(str(message.id) == keep for message in mine):
            # No stored main guide here: keep the newest bot main guide, if any.
            keep = next((str(m.id) for m in mine
                         if (m.content or '').split('\n', 1)[0].strip() == MAIN_TITLE), keep)
            if keep:
                db.set_setting(f'central_guide:{guild.id}', keep)
        for message in mine:
            if str(message.id) == keep:
                continue
            await message.delete()
            removed.append((message.content or '').split('\n', 1)[0].strip()[:80])
    except (discord.HTTPException, AttributeError):
        log.warning('Old #guide messages could not be cleaned up; review #guide.')
        return removed
    for key in RETIRED:
        for setting in _keys(guild, key):
            if db.get_setting(setting):
                db.set_setting(setting, '')
    _reset_main_guide(guild)
    db.set_setting(marker, '1')
    return removed


def _reset_main_guide(guild):
    """Drop an old editor customization of the main guide once; the default applies again."""
    from services import managed_message_service as managed
    key = f'central_guide:{guild.id}'
    try:
        state = managed.load(key)
    except Exception:
        return
    if state and state.get('customized'):
        managed.store({**state, 'customized': False, 'content': state.get('default_content', state['content']),
                       'version': state.get('version', 0) + 1})
