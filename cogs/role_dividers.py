"""Keep profile divider roles in step with each member's grouped roles."""
import logging

import discord
from discord.ext import commands

from services import role_dividers

log = logging.getLogger(__name__)


class RoleDividers(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.bot or {r.id for r in before.roles} == {r.id for r in after.roles}:
            return
        try:
            await role_dividers.sync_member(after)
        except (discord.HTTPException, ValueError):
            log.warning('Profile divider update failed guild=%s member=%s', after.guild.id, after.id)


async def setup(bot):
    await bot.add_cog(RoleDividers(bot))
