"""Top 100 Legends (owner 2026-12-24): the members with the most XP among those
who reached the top rank.

Calculated from the stored XP whenever someone opens it; nothing is saved and
there is no extra Discord role. Members of the top rank carry its role already
(the Skill grants it, the backfill repairs it), so only they are looked up. The
list shows names and levels; exact XP stays private.

Owner 2026-12-30: all member leaderboards are frozen until more members are here.
One setting per server turns them on again; the website interface is not affected.
"""
from __future__ import annotations

from dataclasses import dataclass

import discord

from database import db

LIMIT = 100
PAGE_SIZE = 25
STATUS_API = "progression.member-status.v1"
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}

PAUSED = "The leaderboards are paused until more members are here. Your XP and rank keep counting."


def _open_key(guild_id):
    return f"progression_leaderboards_open:{guild_id}"


def is_open(guild_id):
    """Whether members see leaderboards; frozen unless an admin turned them on."""
    return db.get_setting(_open_key(guild_id)) == "1"


def set_open(guild_id, value):
    db.set_setting(_open_key(guild_id), "1" if value else "0")


@dataclass(frozen=True)
class Legend:
    place: int
    member_id: int
    name: str
    level: int


def top_rank(ladder):
    """The highest rank, or None while no ranks are set up."""
    return max((rank for rank in ladder if not rank.step), key=lambda rank: rank.level, default=None)


async def standings(runtime, guild, ladder) -> tuple[Legend, ...]:
    """Current members of the top rank, most XP first; equal XP shares a place."""
    rank = top_rank(ladder)
    role = guild.get_role(rank.role_id) if rank else None
    if role is None:
        return ()
    rows = []
    for member in role.members:
        if member.bot:
            continue
        status = await runtime.call_management(guild_id=guild.id, skill_id="progression",
            contract_id=STATUS_API, actor_id=member.id, payload={})
        # The role alone is no proof: staff could have added it by hand.
        if int(status["level"]) >= rank.level:
            rows.append((int(status["totalXp"]), int(status["level"]), member))
    rows.sort(key=lambda row: (-row[0], row[2].id))
    result, place, previous = [], 0, None
    for position, (xp, level, member) in enumerate(rows[:LIMIT], start=1):
        if xp != previous:
            place, previous = position, xp
        result.append(Legend(place, member.id, member.display_name, level))
    return tuple(result)


def place_of(legends, member_id):
    return next((row.place for row in legends if row.member_id == member_id), None)


def page_count(legends):
    return max(1, -(-len(legends) // PAGE_SIZE))


def _name(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:80]


def embed(legends, ladder, member_id, level, page=0):
    """One private page of the list plus the viewer's own place."""
    result = discord.Embed(title="👑 Top 100 Legends")
    rank = top_rank(ladder)
    if rank is None:
        result.description = "Ranks are not set up on this server yet."
        return result
    goal = f"**{_name(rank.name)}** (Level {rank.level})"
    lines = []
    for row in legends[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        line = f"{MEDALS.get(row.place, '')} **#{row.place}** {_name(row.name)} · Level {row.level}".strip()
        lines.append(f"{line} ← you" if row.member_id == member_id else line)
    result.description = "\n".join(
        [f"The members with the most XP among everyone who reached {goal}.", ""]
        + (lines or ["Nobody is here yet. Be the first!"]))
    place = place_of(legends, member_id)
    if place:
        own = f"#{place}"
    elif level >= rank.level:
        own = f"Not in the top {LIMIT} yet. Keep earning XP to climb in."
    else:
        own = f"You are Level {level}. Reach {goal} to compete for a place."
    result.add_field(name="Your place", value=own, inline=False)
    if page_count(legends) > 1:
        result.set_footer(text=f"Page {page + 1} of {page_count(legends)}")
    return result
