"""Community Ranks on top of existing Progression level-role rewards (#511 R1).

Every *enabled* Progression reward with a ``level`` trigger and exactly one
``role`` grant is a rank. The Skill grants these roles additively; this Host
helper keeps only the highest rank role a member holds and removes lower
rank roles. It never touches roles outside the configured ladder, never
changes XP and fails closed when a role is not a verified cosmetic role.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass

from services.progression_role_policy import require_cosmetic_role

log = logging.getLogger(__name__)

GET_CONFIG_API = "progression.get-config.v1"
REASON = "Progression rank replaced by a higher rank"


@dataclass(frozen=True)
class Rank:
    level: int
    role_id: int
    name: str


def rank_ladder(config) -> tuple[Rank, ...]:
    """Ranks ordered by level. Ambiguous rewards are ignored, never guessed."""
    ranks, seen_roles, seen_levels = [], set(), set()
    for reward in (config or {}).get("rewards") or ():
        if not isinstance(reward, Mapping) or reward.get("enabled") is not True:
            continue
        trigger = reward.get("trigger") or {}
        roles = [grant for grant in reward.get("grants") or () if isinstance(grant, Mapping) and grant.get("type") == "role"]
        if trigger.get("type") != "level" or len(roles) != 1:
            continue
        try:
            level, role_id = int(trigger["level"]), int(roles[0]["roleId"])
        except (KeyError, TypeError, ValueError):
            continue
        if level < 1 or role_id <= 0 or role_id in seen_roles or level in seen_levels:
            # Two rewards for one role or one level make the order ambiguous.
            log.warning("Progression rank ladder ignores ambiguous reward id=%s", reward.get("id"))
            continue
        seen_roles.add(role_id)
        seen_levels.add(level)
        ranks.append(Rank(level, role_id, str(reward.get("name") or "Rank")[:80]))
    return tuple(sorted(ranks, key=lambda rank: rank.level))


def rank_for_level(ladder, level: int):
    """Return (current, next) rank for a level; either may be None."""
    current = next_rank = None
    for rank in ladder:
        if rank.level <= int(level):
            current = rank
        elif next_rank is None:
            next_rank = rank
    return current, next_rank


# Owner 2026-12-22: Bronze … Diamond climb in steps IV … I like in games. Every
# step is its own rank (own role); texts group the steps of one rank in one row.
STEP_NAME = re.compile(r"^(.+) (IV|III|II|I)$")


def family(name: str) -> str:
    """"Gold III" belongs to "Gold"; ranks without steps are their own family."""
    match = STEP_NAME.match(name)
    return match.group(1) if match else name


def ladder_rows(ladder) -> tuple[tuple[str, str], ...]:
    """One row per rank: ("Bronze IV–I", "Level 1–4"), ("Legend", "Level 100")."""
    groups = []
    for rank in ladder:
        if groups and family(groups[-1][-1].name) == family(rank.name) != rank.name:
            groups[-1].append(rank)
        else:
            groups.append([rank])
    rows = []
    for index, group in enumerate(groups):
        first, last = group[0], group[-1]
        end = groups[index + 1][0].level - 1 if index + 1 < len(groups) else last.level
        name = first.name if len(group) == 1 else f"{first.name}–{STEP_NAME.match(last.name).group(2)}"
        rows.append((name, f"Level {first.level}" + (f"–{end}" if end > first.level else "")))
    return tuple(rows)


def superseded_role_ids(ladder, member_role_ids) -> tuple[int, ...]:
    """Lower rank roles held next to the highest held rank role."""
    held = [rank for rank in ladder if rank.role_id in set(member_role_ids)]
    if len(held) < 2:
        return ()
    highest = max(held, key=lambda rank: rank.level)
    return tuple(rank.role_id for rank in held if rank is not highest)


async def reconcile_member_rank(guild, member, ladder) -> tuple[int, ...]:
    """Remove lower rank roles from one human member. Idempotent; returns removed IDs."""
    if getattr(member, "bot", False) or getattr(getattr(member, "guild", None), "id", None) != guild.id:
        return ()
    removed = []
    for role_id in superseded_role_ids(ladder, {role.id for role in member.roles}):
        try:
            role = require_cosmetic_role(guild, role_id)
        except (ValueError, TypeError, AttributeError):
            log.warning("Progression rank role is not a verified cosmetic role guild=%s role=%s", guild.id, role_id)
            continue
        try:
            await member.remove_roles(role, reason=REASON)
        except Exception:
            log.warning("Progression rank role removal failed guild=%s role=%s", guild.id, role_id, exc_info=True)
            continue
        removed.append(role_id)
    return tuple(removed)


MEMBER_STATUS_API = "progression.member-status.v1"
BACKFILL_REASON = "Progression rank for the member's current level"


async def backfill_member_rank(runtime, guild, member, ladder) -> int | None:
    """Give one human member the rank role for the level they already have.

    The Skill grants rank roles only when a level is *reached*, so members who
    were already at that level never got one (Staging 2026-12-17). Read-only
    status call; adds at most one cosmetic role, never removes or changes XP.
    A member who already holds this or a higher rank is left alone; lower
    rank roles are cleaned up by the existing on_member_update reconcile.
    Returns the added role ID or None.
    """
    if runtime is None or not ladder or getattr(member, "bot", False):
        return None
    status = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                                           contract_id=MEMBER_STATUS_API, actor_id=member.id, payload={})
    current, _ = rank_for_level(ladder, int((status or {})["level"]))
    if current is None:
        return None
    held = {role.id for role in getattr(member, "roles", ())}
    if any(rank.role_id in held and rank.level >= current.level for rank in ladder):
        return None
    role = require_cosmetic_role(guild, current.role_id)
    await member.add_roles(role, reason=BACKFILL_REASON)
    return current.role_id


def added_role_ids(before, after) -> set[int]:
    return {role.id for role in after.roles} - {role.id for role in before.roles}


async def load_ladder(runtime, guild_id: int) -> tuple[Rank, ...]:
    """Read the ladder through the public config contract; empty when unavailable."""
    if runtime is None:
        return ()
    try:
        status = await runtime.status(guild_id=guild_id, skill_id="progression")
        if not getattr(status, "enabled", False):
            return ()
        response = await runtime.call_management(guild_id=guild_id, skill_id="progression",
            contract_id=GET_CONFIG_API, payload={})
        # The management router returns a read-only MappingProxyType, never a
        # dict (Staging 2026-12-17: the ladder was always empty because of this).
        config = response.get("config") if isinstance(response, Mapping) else None
        return rank_ladder(config if isinstance(config, Mapping) else {})
    except Exception:
        log.debug("Progression rank ladder unavailable guild=%s", guild_id, exc_info=True)
        return ()
