"""Achievements for the minigames #counting and #monster-hunt (owner wish 2026-12-24).

Many hidden achievements are meant to become something GamerHQ is known for, so new ones
only need a row in ``ACHIEVEMENTS`` and, when no existing signal fits, one more signal below.
The Host observes what happened and sends one deduplicated Progression signal; Progression
counts, unlocks and gives the XP. **Apply Template** adds missing rows once.

A signal is only sent after Apply Template added an achievement that listens to it:
Progression remembers every key, so an earlier signal could never count again.
"""
from __future__ import annotations

import json
import logging

import discord

from database import db
from services.progression_fun import local

log = logging.getLogger(__name__)

PROVIDER = 'minigame'
HIDDEN_XP = 25
LEGEND_ID = 'gamerhq-legend'
# Mistakes that count per member and day, so nobody ruins the count on purpose to collect them.
MISTAKES_PER_DAY = 5
LONG_STREAK = 100
GIANT_RANKS = ('S', 'SS', 'SSS')
RANK_COUNT = 9
OVERKILL_DAMAGE = 6
BUZZER_SECONDS = 5 * 60


def _item(ident, name, emoji, description, signal, threshold=1, *, xp=HIDDEN_XP, kind='hidden'):
    condition = {'type': 'external_signal', 'provider': PROVIDER, 'signal': signal}
    if threshold > 1:
        condition['threshold'] = threshold
    return {'id': ident, 'name': name, 'emoji': emoji, 'description': description, 'xp': xp, 'enabled': True,
            'repeatable': False, 'collectionKind': kind, 'collectionCategory': 'community', 'condition': condition}


# Number in #counting -> its achievement. Only the member who typed exactly this number, when it was
# next, gets it. The last part gives the joke away once it is unlocked (owner 2026-12-24).
SPECIAL_NUMBERS = {
    42: ('the-answer', 'The Answer', '🌌',
         'the answer to life, the universe and everything'),
    67: ('six-seven', 'Six Seven', '🤷', 'the meme nobody can explain'),
    404: ('number-not-found', 'Number Not Found', '🔍', 'the error for a page that does not exist'),
    420: ('higher-and-higher', 'Higher and Higher', '🍃', 'the internet knows why'),
    1337: ('elite-counter', 'Elite Counter', '💻', 'old gamer slang for elite'),
}

ACHIEVEMENTS = (
    _item('human-calculator', 'Human Calculator', '🔢', 'Count 100 right numbers in #counting.',
          'count_right', 100, xp=100, kind='standard'),
    _item('monster-hunter', 'Monster Hunter', '🐲', 'Help beat 100 monsters.',
          'monster_beaten', 100, xp=200, kind='standard'),
    _item('the-last-word', 'The Last Word', '⚔️', 'Land the last hit on 100 monsters.',
          'monster_last_hit', 100, xp=300, kind='standard'),
    _item('math-is-hard', 'Math Is Hard', '🤡', 'Get the count wrong 100 times.', 'count_wrong', 100),
    _item('so-close', 'So Close', '💔', f'Break a count of {LONG_STREAK} or more.', 'count_streak_broken'),
    *(_item(ident, name, emoji, f'Type {number} when it is next: {joke}.', f'count_{number}')
      for number, (ident, name, emoji, joke) in SPECIAL_NUMBERS.items()),
    _item('one-of-each', 'One of Each', '🏆', 'Land the last hit on every monster rank, F to SSS.',
          'monster_rank_last_hit', RANK_COUNT),
    _item('giant-slayer', 'Giant Slayer', '🗿', 'Help beat a monster of rank S or higher.', 'monster_giant'),
    _item('overkill', 'Overkill', '💥', 'Hit for 6 or more when only 1 HP is left.', 'monster_overkill'),
    _item('buzzer-beater', 'Buzzer Beater', '⏰', 'Land the last hit in the last 5 minutes.', 'monster_buzzer'),
    _item('lone-wolf', 'Lone Wolf', '🐺', 'Beat a monster all alone.', 'monster_solo'),
)
# Need far more hunters than a small server has, so GamerHQ Legend does not ask for them.
NOT_FOR_LEGEND = ('giant-slayer', 'one-of-each')


