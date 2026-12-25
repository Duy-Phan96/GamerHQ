"""Top 100 members by XP for the website, whatever their rank (owner 2026-12-25).

Everyone in it has a place with rank and level. Names are separate: on the public page only with the
member's consent (website_consent.LEADERBOARD), for signed-in members unless that member hid
themselves (CARD_HIDDEN). Never member IDs.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from database import tenants
from services import progression_member_ui, progression_ranks, website_achievements, website_consent

CACHE_SECONDS = 30
LIMIT = 100  # Rows shown; a member further down still sees their own place.


@dataclass(frozen=True)
class Row:
    place: int
    member_id: int
    name: str
    rank: str | None
    level: int
    total_xp: int


async def standings(runtime, guild) -> tuple[Row, ...]:
    """Current members with XP, most first, without bots; equal XP shares a place."""
    tenants.require_guild(guild.id)
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    ladder = await progression_ranks.load_ladder(runtime, guild.id)
    found = []
    # The stored progress only says whom to ask; the Skill answers with XP and level.
    for member_id, _ in website_achievements.member_states(guild.id):
        member = guild.get_member(member_id)
        if member is None or member.bot:
            continue
        status = await runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.STATUS,
            actor_id=member.id, payload={})
        if int(status["totalXp"]) > 0:
            found.append((int(status["totalXp"]), int(status["level"]), member))
    found.sort(key=lambda item: (-item[0], item[2].id))
    rows, place, previous = [], 0, None
    for position, (xp, level, member) in enumerate(found, start=1):
        if xp != previous:
            place, previous = position, xp
        rank, _ = progression_ranks.rank_for_level(ladder, level)
        rows.append(Row(place, member.id, member.display_name, rank.name if rank else None, level, xp))
    return tuple(rows)


class Leaderboard:
    """The list is built once for the public page and all signed-in viewers and kept briefly.

    Who shows their name is read on every answer, never kept with the list.
    """

    def __init__(self, runtime):
        self.runtime, self.lock, self.expires, self.rows = runtime, asyncio.Lock(), 0.0, ()

    async def _current(self, guild):
        async with self.lock:
            if time.monotonic() >= self.expires:
                self.rows = await standings(self.runtime, guild)
                self.expires = time.monotonic() + CACHE_SECONDS
            return self.rows

    async def public(self, _runtime, guild):
        """For every visitor of the website."""
        rows = (await self._current(guild))[:LIMIT]
        named = {member.id for member in website_consent.members(website_consent.LEADERBOARD, guild)}
        entries = []
        for row in rows:
            entry = {"place": row.place, "name": None, "rank": row.rank, "level": row.level}
            if row.member_id in named:
                # The website version before this list shows a named row only with its XP.
                entry.update(name=row.name, totalXp=row.total_xp)
            entries.append(entry)
        return {"entries": entries}

    async def read(self, guild, member, _body):
        """For a signed-in member."""
        rows = await self._current(guild)
        hidden = {other.id for other in website_consent.members(website_consent.CARD_HIDDEN, guild)}
        return {
            "visible": member.id not in hidden,
            "place": next((row.place for row in rows if row.member_id == member.id), None),
            "entries": [{
                "place": row.place,
                "name": None if row.member_id in hidden and row.member_id != member.id else row.name,
                "rank": row.rank,
                "level": row.level,
                "isMe": row.member_id == member.id,
            } for row in rows[:LIMIT]],
        }
