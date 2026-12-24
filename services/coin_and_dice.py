"""🎲 MINIGAMES → #coin-and-dice (owner 2026-12-24): flip a coin, roll one die or two dice by button.

Every result is posted for all to see, so members can let the coin or the dice decide
something together. No XP, nothing to win or lose, and nobody is pinged. The buttons sit
on the pinned rules and on the newest result, so they are always at the bottom.
"""
from __future__ import annotations

import hashlib
import logging
import random
import time
from pathlib import Path

import discord

from database import db
from services import counting

log = logging.getLogger(__name__)

CHANNEL = 'coin-and-dice'
HEADER = '# 🪙 Coin & Dice'
COIN, ONE_DIE, TWO_DICE = 'coin', 'die', 'dice'
BUTTON_ID = 'gamerhq:coin-and-dice:'
# Seconds between two presses of one member; stops a held-down button from flooding the channel.
PAUSE = 3
# Our own drawings, made with tools/coin_and_dice_pictures.py.
PICTURES = Path(__file__).resolve().parents[1] / 'data' / 'coin_and_dice'
_pressed: dict[tuple[int, int], float] = {}


def message_key(guild):
    return f'coin_and_dice_message:{guild.id}'


def hash_key(guild):
    return f'coin_and_dice_hash:{guild.id}'


def last_key(guild):
    """The newest result, the only one that keeps its buttons."""
    return f'coin_and_dice_last:{guild.id}'


def intro_text():
    return (
        f'{HEADER}\n'
        'Can\'t decide? Let the coin or the dice do it!\n\n'
        '• **Flip a Coin**: heads or tails.\n'
        '• **Roll 1 Die**: a number from 1 to 6.\n'
        '• **Roll 2 Dice**: two numbers and their sum.\n\n'
        '-# Everyone sees the result. Just for fun: no XP, nothing to win or lose.'
    )


def result(game, mention, rng=random):
    """Play one round; every side has the same chance. Returns the text and its picture."""
    if game == COIN:
        side = rng.choice(('Heads', 'Tails'))
        return f'🪙 {mention} flipped a coin: **{side}**', side.lower()
    if game == ONE_DIE:
        value = rng.randint(1, 6)
        return f'🎲 {mention} rolled a **{value}**', f'die-{value}'
    first, second = rng.randint(1, 6), rng.randint(1, 6)
    doubles = ' · Doubles!' if first == second else ''
    text = f'🎲🎲 {mention} rolled **{first}** + **{second}** = **{first + second}**{doubles}'
    return text, f'dice-{first}-{second}'


def may_press(guild_id, member_id, now):
    """False while the member's short pause lasts."""
    key = (guild_id, member_id)
    if now - _pressed.get(key, now - PAUSE) < PAUSE:
        return False
    _pressed[key] = now
    return True


class PlayView(discord.ui.View):
    """Persistent; the same buttons on the rules and on the newest result."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Flip a Coin', emoji='🪙', style=discord.ButtonStyle.primary, custom_id=BUTTON_ID + COIN)
    async def coin(self, interaction, _button):
        await play(interaction, COIN)

    @discord.ui.button(label='Roll 1 Die', emoji='🎲', style=discord.ButtonStyle.primary, custom_id=BUTTON_ID + ONE_DIE)
    async def one_die(self, interaction, _button):
        await play(interaction, ONE_DIE)

    @discord.ui.button(label='Roll 2 Dice', emoji='🎲', style=discord.ButtonStyle.primary, custom_id=BUTTON_ID + TWO_DICE)
    async def two_dice(self, interaction, _button):
        await play(interaction, TWO_DICE)


async def play(interaction, game):
    guild, member = interaction.guild, interaction.user
    if guild is None:
        return
    if not may_press(guild.id, member.id, time.monotonic()):
        await interaction.response.send_message('⏳ One moment, then you can go again.', ephemeral=True)
        return
    text, picture = result(game, member.mention)
    file = discord.File(PICTURES / f'{picture}.webp', filename=f'{picture}.webp', description=picture.replace('-', ' '))
    sent = await interaction.response.send_message(text, file=file, view=PlayView(),
                                                   allowed_mentions=discord.AllowedMentions.none())
    await _keep_newest_buttons(interaction.channel, guild, sent.message_id)


async def _keep_newest_buttons(target, guild, message_id):
    """Take the buttons off the older result, also when two members press at the same time."""
    last = int(db.get_setting(last_key(guild)) or 0)
    newest, older = max(last, message_id), min(last, message_id)
    db.set_setting(last_key(guild), str(newest))
    if not older:
        return
    try:
        await target.get_partial_message(older).edit(view=None)
    except discord.HTTPException:
        log.debug('Old result keeps its buttons message=%s', older)


async def publish(guild):
    """Create or edit the pinned rules; unchanged text costs no call."""
    from services.server_service import upsert_fixed_message
    target = counting.channel(guild, CHANNEL)
    if target is None:
        return False
    content = intro_text()
    digest = hashlib.sha256(content.encode()).hexdigest()
    if db.get_setting(hash_key(guild)) == digest and db.get_setting(message_key(guild)):
        return False
    await upsert_fixed_message(target, setting_key=message_key(guild), content=content, pin=True, view=PlayView(),
                               recover_match=lambda m: (m.content or '').startswith(HEADER),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(hash_key(guild), digest)
    return True


async def ensure(guild, changed, failed):
    """Apply Template step: post the rules with the buttons."""
    from services.server_service import ServerMessageError
    try:
        if await publish(guild):
            changed.append('[MINIGAMES] Updated the rules in #coin-and-dice')
    except (discord.HTTPException, ServerMessageError):
        failed.append('[MINIGAMES] The rules in #coin-and-dice could not be posted. Run Apply Template again.')
