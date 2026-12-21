"""Listeners for 💜 SUPPORT GAMERHQ: VIP while boosting and the live boost counter."""
import logging

import discord
from discord.ext import commands

from services import support_area

log = logging.getLogger(__name__)


class SupportArea(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if getattr(before, 'premium_since', None) == getattr(after, 'premium_since', None):
            return
        try:
            await support_area.on_boost_change(after)
        except (discord.HTTPException, ValueError):
            log.warning('VIP/boost update failed guild=%s member=%s', after.guild.id, after.id)

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        if getattr(before, 'premium_subscription_count', None) == getattr(after, 'premium_subscription_count', None):
            return
        try:
            await support_area.publish(after, 'server-boosters')
        except (discord.HTTPException, ValueError):
            log.warning('Boost counter update failed guild=%s', after.id)


async def setup(bot):
    await bot.add_cog(SupportArea(bot))
