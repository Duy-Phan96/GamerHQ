"""Welcome post for new members, and buttons and listeners for the rules gate."""
import logging

import discord
from discord.ext import commands

from services import newcomer_gate as gate, welcome_post
from services.response_service import SafeView

log = logging.getLogger(__name__)


class NewcomerPanel(SafeView):
    """Persistent panel in #tutorial; every button acts only on the clicking member."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Accept Rules', emoji='📜', style=discord.ButtonStyle.success,
                       custom_id=gate.ACCEPT_ID)
    async def accept(self, interaction, button):
        if not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message('Use this button inside the server.', ephemeral=True)
        try:
            changed = await gate.accept(interaction.user)
        except discord.HTTPException:
            return await interaction.response.send_message(
                '❌ Could not open the server for you right now. Please ask the team in support.', ephemeral=True)
        text = gate.steps_after_accept(interaction.guild) if changed else (
            '✅ You already accepted the rules. The server is open for you.')
        await interaction.response.send_message(text, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Take the Tour', emoji='🧭', custom_id=gate.TOUR_ID)
    async def tour(self, interaction, button):
        from cogs.server_tour import open_tour
        await open_tour(interaction)

    @discord.ui.button(label='Finish Tutorial', emoji='✅', custom_id=gate.FINISH_ID)
    async def finish(self, interaction, button):
        if not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message('Use this button inside the server.', ephemeral=True)
        try:
            changed = await gate.finish(interaction.user)
        except discord.HTTPException:
            return await interaction.response.send_message(
                '❌ Could not finish the tutorial right now. Please try again later.', ephemeral=True)
        text = ('🎉 Tutorial finished. Have fun on the server! You can always read the guide again in #guide.'
                if changed else 'You have no open tutorial. Everything is unlocked for you.')
        await interaction.response.send_message(text, ephemeral=True)


class Newcomer(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member):
        try:
            await gate.on_join(member)
        except discord.HTTPException:
            log.exception('Rules gate could not assign roles guild=%s member=%s', member.guild.id, member.id)
        try:
            await welcome_post.on_join(member)
        except discord.HTTPException as error:
            log.warning('Welcome post failed guild=%s (%s)', member.guild.id, type(error).__name__)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        try:
            await gate.on_channel_create(channel)
        except discord.HTTPException:
            log.exception('Rules gate could not hide new channel guild=%s channel=%s', channel.guild.id, channel.id)


async def setup(bot):
    await bot.add_cog(Newcomer(bot))
    bot.add_view(NewcomerPanel())
