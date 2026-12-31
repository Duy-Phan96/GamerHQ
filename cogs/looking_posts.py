"""Keeps search posts (services/looking_posts.py) and registered phones (services/looking_alerts.py) current."""
import logging

from discord.ext import commands, tasks

from services import looking_alerts, looking_posts
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


class LookingPosts(commands.Cog):
    def __init__(self, bot):
        self.bot, self._checked = bot, set()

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
            except Exception as error:
                log.warning("Search posts skipped guild=%s error=%s", guild.id, type(error).__name__)
                continue
            for step in (looking_posts.sync, self._phones):
                try:
                    await step(guild)
                except Exception as error:
                    log.warning("Search posts or phones skipped guild=%s error=%s", guild.id, type(error).__name__)

    async def _phones(self, guild):
        if guild.id not in self._checked and not guild.unavailable:
            await looking_alerts.forget_departed(guild)
            self._checked.add(guild.id)
        await looking_alerts.sync(guild)

    @commands.Cog.listener()
    async def on_ready(self):
        self._checked.clear()  # a new Discord session may have missed departures

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(LookingPosts(bot))
