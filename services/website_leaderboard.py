"""Leaderboard for the public website: only members who agreed (website_consent)."""
from __future__ import annotations

from services import progression_member_ui, progression_ranks, website_consent

LIMIT = 100


async def read(runtime, guild):
    """Current members who agreed, highest total XP first. No IDs."""
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    ladder = await progression_ranks.load_ladder(runtime, guild.id)
    rows = []
    for member in website_consent.members(website_consent.LEADERBOARD, guild):
        status = await runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.STATUS,
            actor_id=member.id, payload={})
        rank, _ = progression_ranks.rank_for_level(ladder, int(status["level"]))
        rows.append({"name": member.display_name, "level": int(status["level"]),
                     "rank": rank.name if rank else None, "totalXp": int(status["totalXp"])})
    rows.sort(key=lambda row: (-row["totalXp"], row["name"].casefold()))
    return rows[:LIMIT]
