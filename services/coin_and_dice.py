"""🎲 MINIGAMES → #coin-and-dice (owner 2026-12-24): flip a coin, roll one die or two dice.

By button in the channel or with ``/roll`` anywhere. Members cannot write in the channel and
only they see their result. **Get Link** (owner 2026-12-25) gives them a link to send to
somebody: the bot posts the result with the time of the roll in the thread *Shared Results*
under the rules, so the channel itself stays empty. The bot remembers the roll itself: nobody
can change a result, share it twice or share somebody else's. No XP, nothing to win or lose,
and nobody is pinged.
"""
from __future__ import annotations

import asyncio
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
# Seconds between two links of one member.
SHARE_PAUSE = 30
THREAD_NAME = 'Shared Results'
THREAD_ARCHIVE = 10080  # Minutes (a week); links keep working and the next post opens it again.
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
_thread_lock = asyncio.Lock()  # Two first links at once must not create two threads.


def message_key(guild):
    return f'coin_and_dice_message:{guild.id}'


def hash_key(guild):
    return f'coin_and_dice_hash:{guild.id}'


def thread_key(guild):
    return f'coin_and_dice_thread:{guild.id}'


def intro_text():
    return (
        f'{HEADER}\n'
        'Can\'t decide? Let the coin or the dice do it!\n\n'
        '• **Flip a Coin**: heads or tails.\n'
        '• **Roll 1 Die**: a number from 1 to 6.\n'
        '• **Roll 2 Dice**: two numbers and their sum.\n\n'
        'Or use a command in any channel: `/roll coin`, `/roll dice1` (one die) or `/roll dice2` (two dice).\n\n'
        'Only you see your result. Press **Get Link** to get a link you can send to others on this server. '
        'It shows your result with the date and time of your roll, so nobody can fake it.\n\n'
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
    """Persistent; the same buttons on the rules and on private results."""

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
        super().__init__(discord.ui.Button(label='Get Link', emoji='🔗', style=discord.ButtonStyle.success,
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
    """Post the remembered roll once, only for the member who rolled it, and give them its link."""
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
    await interaction.response.edit_message(content=f'{roll.text}\n-# 🔗 Creating your link…', view=buttons())
    try:
        thread = await shared_results(guild)
        sent = await thread.send(f'{roll.text}\n-# 🕒 <t:{roll.at}:D>, <t:{roll.at}:T>', file=_file(roll.picture),
                                 allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, LookupError):
        log.warning('Coin & Dice result not shared guild=%s', guild.id, exc_info=True)
        _rolls[token] = roll
        del _shared[(guild.id, member.id)]
        await interaction.edit_original_response(content=f'{roll.text}\n-# ⚠️ That did not work. Please try again.',
                                                 view=buttons(token))
        return
    # In a code block the address stays visible and Discord offers to copy it.
    await interaction.edit_original_response(
        content=f'{roll.text}\n🔗 Copy this link and send it to anyone on this server:\n```\n{sent.jump_url}\n```')


async def shared_results(guild):
    """The thread under the pinned rules that holds the results behind the links."""
    target = counting.channel(guild, CHANNEL)
    if target is None:
        raise LookupError('#coin-and-dice is missing')
    async with _thread_lock:
        saved = int(db.get_setting(thread_key(guild)) or 0)
        if saved:
            try:
                thread = guild.get_thread(saved) or await guild.fetch_channel(saved)
                if thread.parent_id == target.id:
                    await _allow_threads(guild, target)
                    return thread
            except discord.NotFound:
                pass  # Deleted by staff: start a new one.
        await _allow_threads(guild, target)
        thread = await _create_thread(guild, target)
        db.set_setting(thread_key(guild), str(thread.id))
        return thread


async def _allow_threads(guild, target):
    """Read-only boards deny threads for everyone; the bot needs its own exception in this channel."""
    from services.channel_change_service import edit
    rights = target.permissions_for(guild.me)
    if rights.create_public_threads and rights.send_messages_in_threads:
        return
    own = target.overwrites_for(guild.me)
    own.update(create_public_threads=True, send_messages_in_threads=True)
    await edit(target, overwrites={**target.overwrites, guild.me: own}, reason='GamerHQ Coin & Dice links')


async def _create_thread(guild, target):
    options = {'name': THREAD_NAME, 'auto_archive_duration': THREAD_ARCHIVE, 'reason': 'GamerHQ Coin & Dice links'}
    rules = int(db.get_setting(message_key(guild)) or 0)
    if rules:
        try:
            return await target.get_partial_message(rules).create_thread(**options)
        except discord.HTTPException:
            log.info('Coin & Dice thread not possible on the rules guild=%s; using the channel', guild.id)
    return await target.create_thread(type=discord.ChannelType.public_thread, **options)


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
