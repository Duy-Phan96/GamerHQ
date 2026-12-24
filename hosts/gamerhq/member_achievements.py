"""The signed-in member's achievement collection for the website: the same list as My Achievements in Discord.

Progression decides what a member may see. Locked hidden achievements are only counted.
"""
from __future__ import annotations

from services.progression_achievements_ui import CATEGORIES, COLLECTION, PER_PAGE, supports_collection
from services import website_achievements
from hosts.gamerhq.public_api import _iso

MAX_PAGES = 50
KINDS = ("standard", "hidden", "special")


def _entry(item, shares):
    unlocked = item.get("unlocked") is True
    if item.get("kind") not in KINDS or (item["kind"] == "hidden" and not unlocked):
        return None
    progress, date = item.get("progress"), item.get("firstUnlockedAt")
    return {
        "name": str(item["name"]), "description": str(item.get("description") or ""), "kind": item["kind"],
        "category": CATEGORIES.get(item.get("category"), CATEGORIES["general"]),
        "unlocked": unlocked, "times": int(item.get("occurrences") or 0),
        "percent": shares.get((item["name"], item.get("description") or "")),
        "progress": {"current": int(progress["current"]), "target": int(progress["target"])}
                    if isinstance(progress, dict) and not unlocked else None,
        "unlockedAt": _iso(date) if unlocked and type(date) is int and 0 < date <= 4_102_444_800 else None,
    }


async def collection(bot, guild, member):
    if not supports_collection(bot):
        raise LookupError("The achievement collection is unavailable.")
    runtime = bot.skill_runtime
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")
    # The collection has no IDs, so its rows are matched by their text.
    shares = {(item["name"], item.get("description") or ""): percent
              for item, percent, _ in await website_achievements.shares(runtime, guild)}
    entries, page = [], 0
    while True:
        result = await runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id=COLLECTION, actor_id=member.id,
            payload={"page": page, "pageSize": PER_PAGE, "filter": "all", "category": "all"})
        entries += [entry for item in result["entries"] if (entry := _entry(item, shares))]
        page += 1
        if page >= min(int(result["pageCount"]), MAX_PAGES):
            break
    return {"total": int(result["catalogCount"]), "earned": int(result["earnedCount"]),
            "hidden": int(result.get("hiddenLockedCount", 0)), "achievements": entries}
