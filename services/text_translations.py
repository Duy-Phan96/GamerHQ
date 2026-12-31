"""Prepared translations of the texts everybody should have read: #guide and #rules.

Owner 2026-12-31: a **Translate** button only under the really important texts, with
translations written in advance. ``data/translations/<language>/<text>.md`` holds them; the
first line names the English text they belong to. ``tests/test_text_translations.py`` fails when
the English text changed and a translation did not. This does not use the Translator Skill's
service, so it also works while the translator is turned off.
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

import discord

from database import db

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'translations'
TEXTS = ('guide', 'rules')
# Language: own name, the line under every translation, and its addition when the live English text differs.
# Owner 2026-12-31: German first, another one when enough members speak it. A new language
# is a line here and a folder with both files.
LANGUAGES = {
    'de': ('Deutsch', 'Übersetzung. Es gilt der englische Text.', 'Er wurde seitdem geändert.'),
}
BUTTON_ID = 'gamerhq:texts:translate:'
HEADER = re.compile(r'<!-- english: ([0-9a-f]{12}) -->\n')
PLACEHOLDER = re.compile(r'\{([a-z-]+)\}')
MINIGAMES = ('counting', 'monster-hunt', 'coin-and-dice')


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def load(name, language):
    """The fingerprint of the English text and the translation with ``{channel}`` placeholders."""
    text = (ROOT / language / f'{name}.md').read_text(encoding='utf-8')
    header = HEADER.match(text)
    return (header.group(1) if header else None), HEADER.sub('', text, count=1).strip()


def _link(guild, name):
    from services.community_structure_service import channel_link
    if name in MINIGAMES:
        from services import counting
        found = counting.channel(guild, name)
        return found.mention if found else None
    if name == 'manage-voice':
        from services.managed_message_service import temporary_voice_board
        board = temporary_voice_board(guild)
        return board.mention if board else '`/voice manage`'
    if name == 'need-support':
        from services.ticket_service import mapped
        found = mapped(guild, name)
        return found.mention if found else '#need-support'
    return channel_link(guild, name)


def render(guild, name, language):
    """The translation with links; the minigames line disappears on servers without them."""
    lines = []
    for line in load(name, language)[1].split('\n'):
        links = {key: _link(guild, key) for key in PLACEHOLDER.findall(line)}
        if None in links.values():
            if not any(links.values()):
                continue
            links = {key: value or f'#{key}' for key, value in links.items()}
        lines.append(PLACEHOLDER.sub(lambda match: links[match.group(1)], line))
    return '\n'.join(lines)


def of_locale(locale):
    """Our language for a Discord language such as ``pt-BR``, or None."""
    code = str(locale or '').split('-')[0].lower()
    return code if code in LANGUAGES else None


async def preferred(interaction):
    """The language chosen in the translator, else the language of the member's Discord."""
    from services import translator
    try:
        await translator.require_enabled(interaction.client, interaction.guild_id)
        chosen = (await translator.call(interaction.client, interaction.guild_id, 'member',
                                        actor_id=interaction.user.id)).get('language')
        if of_locale(chosen):
            return of_locale(chosen)
    except Exception as error:
        # The translator is optional here; the button must work without it.
        if not isinstance(error, translator.TurnedOff):
            log.warning('Translator language not read error=%s', type(error).__name__)
    return of_locale(interaction.locale)


def changed_by_team(guild, name):
    """The live English text is an edited or older one, so the prepared translation can differ."""
    from services import managed_message_service as managed
    key = {'guide': f'central_guide:{guild.id}', 'rules': f'rules_board:{guild.id}'}[name]
    state = managed.load(key)
    if not state:
        return False
    from services.managed_rules import default_copy
    return bool(state.get('customized') or name == 'rules' and state.get('content') != default_copy(guild))


def embed(guild, name, language):
    _, note, changed = LANGUAGES[language]
    if changed_by_team(guild, name):
        note += f' {changed}'
    return discord.Embed(description=render(guild, name, language)[:4096],
                         color=discord.Color.blurple()).set_footer(text=note)


async def ensure_rules_button(guild):
    """At start: put the button under the verified rules message. Its text is never touched."""
    from services import managed_message_service as managed, managed_rules as rules
    key = rules.key(guild)
    if not db.get_setting(key):
        return False
    try:
        async with managed.lock(key):
            state = managed.load(key)
            if not state or state.get('retired') or state.get('pending'):
                return False
            message = await managed.inspect(guild, state)
            if getattr(message, 'components', []):
                return False
            await message.edit(view=rules.view(), allowed_mentions=discord.AllowedMentions.none())
            return True
    except Exception as error:
        log.warning('Translate button under #rules not added guild=%s error=%s', guild.id, type(error).__name__)
        return False