# ---------------------------------------------------------------- catalogue

def planned(config):
    """(achievements with the missing ones added, how many were added). Existing entries stay as they are."""
    current = [dict(item) for item in (config or {}).get('achievements') or ()]
    known = {item.get('id') for item in current}
    missing = [dict(item) for item in ACHIEVEMENTS if item['id'] not in known]
    exempt = {item['id'] for item in missing} & set(NOT_FOR_LEGEND)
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

def _signal(guild_id, member_id, signal, key, occurred_at):
    return {'memberId': int(member_id), 'provider': PROVIDER, 'signal': signal,
            'dedupeKey': f'{PROVIDER}:{signal}:{guild_id}:{member_id}:{key}'[:160], 'occurredAt': int(occurred_at)}


def right_number(guild_id, member_id, text, message_id):
    """Signals for a number that counted; ``text`` is what the member typed ("042" is not 42)."""
    at = discord.utils.snowflake_time(message_id).timestamp()
    names = ['count_right'] + [f'count_{number}' for number in SPECIAL_NUMBERS if text.strip() == str(number)]
    return [_signal(guild_id, member_id, name, message_id, at) for name in names]


def wrong_number(guild_id, member_id, streak, message_id, state):
    """Signals for a mistake that broke a count of ``streak``; keeps the day's mistakes in ``state``."""
    moment = discord.utils.snowflake_time(message_id)
    day, member = local(moment).date().isoformat(), str(member_id)
    if state['mistakes_day'] != day:
        state.update(mistakes_day=day, mistakes={})
    made = state['mistakes'].get(member, 0)
    if made >= MISTAKES_PER_DAY:
        return []
    state['mistakes'][member] = made + 1
    names = ['count_wrong'] + (['count_streak_broken'] if streak >= LONG_STREAK else [])
    return [_signal(guild_id, member_id, name, message_id, moment.timestamp()) for name in names]


def last_hit_feats(monster, rank, damage, health_before, now):
    """What was special about the last hit; stored with the monster's reward."""
    feats = []
    if health_before == 1 and damage >= OVERKILL_DAMAGE:
        feats.append('monster_overkill')
    if 0 <= monster.get('until', 0) - now <= BUZZER_SECONDS:
        feats.append('monster_buzzer')
    if len(monster['hunters']) == 1:
        feats.append('monster_solo')
    return {'rank': rank, 'last': monster['last'][0][0], 'feats': feats}


def monster_signals(guild_id, member_id, reward):
    """Signals for one hunter of a beaten monster; rewards from before this feature give none."""
    if 'rank' not in reward:
        return []
    names = ['monster_beaten'] + (['monster_giant'] if reward['rank'] in GIANT_RANKS else [])
    signals = [_signal(guild_id, member_id, name, reward['key'], reward['at']) for name in names]
    if str(member_id) == reward['last']:
        signals += [_signal(guild_id, member_id, name, reward['key'], reward['at'])
                    for name in ('monster_last_hit', *reward['feats'])]
        # One key per rank: Progression counts every rank once, so nine signals are nine ranks.
        signals.append(_signal(guild_id, member_id, 'monster_rank_last_hit', reward['rank'], reward['at']))
    return signals


async def send(bot, guild_id, signals):
    """Deliver the signals some achievement listens to; False when one has to be tried again."""
    from cogs.progression_activity import emit_progression_signal
    listening = wanted(guild_id) if signals else ()
    delivered = True
    for payload in signals:
        if payload['signal'] in listening:
            delivered = await emit_progression_signal(bot, guild_id, payload) and delivered
    return delivered
