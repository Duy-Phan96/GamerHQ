"""Prepared native Event Manager completion consumer; not registered to a producer yet.

Only a reviewed, trusted in-process Event Manager completion adapter may build
this evidence. Never construct from a user request, registration roster,
application, schedule expiry, or current event owner. Phase 4 owns the
authoritative completion, historical host and official classification contract.
"""
from dataclasses import dataclass
import logging
import re
import time

import discord

from cogs.progression_activity import RECORD_ACTIVITY_API, emit_progression_award_notice

log = logging.getLogger(__name__)


def identity(value):
    return type(value) is int and 0 < value < 2**64


@dataclass(frozen=True)
class CompletedOccurrenceEvidence:
    guild_id: int
    event_id: str
    start_at: int
    completed_at: int
    status: str
    attendance: tuple[int, ...]
    confirmed_host_id: int | None
    official: bool

    def validate(self, guild_id, *, not_before, now):
        if not identity(self.guild_id) or self.guild_id != guild_id:
            raise PermissionError("Completion evidence belongs to another guild.")
        if (not isinstance(self.event_id, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", self.event_id)
                or self.status != "completed" or type(self.official) is not bool
                or type(self.start_at) is not int or type(self.completed_at) is not int
                or not 0 < self.start_at < self.completed_at <= now
                or type(not_before) is not int or not 0 < not_before <= now
                or self.completed_at < not_before):
            raise ValueError("Verified post-cutover completion evidence is required.")
        if (not isinstance(self.attendance, tuple) or len(self.attendance) > 500
                or any(not identity(member_id) for member_id in self.attendance)):
            raise ValueError("Invalid confirmed attendance.")
        if self.confirmed_host_id is not None and (not identity(self.confirmed_host_id)
                or self.confirmed_host_id not in self.attendance):
            raise ValueError("Successful hosting requires confirmed host attendance.")


async def _private_signals(bot, guild, evidence, member_id):
    """Hidden achievements that ask for an event; best effort, deduplicated."""
    from services import private_achievements
    from cogs.progression_activity import emit_progression_signal
    try:
        for payload in private_achievements.at_moment(guild.id, member_id, "event", evidence.start_at,
                                                      event=evidence.event_id, start=evidence.start_at):
            await emit_progression_signal(bot, guild.id, payload)
    except Exception:
        log.warning("Hidden achievement signal unavailable guild=%s", guild.id)


async def award_confirmed_occurrence(bot, guild, evidence, *, not_before, now=None):
    """Retry-safe consumption only. No polling, event mutation or automatic backfill."""
    if not isinstance(evidence, CompletedOccurrenceEvidence):
        raise ValueError("Use trusted completion evidence.")
    evidence.validate(guild.id, not_before=not_before, now=int(time.time()) if now is None else now)
    runtime = getattr(bot, "skill_runtime", None)
    if runtime is None:
        return {"state": "unavailable", "pending": (), "skipped": ()}
    registry = getattr(runtime, "registry", None)
    if registry is None or not registry.contains("progression"):
        return {"state": "unavailable", "pending": (), "skipped": ()}
    manifest = registry.get("progression").manifest
    if ("storage.atomic" not in manifest.permissions or
            "progression.validate-config.v1" not in {api.id for api in manifest.management_apis.exposes}):
        return {"state": "unavailable", "pending": (), "skipped": ()}
    status = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (status.installed and status.enabled and status.running):
        return {"state": "disabled", "pending": (), "skipped": ()}

    if len(set(evidence.attendance)) < 2:
        # Anti-spam 2026-12-22: an event alone is no event. Final, so the receipt
        # is acknowledged and never retried.
        return {"state": "processed", "pending": (), "skipped": tuple(evidence.attendance), "delivered": ()}

    pending, skipped, delivered = [], [], []
    for member_id in sorted(set(evidence.attendance)):
        try:
            member = guild.get_member(member_id)
            if member is None:
                member = await guild.fetch_member(member_id)
        except discord.NotFound:
            skipped.append(member_id)
            continue
        except (discord.Forbidden, discord.HTTPException):
            pending.append(member_id)
            continue
        if member is None or member.bot or member.guild.id != guild.id:
            skipped.append(member_id)
            continue
        # Owner 2026-12-24: an event is an event. Official events give the same XP; the
        # Skill's separate ``communityEvent`` source is no longer used.
        sources = [("participant", "lfgParticipation")]
        if evidence.confirmed_host_id == member_id:
            sources.append(("host", "eventHost"))
        failed = False
        for kind, source in sources:
            # Participation identity does not depend on official classification;
            # even an erroneous later reclassification cannot double-pay it.
            payload = {"memberId": member_id, "source": source, "units": 1,
                "occurredAt": evidence.completed_at,
                "dedupeKey": f"event:{evidence.event_id}:{evidence.start_at}:{kind}:{member_id}"}
            try:
                result = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                    contract_id=RECORD_ACTIVITY_API, payload=payload)
            except Exception:
                failed = True
                log.warning("Progression completion delivery pending guild=%s", guild.id)
                continue
            try:
                await emit_progression_award_notice(guild, payload, dict(result or {}))
            except Exception:
                log.warning("Progression award notice unavailable guild=%s", guild.id)
        (pending if failed else delivered).append(member_id)
        if not failed:
            await _private_signals(bot, guild, evidence, member_id)
    return {"state": "pending" if pending else "processed", "pending": tuple(pending),
        "skipped": tuple(skipped), "delivered": tuple(delivered)}
