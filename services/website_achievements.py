"""Achievements for the website: how many percent of the members have each one (owner 2026-12-24).

Percentages only, never who has one or when. A hidden achievement appears once a current member
has it, without how to get it; the others are only counted. Read-only.
"""
from __future__ import annotations

import json

from database import db, tenants
from services import progression_ranks
from services.progression_achievements_ui import CATEGORIES

STATE = "member.v1:"


def member_states(guild_id):
    """[(member ID, stored progress)] of everyone who ever earned something, also after they left."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT storage_key, value_json FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
            "AND storage_key>=? AND storage_key<?", (guild_id, STATE, STATE[:-1] + ";")).fetchall()
    return [(int(row["storage_key"].removeprefix(STATE)), json.loads(row["value_json"])) for row in rows]


def _owners(guild_id, members):
    """Achievement ID -> how many of these members have it."""
    counts = {}
    for member_id, state in member_states(guild_id):
        if member_id in members:
            for ident in set(state.get("achievements") or ()):
                counts[ident] = counts.get(ident, 0) + 1
    return counts


async def shares(runtime, guild):
    """[(enabled achievement, percent of the current members without bots who have it, anyone has it)]."""
    tenants.require_guild(guild.id)
    result = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_ranks.GET_CONFIG_API, payload={})
    members = {member.id for member in guild.members if not member.bot}
    if not members:
        raise LookupError("The member list is not loaded yet.")
    owners = _owners(guild.id, members)
    return [(item, round(100 * owners.get(item["id"], 0) / len(members), 1), item["id"] in owners)
            for item in result["config"]["achievements"] if item.get("enabled")]


async def read(runtime, guild):
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    rows = await shares(runtime, guild)
    hidden = [row for row in rows if row[0].get("collectionKind") == "hidden"]
    found = sorted((row for row in hidden if row[2]), key=lambda row: (-row[1], row[0]["name"]))
    return {"total": len(rows), "hidden": len(hidden), "discovered": len(found),
            "discoveries": [{"name": item["name"], "xp": int(item["xp"]), "percent": percent}
                            for item, percent, _ in found],
            # Name, description and category read the same as in the member's own collection.
            "achievements": [{"name": item["name"], "description": item.get("description") or "",
                              "category": CATEGORIES.get(item.get("collectionCategory"), CATEGORIES["general"]),
                              "xp": int(item["xp"]), "percent": percent}
                             for item, percent, _ in rows if item.get("collectionKind") != "hidden"]}
