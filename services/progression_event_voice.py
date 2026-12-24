"""XP for time in the event voice (owner wish 2026-12-24).

On top of normal Voice XP and the fixed XP per completed event: one unit of the
``eventVoice`` source for every 10 minutes, plus a one-time bonus after about an
hour in the same session. The Say Thanks minute cycle already proves who was in
the event voice (or the event's fixed meeting place) during the session; this
module only counts those confirmed segments, so it runs while Say Thanks is on.

Minutes towards the next 10 are kept in memory and are lost on a restart. The
hour uses Event Manager's stored presence and survives one. Dedupe keys make
every award count once.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

SOURCE = "eventVoice"
WINDOW_SECONDS = 600
XP = 5
# Members are sampled once a minute, so a one-hour session never proves 60 full
# minutes; "about an hour" is 55.
HOUR_SECONDS = 55 * 60
HOUR_UNITS = 4  # 20 XP at 5 XP per unit; follows the configured XP.
RETRY_SECONDS = 3600


def policy(config) -> dict | None:
    source = ((config or {}).get("xpSources") or {}).get(SOURCE) or {}
    return dict(source) if source.get("enabled") is True else None


def active(config) -> bool:
    """Members are only promised this XP while Say Thanks supplies the presence."""
    return policy(config) is not None and ((config or {}).get("appreciationXp") or {}).get("enabled") is True


def planned_source(config):
    """Add the source once; an owner's later change is kept."""
    if SOURCE in ((config or {}).get("xpSources") or {}):
        return None
    from services.progression_board import NO_DAILY_LIMIT
    return {"enabled": True, "xp": XP, "dailyCap": NO_DAILY_LIMIT}


def in_company(guild, authority, *, exclude_deafened) -> frozenset:
    """Participants who count now: same rule as Voice XP, among event members only."""
    from cogs.progression_activity import eligible_voice_members
    channel = guild.get_channel(authority.channel_id)
    if channel is None:
        return frozenset()
    people = {member.id for member in eligible_voice_members(guild, channel, exclude_deafened=exclude_deafened)}
    people &= authority.members
    return frozenset(people) if len(people) >= 2 else frozenset()


class EventVoiceTracker:
    """Per guild, session and member: seconds towards the next unit, and unsent awards."""

    def __init__(self):
        self._rows = {}

    def clear(self, guild_id):
        for key in [key for key in self._rows if key[0] == guild_id]:
            del self._rows[key]

    def add(self, guild_id, authority, member_id, start, end, *, total):
        """Count one confirmed segment. ``total`` is the stored presence of the session."""
        key = (guild_id, authority.event_id, authority.start_at, member_id)
        row = self._rows.setdefault(key, {"seconds": 0, "hour": False, "pending": [], "endAt": authority.end_at})
        row["endAt"] = authority.end_at
        row["seconds"] += end - start
        base = f"event-voice:{authority.event_id}:{authority.start_at}:{member_id}"
        if row["seconds"] >= WINDOW_SECONDS:
            row["seconds"] -= WINDOW_SECONDS
            row["pending"].append(self._payload(member_id, 1, end, f"{base}:{end}"))
        if not row["hour"] and total >= HOUR_SECONDS:
            row["hour"] = True
            row["pending"].append(self._payload(member_id, HOUR_UNITS, end, f"{base}:hour"))

    @staticmethod
    def _payload(member_id, units, at, dedupe):
        return {"memberId": member_id, "source": SOURCE, "units": units, "occurredAt": at, "dedupeKey": dedupe}

    def pending(self, guild_id, *, now):
        for key, row in tuple(self._rows.items()):
            if key[0] == guild_id and now > row["endAt"] + (RETRY_SECONDS if row["pending"] else 0):
                del self._rows[key]
        return [(key, payload) for key, row in self._rows.items() if key[0] == guild_id for payload in row["pending"]]

    def ack(self, key, payload):
        row = self._rows.get(key)
        if row and payload in row["pending"]:
            row["pending"].remove(payload)


async def cycle(bot, guild, tracker, segments, *, now):
    """``segments``: (authority, member id, start, end, stored seconds) accepted this minute."""
    from cogs.progression_activity import GET_CONFIG_API, RECORD_ACTIVITY_API, emit_progression_award_notice
    if not segments and not tracker.pending(guild.id, now=now):
        return
    runtime = bot.skill_runtime
    response = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                                             contract_id=GET_CONFIG_API, payload={})
    config = dict((response or {}).get("config") or {})
    if policy(config) is None:
        tracker.clear(guild.id)
        return
    exclude_deafened = ((config["xpSources"].get("voice") or {}).get("excludeDeafened")) is True
    company = {}
    for authority, member_id, start, end, total in segments:
        if authority not in company:
            company[authority] = in_company(guild, authority, exclude_deafened=exclude_deafened)
        if member_id in company[authority]:
            tracker.add(guild.id, authority, member_id, start, end, total=total)
    for key, payload in tracker.pending(guild.id, now=now):
        try:
            result = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                                                   contract_id=RECORD_ACTIVITY_API, payload=payload)
        except Exception as exc:
            # The same payload is sent again next minute; the Skill counts it once.
            log.warning("Event voice XP pending guild=%s error=%s", guild.id, type(exc).__name__)
            continue
        tracker.ack(key, payload)
        try:
            await emit_progression_award_notice(guild, payload, dict(result or {}))
        except Exception:
            log.warning("Progression award notice unavailable guild=%s", guild.id)
