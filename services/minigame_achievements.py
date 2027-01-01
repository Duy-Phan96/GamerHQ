"""Achievements for the minigames #counting and #monster-hunt (owner wish 2026-12-24).

Visible achievements are rows in ``ACHIEVEMENTS``. The hidden ones and what they ask for are
stored privately on the server (``services/private_achievements.py``); this module only tells
that module what happened. The Host sends one deduplicated Progression signal per deed;
Progression counts, unlocks and gives the XP. **Apply Template** adds missing rows once.

A signal is only sent after an achievement that listens to it was added:
Progression remembers every key, so an earlier signal could never count again.
"""
from __future__ import annotations

import json
import logging

import discord

from database import db
from services import private_achievements
from services.progression_fun import local

log = logging.getLogger(__name__)

PROVIDER = 'minigame'
LEGEND_ID = 'gamerhq-legend'


def _item(ident, name, emoji, description, signal, threshold=1, *, xp):
    condition = {'type': 'external_signal', 'provider': PROVIDER, 'signal': signal}
    if threshold > 1:
        condition['threshold'] = threshold
    return {'id': ident, 'name': name, 'emoji': emoji, 'description': description, 'xp': xp, 'enabled': True,
            'repeatable': False, 'collectionKind': 'standard', 'collectionCategory': 'community', 'condition': condition}


ACHIEVEMENTS = (
    _item('human-calculator', 'Human Calculator', '🔢', 'Count 100 right numbers in #counting.',
          'count_right', 100, xp=100),
    _item('monster-hunter', 'Monster Hunter', '🐲', 'Help beat 100 monsters.',
          'monster_beaten', 100, xp=200),
    _item('the-last-word', 'The Last Word', '⚔️', 'Land the last hit on 100 monsters.',
          'monster_last_hit', 100, xp=300),
)


# Only on a server whose friend links are on (services/friend_invites.py). It never counts for
# GamerHQ Legend: nobody has to recruit members to complete the collection.
FRIEND = _item('bring-a-friend', 'Bring a Friend', '🤝', 'Invite a friend who stays for 7 days. Not needed for GamerHQ Legend.',
               'friend_stayed', xp=100)


# ---------------------------------------------------------------- catalogue

def planned(config, guild_id):
    """(achievements with the missing ones added, how many were added). Existing entries stay as they are."""
    from services import friend_invites
    extra = (FRIEND,) if friend_invites.is_enabled(guild_id) else ()
    return merged(config, private_achievements.load(guild_id), extra)


def merged(config, private, extra=()):
    current = [dict(item) for item in (config or {}).get('achievements') or ()]
    known = {item.get('id') for item in current}
    missing = [dict(item) for item in (*ACHIEVEMENTS, *extra, *private['achievements']) if item['id'] not in known]
    exempt = {item['id'] for item in missing} & {FRIEND['id'], *private['notForLegend']}
    for item in current:
        condition = item.get('condition') or {}
        if exempt and item.get('id') == LEGEND_ID and condition.get('type') == 'collection_complete':
            item['condition'] = dict(condition, exclude=sorted({*condition.get('exclude', ()), *exempt}))
    return current + missing, len(missing)


def _key(guild_id):
    return f'minigame_achievement_signals:{guild_id}'


def remember(guild_id, config):
    """Store which signals the live configuration listens to."""
    conditions = [item.get('condition') or {} for item in (config or {}).get('achievements') or ()]
    signals = sorted({item['signal'] for item in conditions if item.get('provider') == PROVIDER})
    value = json.dumps(signals)
    if db.get_setting(_key(guild_id)) != value:
        db.set_setting(_key(guild_id), value)


def wanted(guild_id):
    return set(json.loads(db.get_setting(_key(guild_id)) or '[]'))


# ---------------------------------------------------------------- signals

def friend_stayed(guild_id, member_id, now):
    """One signal per member for good; the key names nobody else."""
    return _signal(guild_id, member_id, FRIEND['condition']['signal'], 'first', now)


def _signal(guild_id, member_id, signal, key, occurred_at):
    return {'memberId': int(member_id), 'provider': PROVIDER, 'signal': signal,
            'dedupeKey': f'{PROVIDER}:{signal}:{guild_id}:{member_id}:{key}'[:160], 'occurredAt': int(occurred_at)}


def right_number(guild_id, member_id, text, message_id):
    """Signals for a number that counted; ``text`` is exactly what the member typed."""
    at = discord.utils.snowflake_time(message_id).timestamp()
    return [_signal(guild_id, member_id, 'count_right', message_id, at),
            *private_achievements.signals(guild_id, member_id, 'number',
                                          {'right': True, 'text': text.strip(), 'id': message_id}, at)]


def wrong_number(guild_id, member_id, streak, message_id, state):
    """Signals for a mistake that broke a count of ``streak``; counts the day's mistakes in ``state``."""
    moment = discord.utils.snowflake_time(message_id)
    day, member = local(moment).date().isoformat(), str(member_id)
    if state['mistakes_day'] != day:
        state.update(mistakes_day=day, mistakes={})
    state['mistakes'][member] = mistake = state['mistakes'].get(member, 0) + 1
    return private_achievements.signals(guild_id, member_id, 'number', {
        'right': False, 'streak': streak, 'mistake': mistake, 'id': message_id}, moment.timestamp())


def last_hit_facts(monster, rank, damage, health_before, now):
    """What the last hit looked like; stored with the monster's reward."""
    return {'rank': rank, 'last': monster['last'][0][0], 'facts': {
        'damage': damage, 'health': health_before, 'left': monster.get('until', 0) - now,
        'hunters': len(monster['hunters'])}}


def monster_signals(guild_id, member_id, reward):
    """Signals for one hunter of a beaten monster; rewards from before this feature give none."""
    if 'rank' not in reward:
        return []
    last = str(member_id) == reward['last']
    names = ['monster_beaten'] + (['monster_last_hit'] if last else [])
    facts = {**reward.get('facts', {}), 'rank': reward['rank'], 'last': last, 'id': reward['key']}
    return [*(_signal(guild_id, member_id, name, reward['key'], reward['at']) for name in names),
            *private_achievements.signals(guild_id, member_id, 'monster', facts, reward['at'])]


async def send(bot, guild_id, signals):
    """Deliver the signals some achievement listens to; False when one has to be tried again."""
    from cogs.progression_activity import emit_progression_signal
    listening = wanted(guild_id) if signals else ()
    delivered = True
    for payload in signals:
        if payload['signal'] in listening:
            delivered = await emit_progression_signal(bot, guild_id, payload) and delivered
    return delivered
