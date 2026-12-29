"""Hit and Adventure buttons, /hit and minute loop of #monster-hunt. The game lives in services/monster_hunt.py."""
import asyncio
import logging
import time
from dataclasses import dataclass
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services import monster_hunt, progression_ranks
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)
LOCKS: dict[int, asyncio.Lock] = {}


def _lock(guild_id):
    return LOCKS.setdefault(guild_id, asyncio.Lock())


class HitView(discord.ui.View):
    """Persistent; the button always hits the monster that is there now. A beaten one has no Hit button."""

    def __init__(self, alive=True):
        super().__init__(timeout=None)
        if not alive:
            self.remove_item(self.press)

    @discord.ui.button(label='Hit', emoji='🗡️', style=discord.ButtonStyle.danger, custom_id=monster_hunt.HIT_ID)
    async def press(self, interaction, _button):
        await hit(interaction)

    @discord.ui.button(label='Adventure & Bag', emoji='🎒', style=discord.ButtonStyle.secondary,
                       custom_id=monster_hunt.BAG_ID)
    async def bag(self, interaction, _button):
        await open_bag(interaction)


class BagView(discord.ui.View):
    """Buttons of the private Adventure & Bag screen; persistent, so an old screen survives a restart."""

    def __init__(self, state=None, member_id=0):
        super().__init__(timeout=None)
        state = state or {}
        away, bag = str(member_id) in state.get('away', {}), state.get('bag', {}).get(str(member_id), {})
        for hours in monster_hunt.ADVENTURES:
            self._add(f'{hours} hours', '🧭', f'go:{hours}', away, 0, partial(_depart, hours=hours))
        for item, label, emoji in ((monster_hunt.POTION, 'Drink Potion', '🧪'), (monster_hunt.NET, 'Throw Net', '🕸️')):
            self._add(label, emoji, f'use:{item}', bool(state) and (away or not bag.get(item)), 1,
                      partial(_use, item=item))

        trip = state.get('away', {}).get(str(member_id), ())
        self._add('Call Back', '↩️', 'back', bool(state) and len(trip) != 2, 1, _call_back)

    def _add(self, label, emoji, key, disabled, row, action):
        button = discord.ui.Button(label=label, emoji=emoji, custom_id=f'gamerhq:monster-hunt:{key}', row=row,
                                   disabled=disabled, style=discord.ButtonStyle.secondary)
        button.callback = partial(bag_action, action=action)
        self.add_item(button)


def _depart(state, member_id, now, *, hours):
    if monster_hunt.depart(state, member_id, hours, now):
        return '👋 Off it goes!'
    return ''  # The screen already says when it is back.


def _call_back(state, member_id, now):
    if monster_hunt.call_back(state, member_id, now):
        return '↩️ Your hunter turns around.'
    return 'Your hunter is almost home or already here.'


def _use(state, member_id, now, *, item):
    return monster_hunt.use(state, member_id, item, now)[1]


async def open_bag(interaction):
    if interaction.guild is None or interaction.user.bot:
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    await _show_bag(interaction)


async def bag_action(interaction, *, action):
    await interaction.response.defer()
    await _show_bag(interaction, action)


async def _show_bag(interaction, action=None):
    """Do what the button says and show the screen again; only the member sees it."""
    guild, member = interaction.guild, interaction.user
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        monster_hunt.settle(state, now)
        note = action(state, member.id, now) if action else ''
        text = monster_hunt.bag_text(state, member.id, note)
        monster_hunt.save(guild, state)
        await interaction.edit_original_response(content=text, view=BagView(state, member.id))
        target = monster_hunt.channel(guild)
        if target is not None and state['monster'] and state['monster']['stale']:
            await _refresh(target, state, now)


async def _refresh(target, state, now):
    try:
        await monster_hunt.refresh_card(target, state, now, HitView)
    except discord.HTTPException:
        log.warning('Monster card not updated guild=%s; the minute loop repeats it', target.guild.id)


async def hit(interaction):
    """One hit from the button or /hit; the answer is private, the card shows it to everyone."""
    guild, member = interaction.guild, interaction.user
    if guild is None or not isinstance(member, discord.Member) or member.bot:
        await interaction.response.send_message('Use this on the server.', ephemeral=True)
        return
    target = monster_hunt.channel(guild)
    if target is None:
        await interaction.response.send_message('Monster Hunt is not open on this server yet.', ephemeral=True)
        return
    if interaction.channel_id != target.id:
        await interaction.response.send_message(f'The monsters are in {target.mention}. Use `/hit` there.', ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    outcome = await strike(interaction.client, guild, member, tell_adventure=True)
    text = monster_hunt.result_text(outcome.state, outcome.result, outcome.value)
    await interaction.followup.send('\n'.join(filter(None, (outcome.adventure, text))), ephemeral=True)
    if outcome.landed:
        await after_hit(interaction.client, guild, member.id)


@dataclass(frozen=True)
class Outcome:
    state: dict
    result: str
    value: int  # damage, or the time of the next hit
    adventure: str = ''

    @property
    def landed(self):
        return self.result in (monster_hunt.HIT, monster_hunt.DEFEATED)


async def strike(bot, guild, member, *, tell_adventure):
    """One hit by the rules of the game, saved; the same for the button, /hit and the app.

    ``tell_adventure`` takes the report of a finished adventure, which is told only once.
    Who cannot show it leaves it for Discord. Call ``after_hit`` when the hit landed.
    """
    ladder = await progression_ranks.load_ladder(getattr(bot, 'skill_runtime', None), guild.id)
    step = monster_hunt.rank_step(ladder, {role.id for role in member.roles})
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        monster_hunt.settle(state, now)
        result, value = monster_hunt.strike(state, member.id, step, now)
        adventure = monster_hunt.returned_text(state, member.id) if tell_adventure else ''
        # Saved before any Discord call: a failed edit never repeats or loses a hit.
        monster_hunt.save(guild, state)
    return Outcome(state, result, value, adventure)


async def after_hit(bot, guild, member_id):
    """Update the card, pay the XP and count the Daily."""
    target = monster_hunt.channel(guild)
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        if target is not None and state['monster'] and state['monster']['stale']:
            await _refresh(target, state, now)
        await monster_hunt.deliver_rewards(bot, guild, now)
    activity = bot.get_cog('ProgressionActivity')
    if activity is not None:
        await activity.count_daily(guild, member_id, 'hunt')


class MonsterHunt(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(HitView())
        self.bot.add_view(BagView())
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @app_commands.command(name='hit', description='Hit the monster in #monster-hunt (once every hour)')
    @app_commands.guild_only()
    async def hit_command(self, interaction: discord.Interaction):
        await hit(interaction)

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                target = monster_hunt.channel(guild)
                async with _lock(guild.id):
                    now = time.time()
                    state = monster_hunt.load(guild)
                    if monster_hunt.settle(state, now):
                        monster_hunt.save(guild, state)
                    await monster_hunt.deliver_rewards(self.bot, guild, now)
                    if target is not None:
                        await monster_hunt.tick(target, now, HitView)
            except Exception as error:
                log.warning('Monster Hunt pass skipped guild=%s error=%s', guild.id, type(error).__name__)

    @cycle.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(MonsterHunt(bot))
