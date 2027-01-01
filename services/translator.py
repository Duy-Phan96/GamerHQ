"""Translator channel: one channel where everybody writes and reads in their own language.

The Translator Skill keeps the rules, the language settings and the original texts. A separate
service on the same server translates. This module is the bot's side of both: calls, texts, the
channel and its pinned message. Message texts are never logged.
"""
from __future__ import annotations

import asyncio
import difflib
import hashlib
import logging
import os
import unicodedata

import aiohttp
import discord

from database import db

log = logging.getLogger(__name__)

SKILL_ID = 'translator'
ENGLISH = 'en'
CHANNEL_NAME = '🌍・world-chat'
HEADER = '# 🌍 World Chat'
BUTTON_ID = 'gamerhq:translator:'
# The container's name in the bot's own Docker network; never a public address.
SERVICE_URL = os.getenv('GAMERHQ_TRANSLATOR_URL', '').strip().rstrip('/') or 'http://gamerhq-translator:8080'
# The service answers within 30 seconds, also when it is busy.
SERVICE_TIMEOUT = 35
# The service accepts 2,000 characters. A longer English text could not be translated again.
MAX_ENGLISH = 2000

# What the bot itself needs in the channel.
NEEDED = {'view_channel': 'View Channel', 'read_message_history': 'Read Message History',
          'send_messages': 'Send Messages', 'embed_links': 'Embed Links', 'pin_messages': 'Pin Messages',
          'manage_channels': 'Manage Channels', 'manage_roles': 'Manage Permissions'}


class TurnedOff(Exception):
    """The Skill is not installed, not enabled or cannot answer."""


