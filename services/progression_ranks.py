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
STEP_NAME = re.compile(r"^(.+) (IV|III|II|I)$")
STEP_REWARD = re.compile(r"^rank-[a-z]+-(iv|iii|ii|i)$")


@dataclass(frozen=True)
class Rank:
    level: int
    role_id: int
    name: str
    step: bool = False  # Bronze IV … Diamond I; held next to the rank role itself


def rank_ladder(config) -> tuple[Rank, ...]:
    """Ranks ordered by level. Ambiguous rewards are ignored, never guessed."""
    ranks, seen_roles, seen_levels = [], set(), set()  # a rank and its step IV share a level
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
        step = bool(STEP_REWARD.match(str(reward.get("id") or "")))
        if level < 1 or role_id <= 0 or role_id in seen_roles or (step, level) in seen_levels:
            # Two rewards for one role or one level make the order ambiguous.
            log.warning("Progression rank ladder ignores ambiguous reward id=%s", reward.get("id"))
            continue
        seen_roles.add(role_id)
        seen_levels.add((step, level))
        ranks.append(Rank(level, role_id, str(reward.get("name") or "Rank")[:80], step))
    return tuple(sorted(ranks, key=lambda rank: (rank.level, rank.step)))


def display_ladder(ladder) -> tuple[Rank, ...]:
    """What members read: steps where a rank has them (Gold III), else the rank (Master)."""
    with_steps = {family(rank.name) for rank in ladder if rank.step}
    return tuple(rank for rank in ladder if rank.step or rank.name not in with_steps)


def rank_for_level(ladder, level: int):
    """Return (current, next) displayed rank for a level; either may be None."""
    current = next_rank = None
    for rank in display_ladder(ladder):
        if rank.level <= int(level):
            current = rank
        elif next_rank is None:
            next_rank = rank
    return current, next_rank


# Owner 2026-12-22: Bronze … Diamond climb in steps IV … I like in games. Members
# hold the rank role (member-list group) plus one step role (profile only).


def family(name: str) -> str:
    """"Gold III" belongs to "Gold"; ranks without steps are their own family."""
    match = STEP_NAME.match(name)
    return match.group(1) if match else name


def ladder_rows(ladder) -> tuple[tuple[str, str], ...]:
    """One row per rank: ("Bronze IV–I", "Level 1–4"), ("Legend", "Level 100+")."""
    ladder = display_ladder(ladder)
    groups = []
    for rank in ladder:
        if groups and family(groups[-1][-1].name) == family(rank.name) != rank.name:
            groups[-1].append(rank)
        else:
            groups.append([rank])
    rows = []
    for index, group in enumerate(groups):
        first, last = group[0], group[-1]
        if index + 1 == len(groups):
            span = f"{first.level}+"  # The top rank has no upper end.
        else:
            end = groups[index + 1][0].level - 1
            span = f"{first.level}–{end}" if end > first.level else str(first.level)
        name = first.name if len(group) == 1 else f"{first.name}–{STEP_NAME.match(last.name).group(2)}"
        rows.append((name, f"Level {span}"))
    return tuple(rows)


def superseded_role_ids(ladder, member_role_ids) -> tuple[int, ...]:
    """Lower rank roles held next to the highest held rank role."""
    ids = set(member_role_ids)
    held = [rank for rank in ladder if rank.role_id in ids]
    ranks = [rank for rank in held if not rank.step]
    steps = [rank for rank in held if rank.step]
    highest = max(ranks, key=lambda rank: rank.level, default=None)
    top_step = max(steps, key=lambda rank: rank.level, default=None)
    # A step of a lower rank goes too: Master keeps no Diamond I.
    if top_step is not None and highest is not None and top_step.level < highest.level:
        top_step = None
    return tuple(rank.role_id for rank in held if rank is not highest and rank is not top_step)


def ranks_for_member(ladder, level: int) -> tuple[Rank, ...]:
    """The role(s) a level earns: the rank and, where it has steps, its step."""
    reached = [rank for rank in ladder if rank.level <= int(level)]
    highest = max((rank for rank in reached if not rank.step), key=lambda rank: rank.level, default=None)
    step = max((rank for rank in reached if rank.step), key=lambda rank: rank.level, default=None)
    if step is not None and highest is not None and step.level < highest.level:
        step = None
    return tuple(rank for rank in (highest, step) if rank is not None)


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


async def backfill_member_rank(runtime, guild, member, ladder) -> tuple[int, ...]:
    """Give one human member the rank role (and step) for the level they already have.

    The Skill grants rank roles only when a level is *reached*, so members who
    were already at that level never got one (Staging 2026-12-17). Read-only
    status call; adds at most these two cosmetic roles, never removes or changes XP.
    A member who already holds this or a higher rank is left alone; lower
    rank roles are cleaned up by the existing on_member_update reconcile.
    Returns the added role IDs.
    """
    if runtime is None or not ladder or getattr(member, "bot", False):
        return ()
    status = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                                           contract_id=MEMBER_STATUS_API, actor_id=member.id, payload={})
    held = {role.id for role in getattr(member, "roles", ())}
    top_rank = max((rank.level for rank in ladder if not rank.step and rank.role_id in held), default=0)
    missing = []
    for wanted in ranks_for_member(ladder, int((status or {})["level"])):
        if wanted.step and wanted.level < top_rank:
            continue  # Already holds a higher rank; reconcile would remove this step again.
        if not any(rank.role_id in held and rank.step == wanted.step and rank.level >= wanted.level for rank in ladder):
            missing.append(require_cosmetic_role(guild, wanted.role_id))
    if missing:
        await member.add_roles(*missing, reason=BACKFILL_REASON)
    return tuple(role.id for role in missing)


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
