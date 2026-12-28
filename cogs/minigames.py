"""Listeners for 🎲 MINIGAMES. Rules, texts and state live in services/counting.py."""
import asyncio
import logging
import time

import discord
from discord.ext import commands, tasks

from services import counting, minigame_achievements
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


class Minigames(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        # Guilds whose missed messages were read since the last (re)connect.
        self._current: set[int] = set()

    async def cog_load(self):
        self.count_along.start()

    async def cog_unload(self):
        self.count_along.cancel()

    def _lock(self, guild_id):
        return self._locks.setdefault(guild_id, asyncio.Lock())

    def _channel(self, guild_id, channel_id):
        """#counting when this event belongs to it and the bot can read numbers."""
        guild = self.bot.get_guild(guild_id) if guild_id else None
        if guild is None or not counting.readable(self.bot):
            return None
        channel = counting.channel(guild)
        return channel if channel is not None and channel.id == channel_id else None

    async def _read_missed(self, channel, signals, *, before=None):
        if channel.guild.id not in self._current:
            await counting.catch_up(channel, before=before, signals=signals)
            self._current.add(channel.guild.id)

    @commands.Cog.listener()
    async def on_ready(self):
        self._current.clear()

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None:
            return
        channel = self._channel(message.guild.id, message.channel.id)
        if channel is None:
            return
        signals = []
        # One message after the other, in the order Discord delivered them.
        async with self._lock(message.guild.id):
            try:
                await self._read_missed(channel, signals, before=message)
                if await counting.handle(message, signals=signals) == counting.COUNTED:
                    await counting.take_turn(channel, self.bot.user.id, time.time())
            except discord.HTTPException:
                log.warning('Counting message skipped guild=%s', message.guild.id)
        await minigame_achievements.send(self.bot, message.guild.id, signals)

    async def _changed(self, payload, message_ids, **details):
        channel = self._channel(payload.guild_id, payload.channel_id)
        if channel is None:
            return
        async with self._lock(payload.guild_id):
            try:
                await counting.last_number_changed(channel, message_ids, **details)
            except discord.HTTPException:
                log.warning('Counting notice not sent guild=%s', payload.guild_id)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        await self._changed(payload, {payload.message_id})

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload):
        await self._changed(payload, set(payload.message_ids))

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        if 'content' in payload.data:
            await self._changed(payload, {payload.message_id}, content=payload.data['content'], edited=True)

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def count_along(self):
        from database import tenants
        if not counting.readable(self.bot):
            return
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                channel = counting.channel(guild)
                if channel is None:
                    continue
                signals = []
                async with self._lock(guild.id):
                    await self._read_missed(channel, signals)
                    await counting.take_turn(channel, self.bot.user.id, time.time())
                    await counting.post_rules_daily(channel, time.time())
                await minigame_achievements.send(self.bot, guild.id, signals)
            except Exception as error:
                log.warning('Counting turn skipped guild=%s error=%s', guild.id, type(error).__name__)

    @count_along.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Minigames(bot))
