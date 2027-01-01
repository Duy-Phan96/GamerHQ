"""The signed-in member's Dailies, XP history and month for the website."""
from __future__ import annotations

from hosts.gamerhq.public_api import Refused, _iso, require_progression
from services import progression_dailies, progression_member_ui, progression_ranks, website_month, website_pulse

MAX_PAGE_DIGITS = 5


async def dailies(bot, guild, member):
    runtime = bot.skill_runtime
    await require_progression(bot, runtime, guild)
    config = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_ranks.GET_CONFIG_API, payload={})
    if not progression_dailies.enabled_in((config or {}).get("config")):
        return {"tasks": []}
    state = progression_dailies.member_view(guild.id, member.id)
    return {
        "resetAt": _iso(state["resetAt"]),
        "tasks": state["tasks"],
        "bonus": state["bonus"],
    }


def _entries(result):
    """The same rows as Recent XP: damaged or empty awards are left out."""
    labels = progression_member_ui.SOURCE_LABELS
    entries = []
    for row in result.get("entries") or ():
        try:
            xp, at = int(row["xp"]), int(row["awardedAt"])
        except (KeyError, TypeError, ValueError):
            continue
        if xp > 0 and at > 0:
            entries.append({"at": _iso(at), "source": labels.get(row.get("source"), labels["other"]), "xp": xp})
    return entries


async def history(bot, guild, member, page):
    page = "0" if page is None else page
    if not (page.isascii() and page.isdigit()) or len(page) > MAX_PAGE_DIGITS:
        raise Refused(400, "invalid", "This page does not exist.")
    runtime = bot.skill_runtime
    await require_progression(bot, runtime, guild)
    if not progression_member_ui.supports_full_history(bot):
        raise LookupError("The XP history is unavailable.")
    result = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.HISTORY,
        actor_id=member.id, payload={"page": int(page)})
    return {"page": int(page), "more": result.get("hasMore") is True, "entries": _entries(result)}


async def month(bot, guild, member, month):
    """Time in voice, events and XP of one calendar month."""
    if not website_month.valid(month):
        raise Refused(400, "invalid", "This month does not exist or has not begun.")
    window = await website_pulse.voice_window(bot.skill_runtime, guild)
    return website_month.read(guild.id, member.id, month, window=window)
