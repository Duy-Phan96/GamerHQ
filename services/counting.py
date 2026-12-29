"""🎲 MINIGAMES → #counting (owner 2026-12-24): members and the bot count up together.

Rules: one number per message, always the next one, never the same person twice in
a row. A mistake sets the count back to 0, also when two people send the same number:
the second one is wrong. There is no end; every ``MILESTONE`` the bot celebrates and
tells staff. The rules are pinned and posted again once a day.

The bot needs Discord's **Message Content Intent** to read the numbers. It uses the
intent only when the owner switched it on in the Developer Portal (``bot.py``); until
then the game is paused and says so. Only messages in #counting are looked at, and
only the state below is stored (one setting per server), never message text.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import re
from datetime import datetime, timedelta, timezone

import discord

from database import db
from services import minigame_achievements

log = logging.getLogger(__name__)

CATEGORY = 'minigames'
CATEGORY_LABEL = '🎲 MINIGAMES'
CHANNEL = 'counting'
HEADER = '# 🔢 Counting'
MILESTONE = 1000
# The bot counts once in each third of this UTC window, so its turns spread over the day.
BOT_HOURS = (8, 22)
BOT_TURNS = 3
# It also joins in after this many right numbers, so two members cannot just alternate (owner 2026-12-29).
JOIN_AFTER = (8, 18)
# A member who typed the same number while the bot sent its own is not blamed (Discord IDs: milliseconds << 22).
CROSSED_IDS = 3000 << 22
# The rules are posted again once a day from this UTC hour on; the pin alone gets overlooked.
RULES_HOUR = 16
NUMBER = re.compile(r'[0-9]{1,9}')
PORTAL_HINT = ('[MINIGAMES] #counting is paused: switch on Message Content Intent for this bot at '
               'https://discord.com/developers/applications → your app → Bot, then restart the bot.')

COUNTED, MILESTONE_REACHED, WAITING, WRONG, TWICE, CROSSED = 'counted', 'milestone', 'waiting', 'wrong', 'twice', 'crossed'


# ---------------------------------------------------------------- state

def state_key(guild):
    return f'counting_state:{guild.id}'


def message_key(guild):
    return f'counting_message:{guild.id}'


def hash_key(guild):
    return f'counting_hash:{guild.id}'


def load(guild):
    """count, last member/message, newest message seen, record, today's bot turns, daily rules post, today's mistakes.

    ``since``: right numbers since the bot's last one; at ``join_at`` it joins in. ``bot``: its last message.
    """
    state = dict(count=0, member=0, message=0, seen=0, best=0, warned=0, day='', turns=[],
                 rules_day='', rules_message=0, mistakes_day='', mistakes={}, since=0, join_at=0, bot=0)
    try:
        stored = json.loads(db.get_setting(state_key(guild)) or '{}')
    except ValueError:
        stored = {}
    if isinstance(stored, dict):
        state.update({key: value for key, value in stored.items() if key in state})
    return state


def save(guild, state):
    db.set_setting(state_key(guild), json.dumps(state))


def number(content):
    """The number a message consists of; None for normal chat."""
    text = (content or '').strip()
    return int(text) if NUMBER.fullmatch(text) else None


def play(state, member_id, value, message_id):
    """Apply one number to ``state`` and say what happened."""
    if value == state['count'] + 1 and member_id != state['member']:
        state.update(count=value, member=member_id, message=message_id, best=max(state['best'], value))
        return COUNTED if value % MILESTONE else MILESTONE_REACHED
    if state['count'] == 0:
        return WAITING
    result = TWICE if value == state['count'] + 1 else WRONG
    state.update(count=0, member=0, message=0)
    return result


# ---------------------------------------------------------------- the bot's own turns

def plan_turns(state, now, rng=random):
    """Three random times per UTC day; times already past on the first plan are dropped."""
    today = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if state['day'] == today.date().isoformat():
        return False
    start = today + timedelta(hours=BOT_HOURS[0])
    part = (BOT_HOURS[1] - BOT_HOURS[0]) * 3600 // BOT_TURNS
    turns = [int(start.timestamp()) + part * index + rng.randrange(part) for index in range(BOT_TURNS)]
    state.update(day=today.date().isoformat(), turns=[turn for turn in turns if turn >= now])
    return True


def bot_turn(state, bot_id, now):
    """The bot's next number when a turn is due or enough members counted, else None.

    It never counts twice in a row and leaves every full thousand to a member. A
    due turn waits until someone else counted; several missed turns become one.
    """
    if not any(turn <= now for turn in state['turns']) and not 0 < state['join_at'] <= state['since']:
        return None
    if state['member'] == bot_id or (state['count'] + 1) % MILESTONE == 0:
        return None
    state['turns'] = [turn for turn in state['turns'] if turn > now]
    return state['count'] + 1


# ---------------------------------------------------------------- texts

def readable(bot):
    """True when Discord delivers message text to this bot."""
    return bool(getattr(getattr(bot, 'intents', None), 'message_content', False))


def intro_text(active):
    if not active:
        return f'{HEADER}\nCount up together with the community.\n\n⏸️ This game is not open yet. It starts soon.'
    return (
        f'{HEADER}\n'
        'Count up together, one number per message.\n\n'
        '**How it works**\n'
        '• Write the next number and nothing else. ✅ means it counted.\n'
        '• Never twice in a row: wait until someone else has counted.\n'
        '• Wrong number or twice in a row? Back to 0, start again with **1**.\n'
        '• Two people send the same number? The second one is wrong, so back to 0.\n'
        '• The bot joins in at random moments. Watch out for its number!\n\n'
        '🚀 Let\'s see how far we can get!\n\n'
        '-# Messages that are not just a number do not count.'
    )


def reset_text(result, mention, value, expected, best):
    if result == TWICE:
        reason = f'{mention} counted twice in a row.'
    else:
        reason = f'{mention} wrote **{value:,}**, but **{expected:,}** was next.'
    return f'💥 {reason} Back to 0, start again with **1**.\n-# Record: {best:,}'


def milestone_text(mention, value):
    return (f'# 🎉 {value:,}!\n'
            f'You did it together, and {mention} wrote the number.\n'
            f'Let\'s see how far we can get: **{value + 1:,}** is next.')


def changed_text(count, edited):
    what = 'edited' if edited else 'deleted'
    return f'👀 The last number was {what}. It was **{count:,}**, so **{count + 1:,}** is next.'


# ---------------------------------------------------------------- Discord

def channel(guild, name=CHANNEL):
    """The channel Apply Template created or linked; never guessed by name."""
    from services.channel_change_service import removed
    if removed(guild, name):
        return None
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}') or ''
    found = guild.get_channel(int(raw)) if raw.isdecimal() else None
    return found if isinstance(found, discord.TextChannel) else None


async def _react(message, emoji):
    try:
        await message.add_reaction(emoji)
    except discord.HTTPException:
        log.debug('Counting reaction not possible message=%s', message.id)


async def _reply(message, text):
    try:
        await message.channel.send(text, allowed_mentions=discord.AllowedMentions.none(),
                                   reference=message.to_reference(fail_if_not_exists=False))
    except discord.HTTPException:
        log.warning('Counting message not sent guild=%s', message.guild.id)


async def handle(message, *, missed=False, signals=None):
    """One new message in #counting. ``missed``: read later, after the bot was offline.

    Achievement signals are added to ``signals``; the caller sends them.
    """
    signals = signals if signals is not None else []
    guild = message.guild
    state = load(guild)
    if message.id <= state['seen']:
        return None
    state['seen'] = message.id
    value = number(message.content)
    if (value is None or message.author.bot or message.webhook_id
            or message.type not in (discord.MessageType.default, discord.MessageType.reply)):
        save(guild, state)
        return None
    if value == state['count'] and message.id < state['message']:
        signals += minigame_achievements.right_number(guild.id, message.author.id, message.content, message.id)
        return await _was_before_the_bot(message, state)
    if value == state['count'] and state['bot'] and 0 < message.id - state['bot'] < CROSSED_IDS \
            and state['message'] == state['bot']:
        save(guild, state)
        await _react(message, '🤖')
        return CROSSED
    expected = state['count'] + 1
    result = play(state, message.author.id, value, message.id)
    if result in (COUNTED, MILESTONE_REACHED):
        state['since'] += 1
        state['join_at'] = state['join_at'] or random.randint(*JOIN_AFTER)
        signals += minigame_achievements.right_number(guild.id, message.author.id, message.content, message.id)
    elif result in (WRONG, TWICE):
        signals += minigame_achievements.wrong_number(guild.id, message.author.id, expected - 1, message.id, state)
    # Saved before any Discord call: a failed reply never changes the count.
    save(guild, state)
    if result == COUNTED:
        if not missed:
            await _react(message, '💯' if value % 100 == 0 else '✅')
    elif result == WAITING:
        if not missed:
            await _react(message, '1️⃣')
    elif result == MILESTONE_REACHED:
        await _reply(message, milestone_text(message.author.mention, value))
        await tell_staff(guild, message, value)
    else:
        await _reply(message, reset_text(result, message.author.mention, value, expected, state['best']))
    return result


async def _was_before_the_bot(message, state):
    """A member's number arrived just before the bot's own: the member was first, so the bot steps back."""
    extra = state['message']
    state.update(member=message.author.id, message=message.id)
    save(message.guild, state)
    await _react(message, '✅')
    await delete_message(message.channel, extra)
    return COUNTED


async def delete_message(target, message_id):
    try:
        await target.get_partial_message(message_id).delete()
    except discord.HTTPException:
        log.debug('Counting message not deleted message=%s', message_id)


async def tell_staff(guild, message, value):
    from services import server_log_service
    await server_log_service.emit(
        guild, f'counting-goal:{message.id}', f'🎉 Counting reached {value:,}',
        f'The community reached **{value:,}** in {message.channel.mention}. The number came from '
        f'{message.author.mention}.\n\nThe channel does not mention a gift. If you want to surprise the '
        'community with one, now is a good moment. The count goes on.', management=False)


async def catch_up(target, *, before=None, signals=None):
    """Count numbers written while the bot was offline, so nobody is blamed for them."""
    state = load(target.guild)
    if not state['seen']:
        # First start: older messages are not part of the game.
        newest = before.id - 1 if before is not None else (target.last_message_id or 0)
        if newest:
            state['seen'] = newest
            save(target.guild, state)
        return
    async for message in target.history(
            limit=None, after=discord.Object(state['seen']), before=before, oldest_first=True):
        await handle(message, missed=True, signals=signals)


async def last_number_changed(target, message_ids, *, content=None, edited=False):
    """Say the real count when the last number is deleted or edited (a common trap)."""
    state = load(target.guild)
    if not state['count'] or state['message'] not in message_ids or state['warned'] == state['message']:
        return False
    if edited and number(content) == state['count']:
        return False
    state['warned'] = state['message']
    save(target.guild, state)
    await target.send(changed_text(state['count'], edited), allowed_mentions=discord.AllowedMentions.none())
    return True


async def take_turn(target, bot_id, now, rng=random):
    """The bot counts along at one of today's random times or after enough numbers from members."""
    guild = target.guild
    state = load(guild)
    planned = plan_turns(state, now, rng)
    before = dict(state)
    value = bot_turn(state, bot_id, now)
    if value is None:
        if planned:
            save(guild, state)
        return None
    # Claimed first, so a crash after sending cannot make the bot count twice.
    play(state, bot_id, value, 0)
    state.update(since=0, join_at=rng.randint(*JOIN_AFTER))
    save(guild, state)
    try:
        sent = await target.send(str(value))
    except discord.HTTPException:
        save(guild, {**before, 'turns': state['turns']})
        log.warning('Counting turn not sent guild=%s', guild.id)
        return None
    state.update(message=sent.id, bot=sent.id)
    save(guild, state)
    return value


