"""Hit button, /hit and minute loop of #monster-hunt. The game lives in services/monster_hunt.py."""
import asyncio
import logging
import time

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
    """Persistent; the button always hits the monster that is there now."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Hit', emoji='🗡️', style=discord.ButtonStyle.danger, custom_id=monster_hunt.HIT_ID)
    async def press(self, interaction, _button):
        await hit(interaction)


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
    ladder = await progression_ranks.load_ladder(getattr(interaction.client, 'skill_runtime', None), guild.id)
    step = monster_hunt.rank_step(ladder, {role.id for role in member.roles})
    async with _lock(guild.id):
        now = time.time()
        state = monster_hunt.load(guild)
        result, value = monster_hunt.strike(state, member.id, step, now)
        if result in (monster_hunt.HIT, monster_hunt.DEFEATED):
            # Saved before any Discord call: a failed edit never repeats or loses a hit.
            monster_hunt.save(guild, state)
        await interaction.followup.send(monster_hunt.result_text(state, result, value), ephemeral=True)
        if result not in (monster_hunt.HIT, monster_hunt.DEFEATED):
            return
        try:
            await monster_hunt.refresh_card(target, state, now, HitView())
        except discord.HTTPException:
            log.warning('Monster card not updated guild=%s; the minute loop repeats it', guild.id)
        if result == monster_hunt.DEFEATED:
            await monster_hunt.deliver_rewards(interaction.client, guild, now)


class MonsterHunt(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(HitView())
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @app_commands.command(name='hit', description='Hit the monster in #monster-hunt (once every 2 hours)')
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
                    await monster_hunt.deliver_rewards(self.bot, guild, now)
                    if target is not None:
                        await monster_hunt.tick(target, now, HitView())
            except Exception as error:
                log.warning('Monster Hunt pass skipped guild=%s error=%s', guild.id, type(error).__name__)

    @cycle.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(MonsterHunt(bot))
