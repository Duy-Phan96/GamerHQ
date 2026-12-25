"""Top 100 members by XP for the website, whatever their rank (owner 2026-12-25).

Who does not show their name is not listed at all: the public page needs the member's consent
(website_consent.LEADERBOARD), the page for signed-in members lists everyone who did not hide
themselves (CARD_HIDDEN). Places count only the listed members. Never member IDs.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from database import tenants
from services import progression_member_ui, progression_ranks, website_achievements, website_consent

CACHE_SECONDS = 30
LIMIT = 100  # Rows shown; a listed member further down still sees their own place.


@dataclass(frozen=True)
class Row:
    member_id: int
    name: str
    rank: str | None
    level: int
    total_xp: int


async def standings(runtime, guild) -> tuple[Row, ...]:
    """Current members with XP, most first, without bots."""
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
    rows = []
    for xp, level, member in found:
        rank, _ = progression_ranks.rank_for_level(ladder, level)
        rows.append(Row(member.id, member.display_name, rank.name if rank else None, level, xp))
    return tuple(rows)


def _placed(rows):
    """[(place, row)]; equal XP shares a place."""
    result, place, previous = [], 0, None
    for position, row in enumerate(rows, start=1):
        if row.total_xp != previous:
            place, previous = position, row.total_xp
        result.append((place, row))
    return result


class Leaderboard:
    """The list is built once for the public page and all signed-in viewers and kept briefly.

    Who is listed is read on every answer, never kept with the list.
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
        """For every visitor of the website: only members who agreed."""
        rows = await self._current(guild)
        agreed = {member.id for member in website_consent.members(website_consent.LEADERBOARD, guild)}
        # The website version before this list shows a row only with its XP.
        return {"entries": [
            {"place": place, "name": row.name, "rank": row.rank, "level": row.level, "totalXp": row.total_xp}
            for place, row in _placed(row for row in rows if row.member_id in agreed)[:LIMIT]]}

    async def read(self, guild, member, _body):
        """For a signed-in member."""
        rows = await self._current(guild)
        hidden = {other.id for other in website_consent.members(website_consent.CARD_HIDDEN, guild)}
        listed = _placed(row for row in rows if row.member_id not in hidden)
        return {
            "visible": member.id not in hidden,
            "place": next((place for place, row in listed if row.member_id == member.id), None),
            "entries": [{"place": place, "name": row.name, "rank": row.rank, "level": row.level,
                         "isMe": row.member_id == member.id} for place, row in listed[:LIMIT]],
        }
