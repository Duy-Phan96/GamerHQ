"""Join listener for the welcome post (owner 2026-12-23)."""
import logging

import discord
from discord.ext import commands

from services import welcome_post

log = logging.getLogger(__name__)


class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member):
        try:
            await welcome_post.on_join(member)
        except discord.HTTPException as error:
            log.warning('Welcome post failed guild=%s (%s)', member.guild.id, type(error).__name__)


async def setup(bot):
    await bot.add_cog(Welcome(bot))
