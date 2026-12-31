"""Keeps the posts of members who look for players current (services/looking_posts.py)."""
import logging

from discord.ext import commands, tasks

from services import looking_posts
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


class LookingPosts(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                await looking_posts.sync(guild)
            except Exception as error:
                log.warning("Search posts skipped guild=%s error=%s", guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(LookingPosts(bot))
