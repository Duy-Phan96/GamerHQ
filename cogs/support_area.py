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
            from cogs.progression_activity import boost_messages_enabled
            started = getattr(after, 'premium_since', None)
            # Without Discord boost messages, the boost start is the only signal.
            if getattr(before, 'premium_since', None) is None and started and not boost_messages_enabled(after.guild):
                await support_area.thank_booster(after, f'start:{after.id}:{int(started.timestamp())}')
        except (discord.HTTPException, ValueError):
            log.warning('VIP/boost update failed guild=%s member=%s', after.guild.id, after.id)

    @commands.Cog.listener()
    async def on_message(self, message):
        """Discord posts one system message per boost, repeated boosts included."""
        from cogs.progression_activity import BOOST_TYPES
        if message.guild is None or message.type not in BOOST_TYPES:
            return
        member = message.author if isinstance(message.author, discord.Member) else message.guild.get_member(message.author.id)
        if member is None:
            return
        try:
            await support_area.thank_booster(member, f'message:{message.id}')
        except (discord.HTTPException, ValueError):
            log.warning('Boost thank-you failed guild=%s member=%s', message.guild.id, member.id)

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