class NotTranslated(Exception):
    """The service has no result. ``code`` is one of its error codes or ``unreachable``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


async def call(bot, guild_id, name, payload=None, *, actor_id=None):
    """Ask the Translator Skill of this server."""
    from skill_runtime.runtime.management_router import SkillManagementConflictError, SkillManagementError
    runtime = getattr(bot, 'skill_runtime', None)
    if runtime is None or not runtime.registry.contains(SKILL_ID):
        raise TurnedOff(name)
    try:
        return await runtime.call_management(
            guild_id=guild_id, skill_id=SKILL_ID, contract_id=f'translator.{name}.v1',
            payload=payload or {}, actor_id=actor_id)
    except SkillManagementConflictError:
        raise
    except SkillManagementError as error:
        raise TurnedOff(name) from error


async def require_enabled(bot, guild_id):
    """A disabled Skill still answers calls, so writing and reading ask first. Deleting always works."""
    runtime = getattr(bot, 'skill_runtime', None)
    if runtime is None or not await runtime.state.is_enabled(guild_id=guild_id, skill_id=SKILL_ID):
        raise TurnedOff('disabled')


async def _request(method, path, payload=None, timeout=SERVICE_TIMEOUT):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.request(method, SERVICE_URL + path, json=payload, allow_redirects=False) as response:
                return response.status, await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
        log.warning('Translator service not reachable error=%s', type(error).__name__)
        raise NotTranslated('unreachable') from None


async def translate(text, target, *, source=None, hint=None):
    """Returns the translation and the language of the text."""
    payload = {'text': text, 'target': target}
    if source:
        payload['source'] = source
    if hint:
        payload['hint'] = hint
    status, body = await _request('POST', '/v1/translate', payload)
    if status == 200 and isinstance(body, dict) and isinstance(body.get('text'), str) and body['text'].strip():
        return body['text'], body.get('source')
    code = body.get('error') if isinstance(body, dict) else None
    if code != 'language_unclear':
        log.warning('Translator service gave no result status=%s code=%s', status, code)
    raise NotTranslated(code or 'engine_failed')


async def reachable():
    try:
        return (await _request('GET', '/health', timeout=5))[0] == 200
    except NotTranslated:
        return False


# -- languages

def _plain(text):
    """Without case and accents, so "turkce" finds "Türkçe" and "tieng viet" finds "Tiếng Việt"."""
    parts = unicodedata.normalize('NFKD', text.casefold())
    return ''.join(char for char in parts if not unicodedata.combining(char)).replace('ı', 'i').strip()


def find_languages(languages, query):
    """The languages for a search text and whether they are certain or only similar.

    Best kind of match first: exact name or code, beginning of a word, part of a name, then
    similar spelling ("Vietnamesisch", "Germn").
    """
    wanted = _plain(query)
    if not wanted:
        return [], True
    names = [(row, [_plain(row['ownName']), _plain(row['name'])]) for row in languages]
    exact = [row for row, own in names if wanted in own or wanted == row['code'].casefold()]
    if exact:
        return exact, True
    begins = [row for row, own in names if any(f' {name}'.replace('(', ' ').find(f' {wanted}') >= 0 for name in own)]
    part = [row for row, own in names if row not in begins and any(wanted in name for name in own)]
    if begins or part:
        return begins + part, True
    rated = [(max(difflib.SequenceMatcher(None, wanted, name).ratio() for name in own), row) for row, own in names]
    similar = sorted((item for item in rated if item[0] >= 0.7), key=lambda item: -item[0])
    return [row for _, row in similar[:5]], False


# -- channel

def message_key(guild):
    return f'translator_message:{guild.id}'


def hash_key(guild):
    return f'translator_hash:{guild.id}'


def channel(guild, config):
    found = guild.get_channel(int(config['channelId'])) if config.get('channelId') else None
    return found if isinstance(found, discord.TextChannel) else None


def intro_text(config):
    return (
        f'{HEADER}\n'
        'Write in your own language: type `/say` and your text. Everybody sees it in English.\n'
        'Press **Translate** under a message to read it in your language. Only you see that.\n\n'
        f'-# A program translates here and can be wrong. Your original text is deleted after '
        f'{config["retentionDays"]} {"day" if config["retentionDays"] == 1 else "days"}, or together with your message.'
    )


def used_by(guild, channel_id):
    """The feature that already uses this channel, so its rules are never overwritten."""
    with db.connect() as conn:
        rows = conn.execute('SELECT key FROM settings WHERE value=? AND key LIKE ?',
                            (str(channel_id), f'managed_channel:{guild.id}:%')).fetchall()
    return rows[0]['key'].rsplit(':', 1)[-1] if rows else None


def missing_permissions(target):
    allowed = target.permissions_for(target.guild.me)
    return [label for name, label in NEEDED.items() if not getattr(allowed, name)]


async def lock(target):
    """Members read and use commands there, but cannot write normal messages."""
    from services.onboarding_service import READ_ONLY_INTERACTIVE, guide_overwrites
    overwrites = guide_overwrites(target, mode=READ_ONLY_INTERACTIVE)
    if overwrites != target.overwrites:
        await target.edit(overwrites=overwrites, reason='Translator channel: members write with /say')


async def create_channel(guild):
    """A new channel in COMMUNITY, read-only from its first moment."""
    from services.community_structure_service import core_category
    from services.onboarding_service import READ_ONLY_INTERACTIVE, guide_overwrites
    from types import SimpleNamespace
    parent = core_category(guild, 'community')
    inherited = dict(parent.overwrites) if parent is not None else {}
    blank = SimpleNamespace(guild=guild, id=None, name=CHANNEL_NAME, overwrites=inherited,
                            overwrites_for=lambda target: inherited.get(target, discord.PermissionOverwrite()))
    return await guild.create_text_channel(
        CHANNEL_NAME, category=parent, overwrites=guide_overwrites(blank, mode=READ_ONLY_INTERACTIVE),
        reason='Translator channel')


async def publish(guild, config, view, *, force=False):
    """Create or edit the pinned message; unchanged text costs no call."""
    from services.server_service import upsert_fixed_message
    target = channel(guild, config)
    if target is None:
        return False
    content = intro_text(config)
    digest = hashlib.sha256(f'{target.id}\n{content}'.encode()).hexdigest()
    if not force and db.get_setting(hash_key(guild)) == digest and db.get_setting(message_key(guild)):
        return False
    await upsert_fixed_message(target, setting_key=message_key(guild), content=content, pin=True, view=view,
                               recover_match=lambda m: (m.content or '').startswith(HEADER),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(hash_key(guild), digest)
    return True


async def remove_post(guild, config):
    """The channel changed: take the pinned message out of the old one."""
    target, raw = channel(guild, config), db.get_setting(message_key(guild)) or ''
    if target is None or not raw.isdecimal():
        return
    try:
        await target.get_partial_message(int(raw)).delete()
    except discord.HTTPException:
        log.debug('Old translator message not removed guild=%s', guild.id)


def post_embed(member, english):
    """An embed shows name and picture of the member without the Manage Webhooks permission."""
    return discord.Embed(description=english, color=discord.Color.blurple()).set_author(
        name=member.display_name[:256], icon_url=member.display_avatar.url)


def english_of(message):
    """The English text of a message the bot posted."""
    return (message.embeds[0].description if message is not None and message.embeds else None) or ''


# -- answers

SERVICE_DOWN = '⚠️ The translator is not available right now. Please try again in a few minutes.'
SERVICE_BUSY = '⏳ Many people are translating right now. Please try again in a moment.'
SKILL_OFF = 'ℹ️ The translator is turned off on this server right now.'


def service_text(code):
    return SERVICE_BUSY if code == 'busy' else SERVICE_DOWN


def refusal(result):
    """Why the text was not posted."""
    reason = result.get('reason')
    if reason == 'wrong_channel':
        return f'ℹ️ `/say` works in <#{result["channelId"]}>.'
    return {
        'no_channel': 'ℹ️ The translator channel is not set up yet.',
        'empty': 'ℹ️ Your text is empty.',
        'too_long': f'ℹ️ Your text is too long. Up to {result.get("limit")} characters are possible.',
        'cooldown': f'⏳ You can write again in {result.get("retryAfter")} seconds.',
        'masked_link': 'ℹ️ Links behind other words are not allowed. Please paste the full link.',
        'blocked': '🚫 Your text contains a word that is not allowed here.',
    }.get(reason, SERVICE_DOWN)


def with_own_text(answer, text):
    """Nothing the member wrote is lost: the private answer holds it, ready to copy."""
    room = 1990 - len(answer) - len('\n\nYour text:\n```\n\n```')
    own = text.replace('```', "'''")
    return f'{answer}\n\nYour text:\n```\n{own[:room]}\n```'
