"""Achievements for games a member already has in the profile.

The member-update observer only sees the moment a game is added. Members who
picked their games before Progression was enabled, or while the bot was
offline, never got that signal (owner's own profile, 2026-12-29). This module
compares the profile as it is now with the achievements a member has and
delivers what is missing through the same public signal contract.
"""
from __future__ import annotations

from collections.abc import Mapping

from services.progression_fun import GAMES_FOR_COLLECTOR

PROVIDER = "profile"
# signal: number of games in the profile that earns it
GAMES_NEEDED = {"first_game_added": 1, "games_collected_10": GAMES_FOR_COLLECTOR}


def achievements_by_signal(config) -> dict[str, frozenset[str]]:
    """Enabled achievements that listen to one of the game signals."""
    found: dict[str, set[str]] = {}
    for item in (config or {}).get("achievements") or ():
        condition = item.get("condition") if isinstance(item, Mapping) else None
        if (not item.get("enabled") or not isinstance(condition, Mapping)
                or condition.get("type") != "external_signal" or condition.get("provider") != PROVIDER
                or condition.get("signal") not in GAMES_NEEDED):
            continue
        found.setdefault(condition["signal"], set()).add(str(item["id"]))
    return {signal: frozenset(ids) for signal, ids in found.items()}


def missing_signals(guild_id, member_id, games: int, wanted, owned, now: int) -> tuple[dict, ...]:
    """Signals the profile has earned but whose achievement the member lacks.

    The key differs from the live one: the Skill remembers a live signal even if
    its achievement was disabled then, and would refuse the same key for good.
    A member who has the achievement is never sent again.
    """
    owned = {str(ident) for ident in owned}
    return tuple({
        "memberId": int(member_id), "provider": PROVIDER, "signal": signal,
        "dedupeKey": f"{PROVIDER}:{signal}:{guild_id}:{member_id}:held", "occurredAt": int(now),
    } for signal, needed in GAMES_NEEDED.items() if games >= needed and wanted.get(signal, frozenset()) - owned)
