"""🎲 MINIGAMES → #coin-and-dice (owner 2026-12-24): flip a coin, roll one die or two dice by button.

Members cannot write there and only they see their result, so the channel stays tidy.
**Share Result** lets the bot post it for everyone, with the time of the roll. The bot
remembers the roll itself: nobody can change a result, share it twice or share somebody
else's. No XP, nothing to win or lose, and nobody is pinged.
"""
from __future__ import annotations

import hashlib
import logging
import random
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import discord

from database import db
from services import counting

log = logging.getLogger(__name__)

CHANNEL = 'coin-and-dice'
HEADER = '# 🪙 Coin & Dice'
COIN, ONE_DIE, TWO_DICE = 'coin', 'die', 'dice'
BUTTON_ID = 'gamerhq:coin-and-dice:'
SHARE_ID = BUTTON_ID + 'share:'
# Seconds between two shared results of one member, so sharing does not flood the channel either.
SHARE_PAUSE = 30
# Rolls that can still be shared, newest last; a restart of the bot empties the list.
KEPT_ROLLS = 2000
# Our own drawings, made with tools/coin_and_dice_pictures.py.
PICTURES = Path(__file__).resolve().parents[1] / 'data' / 'coin_and_dice'


@dataclass(frozen=True)
class Roll:
    guild_id: int
    member_id: int
    text: str
    picture: str
    at: int  # Discord's time of the button press


_rolls: OrderedDict[str, Roll] = OrderedDict()
_shared: dict[tuple[int, int], int] = {}  # last shared result per member


def message_key(guild):
    return f'coin_and_dice_message:{guild.id}'


def hash_key(guild):
    return f'coin_and_dice_hash:{guild.id}'


def last_key(guild):
    """The newest shared result, the only one that keeps its buttons."""
    return f'coin_and_dice_last:{guild.id}'


def intro_text():
    return (
        f'{HEADER}\n'
        'Can\'t decide? Let the coin or the dice do it!\n\n'
        '• **Flip a Coin**: heads or tails.\n'
        '• **Roll 1 Die**: a number from 1 to 6.\n'
        '• **Roll 2 Dice**: two numbers and their sum.\n\n'
        'Only you see your result. Press **Share Result** to post it here with the date and time of your roll.\n\n'
        '-# Just for fun: no XP, nothing to win or lose.'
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


def _file(picture):
    return discord.File(PICTURES / f'{picture}.webp', filename=f'{picture}.webp', description=picture.replace('-', ' '))


class PlayView(discord.ui.View):
    """Persistent; the same buttons on the rules, private results and the newest shared result."""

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


class ShareButton(discord.ui.DynamicItem[discord.ui.Button], template=SHARE_ID + r'(?P<token>[0-9a-f]{16})'):
    """The custom ID only names the roll; result, member and time stay with the bot."""

    def __init__(self, token):
        super().__init__(discord.ui.Button(label='Share Result', emoji='📣', style=discord.ButtonStyle.success,
                                           custom_id=SHARE_ID + token, row=1))
        self.token = token

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(match['token'])

    async def callback(self, interaction):
        await share(interaction, self.token)


def buttons(token=None):
    """Buttons for one message. Stopped, because the view registered at start answers them all."""
    view = PlayView()
    if token:
        view.add_item(ShareButton(token))
    view.stop()
    return view


async def play(interaction, game):
    """Roll and show the result only to the member; again from there replaces it."""
    guild, member = interaction.guild, interaction.user
    if guild is None:
        return
    text, picture = result(game, member.mention)
    token = secrets.token_hex(8)
    _rolls[token] = Roll(guild.id, member.id, text, picture, int(interaction.created_at.timestamp()))
    while len(_rolls) > KEPT_ROLLS:
        _rolls.popitem(last=False)
    if interaction.message is not None and interaction.message.flags.ephemeral:
        await interaction.response.edit_message(content=text, attachments=[_file(picture)], view=buttons(token))
        return
    await interaction.response.send_message(text, file=_file(picture), view=buttons(token), ephemeral=True)


async def share(interaction, token):
    """Post the remembered roll once, only for the member who rolled it."""
    guild, member, roll = interaction.guild, interaction.user, _rolls.get(token)
    if guild is None:
        return
    if roll is None or (roll.guild_id, roll.member_id) != (guild.id, member.id):
        await interaction.response.send_message('This result can no longer be shared. Play again to get a new one.',
                                                ephemeral=True)
        return
    now, last = int(interaction.created_at.timestamp()), _shared.get((guild.id, member.id))
    if last is not None and now - last < SHARE_PAUSE:
        await interaction.response.send_message(f'⏳ You can share again <t:{last + SHARE_PAUSE}:R>.', ephemeral=True)
        return
    # Taken before the first Discord call, so a double click never shares it twice.
    del _rolls[token]
    _shared[(guild.id, member.id)] = now
    await interaction.response.edit_message(content=f'{roll.text}\n-# 📣 Shared in the channel.', view=buttons())
    try:
        sent = await interaction.channel.send(f'{roll.text}\n-# 🕒 <t:{roll.at}:D>, <t:{roll.at}:T>', file=_file(roll.picture),
                                              view=buttons(), allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning('Coin & Dice result not shared guild=%s', guild.id)
        _rolls[token] = roll
        del _shared[(guild.id, member.id)]
        await interaction.edit_original_response(content=f'{roll.text}\n-# ⚠️ Sharing did not work. Please try again.',
                                                 view=buttons(token))
        return
    await _keep_newest_buttons(interaction.channel, guild, sent.id)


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


def pending(guild):
    """Preview line while members can still write there; without one Apply Template stays grey."""
    target = counting.channel(guild, CHANNEL)
    if target is None or target.overwrites_for(guild.default_role).send_messages is False:
        return []
    return ['Coin & Dice: make #coin-and-dice read-only; members use the buttons']


async def ensure(guild, changed, failed):
    """Apply Template step: make the channel read-only and post the rules with the buttons."""
    from services.onboarding_service import set_read_only
    from services.server_service import ServerMessageError
    target = counting.channel(guild, CHANNEL)
    if target is None:
        return
    try:
        await set_read_only(target)
        if await publish(guild):
            changed.append('[MINIGAMES] Updated the rules in #coin-and-dice')
    except (discord.HTTPException, ServerMessageError):
        failed.append('[MINIGAMES] The rules in #coin-and-dice or permissions could not be updated. Run Apply Template again.')