async def post_rules_daily(target, now):
    """Post the rules again once a day and remove yesterday's copy; the pinned one stays."""
    guild = target.guild
    state = load(guild)
    moment = datetime.fromtimestamp(now, timezone.utc)
    today = moment.date().isoformat()
    if moment.hour < RULES_HOUR or state['rules_day'] == today:
        return False
    pinned, old = int(db.get_setting(message_key(guild)) or 0), state['rules_message']
    # Saved first: a failed post is skipped until tomorrow instead of repeated every minute.
    state['rules_day'] = today
    save(guild, state)
    if target.last_message_id and target.last_message_id in (pinned, old):
        return False  # Nobody wrote since; the rules are still the newest message.
    try:
        sent = await target.send(intro_text(True), silent=True, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning('Counting rules not posted guild=%s', guild.id)
        return False
    state['rules_message'] = sent.id
    save(guild, state)
    if old and old != pinned:
        await delete_message(target, old)
    return True


async def _remove_daily_copy(target):
    """New rules: the daily copy would count as a second rules message; it is posted again with the new text."""
    state = load(target.guild)
    copy = state['rules_message']
    if not copy or str(copy) == db.get_setting(message_key(target.guild)):
        return
    state.update(rules_message=0, rules_day='')
    save(target.guild, state)
    await delete_message(target, copy)


async def publish(guild, bot):
    """Create or edit the pinned rules; unchanged text costs no call."""
    from services.server_service import upsert_fixed_message
    target = channel(guild)
    if target is None:
        return False
    content = intro_text(readable(bot))
    digest = hashlib.sha256(content.encode()).hexdigest()
    if db.get_setting(hash_key(guild)) == digest and db.get_setting(message_key(guild)):
        return False
    await _remove_daily_copy(target)
    stored = db.get_setting(message_key(guild)) or ''
    await upsert_fixed_message(target, setting_key=message_key(guild), content=content, pin=True,
                               # Only the pin: an older daily copy starts with the same header.
                               recover_match=lambda m: (m.content or '').startswith(HEADER)
                               and (m.pinned or str(m.id) == stored),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(hash_key(guild), digest)
    return True


async def ensure(guild, bot, changed, failed, *, actor_id=None):
    """Apply Template step: put the new category in its place once and post the rules."""
    from services import channel_layout
    from services.server_service import ServerMessageError
    if channel(guild) is None:
        return
    await channel_layout.place_new(guild, CATEGORY, changed, failed, actor_id=actor_id)
    try:
        if await publish(guild, bot):
            changed.append('[MINIGAMES] Updated the rules in #counting')
    except (discord.HTTPException, ServerMessageError):
        failed.append('[MINIGAMES] The rules in #counting could not be posted. Run Apply Template again.')
    if not readable(bot):
        failed.append(PORTAL_HINT)
