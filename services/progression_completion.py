"""Trusted bridge for the Event Manager completion outbox.

Reuse the existing progression sampler; never award from a registration list.
Explicit immutable per-guild cutover is provisioned by the integration owner.
No Discord/UI caller can acknowledge delivery.
"""
import logging
import re
import time

from database import db, tenants

log = logging.getLogger(__name__)
EVENT_SKILL = "event-manager"
CONTRACTS = frozenset(f"event-manager.completion-{op}.v1" for op in ("preview", "confirm", "pending", "ack"))
PROGRESSION_CONTRACTS = {"progression.validate-config.v1", "progression.record-activity.v1"}
WINDOW_SECONDS = 72 * 3600


def supports_completion(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if not registry or not all(registry.contains(s) for s in (EVENT_SKILL, "progression")):
        return False
    event = registry.get(EVENT_SKILL).manifest
    progression = registry.get("progression").manifest
    return (CONTRACTS <= {c.id for c in event.management_apis.exposes}
        and PROGRESSION_CONTRACTS <= {c.id for c in progression.management_apis.exposes}
        and "storage.atomic" in event.permissions and "storage.atomic" in progression.permissions)


def activation_key(guild_id):
    return f"progression_event_completion_not_before:{int(guild_id)}"


def cutover(guild_id, *, now=None):
    tenants.require_guild(guild_id)
    value = db.get_setting(activation_key(guild_id))
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        return None
    instant = int(value)
    return instant if instant <= (int(time.time()) if now is None else now) else None


def eligible_rows(event, rows, actor_id, *, not_before, now):
    if (not_before is None or event.get("status") == "deleted"
            or event.get("ownerId") != str(actor_id) or str(actor_id) not in event.get("members", ())):
        return ()
    result = []
    for row in rows:
        snapshot = row.get("completionSnapshot")
        if not isinstance(snapshot, dict):
            continue
        completed = snapshot.get("completedAt")
        if (row.get("status") == "completed" and snapshot.get("hostId") == str(actor_id)
                and snapshot.get("official") == (event.get("official") is True)
                and type(completed) is int and not_before <= completed <= now < completed + WINDOW_SECONDS):
            result.append(row)
    return tuple(sorted(result, key=lambda row: row["startAt"], reverse=True))


async def ready(bot, guild_id):
    if not supports_completion(bot):
        return False
    for skill in (EVENT_SKILL, "progression"):
        status = await bot.skill_runtime.status(guild_id=guild_id, skill_id=skill)
        if not (status.installed and status.enabled and status.running):
            return False
    return True


def member_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value) or int(value) >= 2**64:
        raise ValueError("Invalid completion member identity.")
    return int(value)


def parse_evidence(raw, guild_id, *, not_before, now):
    from services.progression_event_awards import CompletedOccurrenceEvidence
    fields = {"receiptId", "guildId", "eventId", "startAt", "completedAt", "status",
        "attendance", "confirmedHostId", "official"}
    if not isinstance(raw, dict) or set(raw) != fields or not isinstance(raw["attendance"], (tuple, list)):
        raise ValueError("Invalid completion receipt.")
    if raw["receiptId"] != f"{raw['eventId']}:{raw['startAt']}":
        raise ValueError("Invalid completion receipt identity.")
    evidence = CompletedOccurrenceEvidence(raw["guildId"], raw["eventId"], raw["startAt"],
        raw["completedAt"], raw["status"], tuple(member_id(x) for x in raw["attendance"]),
        None if raw["confirmedHostId"] is None else member_id(raw["confirmedHostId"]), raw["official"])
    evidence.validate(guild_id, not_before=not_before, now=now)
    if not evidence.attendance or len(set(evidence.attendance)) != len(evidence.attendance):
        raise ValueError("Invalid confirmed attendance.")
    return evidence


async def deliver_page(bot, guild, *, after="", now=None, limit=5):
    """One bounded page per existing cycle; rotate to avoid starving later receipts."""
    from services.progression_event_awards import award_confirmed_occurrence
    now = int(time.time()) if now is None else now
    if not await ready(bot, guild.id):
        return ""
    boundary = cutover(guild.id, now=now)
    if boundary is None:
        return ""
    runtime = bot.skill_runtime
    response = await runtime.call_management(guild_id=guild.id, skill_id=EVENT_SKILL,
        contract_id="event-manager.completion-pending.v1", payload={"after": after, "limit": limit})
    rows, cursor = response["receipts"], response["nextCursor"]
    if not isinstance(rows, (tuple, list)) or len(rows) > limit or (
            cursor is not None and (not isinstance(cursor, str) or cursor <= after)):
        raise ValueError("Invalid completion page.")
    for raw in rows:
        try:
            evidence = parse_evidence(raw, guild.id, not_before=boundary, now=now)
            outcome = await award_confirmed_occurrence(bot, guild, evidence, not_before=boundary, now=now)
            if outcome["state"] != "processed" or outcome["pending"]:
                continue
            if set(outcome["delivered"]) | set(outcome["skipped"]) != set(evidence.attendance):
                continue
            # Recheck boundary; a changed/disabled policy cannot acknowledge an
            # old delivery as successful. XP receipts prevent duplicate awards.
            if cutover(guild.id, now=now) != boundary or not await ready(bot, guild.id):
                return ""
            ack = await runtime.call_management(guild_id=guild.id, skill_id=EVENT_SKILL,
                contract_id="event-manager.completion-ack.v1", payload={"receiptId": raw["receiptId"]})
            if ack.get("acknowledged") is not True or ack.get("receiptId") != raw["receiptId"]:
                raise ValueError("Completion acknowledgement not verified.")
        except Exception as exc:
            log.warning("Completion delivery retained guild=%s error=%s", guild.id, type(exc).__name__)
    return cursor or ""
