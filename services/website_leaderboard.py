"""Opt-in leaderboard for the public website.

Consent for the internet is separate from the leaderboard inside Discord. It is
stored with the member's join time, so leaving the server ends it for good.
"""
from __future__ import annotations

import json

import config
from database import db
from services import progression_member_ui, progression_ranks

LIMIT = 100


def offered(guild):
    """Members are asked only where the website can really show them."""
    return config.GAMERHQ_PUBLIC_API_ENABLED and guild.id == config.GUILD_ID


def _key(guild_id):
    return f"website_leaderboard_consent:{guild_id}"


def _load(guild_id):
    return json.loads(db.get_setting(_key(guild_id)) or "{}")


def _joined(member):
    return int(member.joined_at.timestamp()) if member.joined_at else None


def consented(member):
    joined = _joined(member)
    return joined is not None and _load(member.guild.id).get(str(member.id)) == joined


def set_consent(member, visible):
    joined = _joined(member)
    if visible and joined is None:
        raise ValueError("Your membership could not be checked. Try again later.")
    entries = _load(member.guild.id)
    if visible:
        entries[str(member.id)] = joined
    else:
        entries.pop(str(member.id), None)
    db.set_setting(_key(member.guild.id), json.dumps(entries))


def forget(guild_id, member_id):
    """The member left: delete the consent."""
    entries = _load(guild_id)
    if entries.pop(str(member_id), None) is not None:
        db.set_setting(_key(guild_id), json.dumps(entries))


async def read(runtime, guild):
    """Current members who agreed, highest total XP first. No IDs."""
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    ladder = await progression_ranks.load_ladder(runtime, guild.id)
    rows = []
    for member_id, joined in _load(guild.id).items():
        member = guild.get_member(int(member_id))
        if member is None or member.bot or _joined(member) != joined:
            continue
        status = await runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.STATUS,
            actor_id=member.id, payload={})
        rank, _ = progression_ranks.rank_for_level(ladder, int(status["level"]))
        rows.append({"name": member.display_name, "level": int(status["level"]),
                     "rank": rank.name if rank else None, "totalXp": int(status["totalXp"])})
    rows.sort(key=lambda row: (-row["totalXp"], row["name"].casefold()))
    return rows[:LIMIT]
