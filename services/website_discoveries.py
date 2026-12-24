"""Hidden achievements for the public website: how many exist, which were found, by whom and when.

Undiscovered ones are only counted. A found one shows its name but not how to get it, so
others can still look for it. Members are anonymous unless they agreed (website_consent);
then dates stand alone, never with an ID. Read-only.
"""
from __future__ import annotations

import json

from database import db, tenants
from services import progression_ranks, website_consent
from services.progression_fun import local

# Hidden achievements list their first finders only; ``members`` counts everyone.
FINDERS = 10
UNLOCKS = "achievement-unlocks.v1:"
LATEST_DATE = 4_102_444_800


def _finders(guild_id):
    """Achievement ID -> [(first unlocked at, member ID)], first finder first."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT storage_key, value_json FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
            "AND storage_key>=? AND storage_key<?", (guild_id, UNLOCKS, UNLOCKS[:-1] + ";")).fetchall()
    found = {}
    for row in rows:
        member_id = int(row["storage_key"].removeprefix(UNLOCKS))
        for ident, at in json.loads(row["value_json"]).items():
            if type(at) is int and 0 < at <= LATEST_DATE:
                found.setdefault(ident, []).append((at, member_id))
    return {ident: sorted(finders) for ident, finders in found.items()}


async def read(runtime, guild):
    tenants.require_guild(guild.id)
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    result = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_ranks.GET_CONFIG_API, payload={})
    catalogue = [item for item in result["config"]["achievements"] if item.get("enabled")]
    hidden = [item for item in catalogue if item.get("collectionKind") == "hidden"]
    names = {member.id: member.display_name
             for member in website_consent.members(website_consent.ACHIEVEMENTS, guild)}
    found = _finders(guild.id)
    discovered = sorted((item for item in hidden if found.get(item["id"])),
                        key=lambda item: found[item["id"]][0], reverse=True)
    return {
        "total": len(catalogue),
        "hidden": len(hidden),
        "discovered": len(discovered),
        "discoveries": [{
            "name": item["name"], "emoji": item.get("emoji", ""), "xp": int(item["xp"]),
            "members": len(found[item["id"]]),
            "finders": [{"name": names.get(member_id), "date": local(at).date().isoformat()}
                        for at, member_id in found[item["id"]][:FINDERS]],
        } for item in discovered],
    }
