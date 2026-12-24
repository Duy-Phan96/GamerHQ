"""Role listener for the streamer welcome (owner 2026-12-24)."""
import logging

import discord
from discord.ext import commands

from services import streamer_welcome

log = logging.getLogger(__name__)


class StreamerWelcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        try:
            await streamer_welcome.on_role(before, after)
        except (discord.HTTPException, ValueError) as error:
            log.warning('Streamer welcome failed guild=%s member=%s (%s)', after.guild.id, after.id,
                        type(error).__name__)


async def setup(bot):
    await bot.add_cog(StreamerWelcome(bot))
