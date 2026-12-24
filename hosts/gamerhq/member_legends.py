"""Top 100 Legends for signed-in members: the same list as the button in Discord.

Places, names and levels, never XP or member IDs. Members who hid their card on the
website keep their place here without their name.
"""
from __future__ import annotations

import asyncio
import time

from services import progression_legends, progression_member_ui, progression_ranks, website_consent

CACHE_SECONDS = 30


class Legends:
    """The list is built once for all viewers and kept briefly."""

    def __init__(self, bot):
        self.bot, self.lock, self.expires = bot, asyncio.Lock(), 0.0
        self.rank, self.rows = None, ()

    async def _refresh(self, guild):
        async with self.lock:
            if time.monotonic() < self.expires:
                return
            runtime = self.bot.skill_runtime
            ladder = await progression_ranks.load_ladder(runtime, guild.id)
            rows = await progression_legends.standings(runtime, guild, ladder)
            self.rank, self.rows = progression_legends.top_rank(ladder), rows
            self.expires = time.monotonic() + CACHE_SECONDS

    async def read(self, guild, member, _body):
        runtime = self.bot.skill_runtime
        if not progression_member_ui.supports_member_progression(self.bot):
            raise LookupError("Progression is unavailable.")
        state = await runtime.status(guild_id=guild.id, skill_id="progression")
        if not (state.installed and state.enabled and state.running):
            raise LookupError("Progression is not enabled.")
        await self._refresh(guild)
        status = await runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.STATUS,
            actor_id=member.id, payload={})
        # Not cached: hiding takes effect at once.
        hidden = {other.id for other in website_consent.members(website_consent.CARD_HIDDEN, guild)}
        return {
            "rank": None if self.rank is None else {"name": self.rank.name, "level": self.rank.level},
            "level": int(status["level"]),
            "place": progression_legends.place_of(self.rows, member.id),
            "entries": [{
                "place": row.place,
                "name": None if row.member_id in hidden and row.member_id != member.id else row.name,
                "level": row.level,
                "isMe": row.member_id == member.id,
            } for row in self.rows],
        }
