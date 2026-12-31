"""Hit, Adventure, Bag and History buttons, /hit and minute loop of #monster-hunt. The game lives in services/monster_hunt.py."""
import asyncio
import logging
import time
from dataclasses import dataclass
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services import monster_hunt, progression_ranks, rank_perks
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

    @discord.ui.button(label='Adventure', emoji='🧭', style=discord.ButtonStyle.secondary,
                       custom_id=monster_hunt.ADVENTURE_ID)
    async def adventure(self, interaction, _button):
        await open_screen(interaction, AdventureView)

    @discord.ui.button(label='Bag', emoji='🎒', style=discord.ButtonStyle.secondary, custom_id=monster_hunt.BAG_ID)
    async def bag(self, interaction, _button):
        await open_screen(interaction, BagView)

    @discord.ui.button(label='History', emoji='📜', style=discord.ButtonStyle.secondary,
                       custom_id=monster_hunt.HISTORY_ID)
    async def history(self, interaction, _button):
        await open_screen(interaction, HistoryView)

    @discord.ui.button(label='Call Boss', emoji='📯', style=discord.ButtonStyle.secondary,
                       custom_id=monster_hunt.BOSS_ID)
    async def boss(self, interaction, _button):
        await call_boss(interaction)


class Screen(discord.ui.View):
    """Buttons of a private screen; persistent, so an old screen survives a restart."""
    text = None  # The function in services/monster_hunt.py that writes the screen.

    def __init__(self):
        super().__init__(timeout=None)

    def _add(self, label, emoji, key, disabled, action, row=0):
        button = discord.ui.Button(label=label, emoji=emoji, custom_id=f'gamerhq:monster-hunt:{key}', row=row,
                                   disabled=disabled, style=discord.ButtonStyle.secondary)
        button.callback = partial(screen_action, view=type(self), action=action)
        self.add_item(button)


class AdventureView(Screen):
    text = staticmethod(monster_hunt.adventure_text)

    def __init__(self, state=None, member_id=0):
        super().__init__()
        trip = (state or {}).get('away', {}).get(str(member_id), ())
        for hours in monster_hunt.ADVENTURES:
            self._add(monster_hunt.hours_text(hours), '🧭', f'go:{hours}', bool(trip), partial(_depart, hours=hours))
        self._add('Call Back', '↩️', 'back', state is not None and len(trip) != 2, _call_back, row=1)


class BagView(Screen):
    text = staticmethod(monster_hunt.bag_text)

    def __init__(self, state=None, member_id=0):
        super().__init__()
        member = str(member_id)
        bag = (state or {}).get('bag', {}).get(member, {})
        for item, label, emoji, action in ((monster_hunt.KNIFE, 'Throw Knife', '🔪', _throw_knife),
                                           (monster_hunt.NET, 'Throw Net', '🕸️', _throw_net)):
            empty = state is not None and (member in state['away'] or not bag.get(item))
            self._add(label, emoji, f'use:{item}', empty, action)


class HistoryView(Screen):
    """Only text, no buttons."""
    text = staticmethod(monster_hunt.history_text)

    def __init__(self, _state=None, _member_id=0):
        super().__init__()


# What a button does: (state, member, rank step, now) → (a hit landed, note for the screen)

def _depart(state, member, _step, now, *, hours):
    # When it is already away, the screen says when it is back.
    return False, '👋 Off it goes!' if monster_hunt.depart(state, member.id, hours, now) else ''


def _call_back(state, member, _step, now):
    return False, ('↩️ Your hunter turns around.' if monster_hunt.call_back(state, member.id, now)
                   else 'Your hunter is almost home or already here.')


def _throw_knife(state, member, step, now):
    return monster_hunt.throw_knife(state, member.id, step, now)


def _throw_net(state, member, _step, now):
    return False, monster_hunt.throw_net(state, member.id, now)[1]


async def open_screen(interaction, view):
    if interaction.guild is None or interaction.user.bot:
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    await _show(interaction, view)


async def call_boss(interaction):
    """Platinum and higher: the next monster is a boss. Everyone else learns how to get there."""
    guild, member = interaction.guild, interaction.user
    if guild is None or member.bot:
        return
    if not rank_perks.has(member, rank_perks.PLATINUM):
        await interaction.response.send_message(
            '📯 From **Platinum** you can call a boss once a week: a monster of rank C or B for everyone.', ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with _lock(guild.id):
        state = monster_hunt.load(guild)
        called, text = monster_hunt.call_boss(state, member.id, time.time())
        if called:
            monster_hunt.save(guild, state)
    await interaction.followup.send(text, ephemeral=True)


async def screen_action(interaction, *, view, action):
    await interaction.response.defer()
    await _show(interaction, view, action)


async def _rank_step(bot, guild, member):
    ladder = await progression_ranks.load_ladder(getattr(bot, 'skill_runtime', None), guild.id)
    return monster_hunt.rank_step(ladder, {role.id for role in member.roles})


async def _show(interaction, view, action=None):
    """Do what the button says and show the screen again; only the member sees it."""
    guild, member = interaction.guild, interaction.user
    step = await _rank_step(interaction.client, guild, member) if action is _throw_knife else 0
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        monster_hunt.settle(state, now)
        landed, note = action(state, member, step, now) if action else (False, '')
        text = view.text(state, member.id, note)
        # Saved before any Discord call: a failed edit never repeats or loses a throw.
        monster_hunt.save(guild, state)
        await interaction.edit_original_response(content=text, view=view(state, member.id))
        target = monster_hunt.channel(guild)
        if not landed and target is not None and state['monster'] and state['monster']['stale']:
            await _refresh(target, state, now)
    if landed:
        await after_hit(interaction.client, guild, member.id)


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
    ready = monster_hunt.ready_at(outcome.state, member.id, time.time(), rank_perks.hits_per_hour(member))
    text = monster_hunt.result_text(outcome.state, outcome.result, outcome.value, ready if ready > time.time() else 0)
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
    step = await _rank_step(bot, guild, member)
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        monster_hunt.settle(state, now)
        result, value = monster_hunt.strike(state, member.id, step, now,
                                            per_hour=rank_perks.hits_per_hour(member))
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
        self.bot.add_view(AdventureView())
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
