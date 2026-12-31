"""What a rank unlocks (owner 2026-12-31). Every rank keeps the perks of the ranks below.

| Rank | Perk |
| --- | --- |
| Silver / Gold / Platinum | host 1 / 2 / 3 events at the same time; the event team confirms each one |
| Gold | 2 monster hits per hour |
| Platinum | call a boss in #monster-hunt once a week |
| Diamond | an own monster in the game, without the member's name |
| Master | an own colour and a title on the member card |

A rank perk is never a role. Read from the stored rank roles (services/progression_structure.py); no role of its own.
"""
from __future__ import annotations

from database import db
from services.progression_structure import BASE_RANKS, role_key

SILVER, GOLD, PLATINUM, DIAMOND, MASTER = 'silver', 'gold', 'platinum', 'diamond', 'master'
EVENTS = {SILVER: 1, GOLD: 2, PLATINUM: 3}
ORDER = [rank.key for rank in BASE_RANKS]
NAMES = {rank.key: rank.name for rank in BASE_RANKS}

# One line per rank for #xp-progression.
LINES = (
    (SILVER, 'host your own event with **Create Event**'),
    (GOLD, 'host 2 events at a time · 2 monster hits per hour'),
    (PLATINUM, 'host 3 events at a time · call a monster boss once a week'),
    (DIAMOND, 'design your own monster for the hunt'),
    (MASTER, 'your own colour and title on your member card'),
)


def rank_of(member):
    """Key of the highest rank role the member holds, or None."""
    guild, held = member.guild, {str(role.id) for role in getattr(member, 'roles', ())}
    return next((rank.key for rank in reversed(BASE_RANKS) if db.get_setting(role_key(guild, rank)) in held), None)


def has(member, rank):
    own = rank_of(member)
    return own is not None and ORDER.index(own) >= ORDER.index(rank)


def hits_per_hour(member):
    return 2 if has(member, GOLD) else 1


def event_limit(member):
    """How many events this member may host at the same time; 0 below Silver."""
    return max((count for rank, count in EVENTS.items() if has(member, rank)), default=0)


async def hosted_events(bot, member):
    """How many events the member hosts now. Finished one-time events no longer count."""
    runtime = getattr(bot, 'skill_runtime', None)
    if runtime is None:
        raise ValueError('Your events could not be checked. Please try again in a few minutes.')
    try:
        # Without an actor this is the Host's own read, as for the event calendar.
        found = await runtime.call_management(guild_id=member.guild.id, skill_id='event-manager',
                                              contract_id='event-manager.list.v1', payload={})
    except Exception as error:
        raise ValueError('Your events could not be checked. Please try again in a few minutes.') from error
    return sum(event.get('ownerId') == str(member.id) and event.get('status') in ('active', 'paused')
               and bool(event.get('nextSession') or event['config'].get('kind') != 'once')
               for event in found['events'])
