"""Join listener and hourly check of all own invite links, staff overview of the streamer links.

See services/streamer_invites.py and services/friend_invites.py.
"""
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services import friend_invites, streamer_area, streamer_invites as invites
from services.server_service import ServerMessageError
from services.streamer_collab import is_staff
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


class OverviewView(discord.ui.View):
    """Administrators switch the feature; other staff only read the numbers."""

    def __init__(self, guild, actor_id):
        super().__init__(timeout=300)
        self.actor_id = actor_id
        self.remove_item(self.turn_on if invites.is_enabled(guild) else self.turn_off)

    async def _switch(self, interaction, value):
        if interaction.user.id != self.actor_id or not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message('Only administrators can change this.', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        guild, note = interaction.guild, ''
        try:
            await invites.set_enabled(guild, value, time.time())
            if await streamer_area.publish_guide(guild) is None:
                note = '\n\nThe streamer guide was not updated. Run **Apply Template**.'
        except (discord.HTTPException, ServerMessageError, ValueError) as error:
            log.warning('Streamer invites switch failed guild=%s (%s)', guild.id, type(error).__name__)
            note = '\n\nThis did not finish completely. Check that GamerHQ has **Manage Server**, then try again.'
        self.stop()
        await interaction.edit_original_response(content=invites.overview(guild) + note,
                                                 view=OverviewView(guild, self.actor_id),
                                                 allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Turn On', style=discord.ButtonStyle.success)
    async def turn_on(self, interaction, button):
        await self._switch(interaction, True)

    @discord.ui.button(label='Turn Off', style=discord.ButtonStyle.secondary)
    async def turn_off(self, interaction, button):
        await self._switch(interaction, False)


class StreamerInvites(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @app_commands.command(name='streamer-invites', description='Staff: how many members each streamer link brought')
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def overview_command(self, interaction: discord.Interaction):
        guild, member = interaction.guild, interaction.user
        if guild is None or not is_staff(member):
            return await interaction.response.send_message('This overview is for the team.', ephemeral=True)
        extra = {'view': OverviewView(guild, member.id)} if member.guild_permissions.administrator else {}
        await interaction.response.send_message(invites.overview(guild), ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none(), **extra)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        try:
            await invites.on_join(member, time.time())
        except discord.HTTPException as error:
            log.warning('Streamer invite not matched guild=%s (%s)', member.guild.id, type(error).__name__)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        await invites.on_leave(member.guild, member.id)
        try:
            await friend_invites.forget(member.guild, member.id)
        except discord.HTTPException as error:  # The hourly check repeats it.
            log.warning('Friend link not removed guild=%s (%s)', member.guild.id, type(error).__name__)

    @tasks.loop(hours=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                await invites.settle(guild, time.time())
                await friend_invites.forget_departed(guild)
                await friend_invites.reward(self.bot, guild, time.time())
            except Exception as error:
                log.warning('Streamer invite check skipped guild=%s (%s)', guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(StreamerInvites(bot))
