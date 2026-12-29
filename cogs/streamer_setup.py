"""Buttons of #streamer-setup and the renewal of posted streamer cards (services/streamer_setup.py)."""
import logging

from discord.ext import commands, tasks

from services import streamer_area
from services.streamer_setup import SetupEntry
from services.tenant_routing import add_shared_entry_view, tenant_cycle

log = logging.getLogger(__name__)


class StreamerSetup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        add_shared_entry_view(self.bot, SetupEntry())
        self.renew.start()

    async def cog_unload(self):
        self.renew.cancel()

    @tasks.loop(minutes=10)
    @tenant_cycle
    async def renew(self):
        """Past streams leave the card and the next ones move up. Unchanged cards cost no Discord call."""
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                await streamer_area.refresh_cards(guild)
            except Exception as error:
                log.warning('Streamer cards not renewed guild=%s (%s)', guild.id, type(error).__name__)

    @renew.before_loop
    async def before_renew(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(StreamerSetup(bot))
