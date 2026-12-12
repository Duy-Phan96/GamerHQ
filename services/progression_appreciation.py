"""Prepared Host-only bridge for committed Appreciation receipts.

This module is deliberately not called by a cog or scheduler yet. The future
paired contracts must be reviewed together with the Web transport denial.
No direct Skill imports, storage access, Discord mutations or extra jobs.
"""
from collections.abc import Mapping
from hashlib import sha256
import logging
import re
import time

from database import db, tenants

log = logging.getLogger(__name__)
EVENT_SKILL = "event-manager"
XP_SKILL = "progression"
PENDING = "event-manager.appreciation-pending.v1"
ACK = "event-manager.appreciation-ack.v1"
AWARD = "progression.appreciation-award.v1"
CONFIG = "progression.get-config.v1"
HEX = re.compile(r"[0-9a-f]{64}")
OCCURRENCE = re.compile(r"[a-zA-Z0-9-]{1,64}:[1-9][0-9]{0,18}")
FIELDS = {"receiptId", "guildId", "occurrenceId", "giverId", "recipientId",
          "acceptedAt", "epoch"}


def activation_key(guild_id):
    return f"progression_appreciation_not_before:{guild_id}"


def cutover(guild_id, *, now):
    tenants.require_guild(guild_id)
    value = db.get_setting(activation_key(guild_id))
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        return None
    instant = int(value)
    return instant if instant <= min(now, 4_102_444_800) else None


def supports_delivery(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if registry is None:
        return False
    for skill, contracts in ((EVENT_SKILL, {PENDING, ACK}), (XP_SKILL, {AWARD, CONFIG})):
        if not registry.contains(skill):
            return False
        manifest = registry.get(skill).manifest
        if ("storage.atomic" not in manifest.permissions or
                not contracts <= {item.id for item in manifest.management_apis.exposes}):
            return False
    return True


async def ready(bot, guild_id, *, epoch):
    if not supports_delivery(bot):
        return False
    runtime = bot.skill_runtime
    for skill in (EVENT_SKILL, XP_SKILL):
        status = await runtime.status(guild_id=guild_id, skill_id=skill)
        if not (status.installed and status.enabled and status.running):
            return False
    result = await runtime.call_management(guild_id=guild_id, skill_id=XP_SKILL,
                                           contract_id=CONFIG, payload={})
    config = result.get("config")
    policy = config.get("appreciationXp") if isinstance(config, Mapping) else None
    return (isinstance(policy, Mapping) and policy.get("enabled") is True
            and type(policy.get("epoch")) is int and policy["epoch"] == epoch)


def member_id(raw):
    if (not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", raw)
            or int(raw) >= 2**64):
        raise ValueError("Invalid appreciation member identity.")
    return int(raw)


def parse_evidence(raw, guild_id, *, epoch, now):
    if not isinstance(raw, Mapping) or set(raw) != FIELDS:
        raise ValueError("Invalid appreciation receipt.")
    if type(raw["guildId"]) is not int or raw["guildId"] != guild_id:
        raise PermissionError("Appreciation belongs to another guild.")
    occurrence = raw["occurrenceId"]
    if not isinstance(occurrence, str) or not OCCURRENCE.fullmatch(occurrence):
        raise ValueError("Invalid occurrence.")
    start = int(occurrence.rsplit(":", 1)[1])
    accepted = raw["acceptedAt"]
    if (type(raw["epoch"]) is not int or raw["epoch"] != epoch or type(accepted) is not int
            or not 0 < epoch <= start <= accepted <= min(now, 4_102_444_800)):
        raise ValueError("Invalid appreciation acceptance or epoch.")
    giver, recipient = member_id(raw["giverId"]), member_id(raw["recipientId"])
    expected = sha256(f"{guild_id}:{occurrence}:{giver}:{recipient}".encode()).hexdigest()
    if giver == recipient or raw["receiptId"] != expected:
        raise ValueError("Invalid appreciation identity.")
    return dict(raw)


def terminal_result(result, evidence):
    """Only acknowledge a matching, internally consistent terminal result."""
    if (not isinstance(result, Mapping) or result.get("receiptId") != evidence["receiptId"]
            or type(result.get("memberId")) is not int
            or result["memberId"] != int(evidence["giverId"])
            or type(result.get("awardedXp")) is not int):
        return None
    amount, reason = result["awardedXp"], result.get("reason")
    if reason == "awarded" and 0 < amount <= 1_000_000:
        return reason
    if reason == "capped" and amount == 0:
        return reason
    if reason == "duplicate" and amount == 0:
        original = result.get("originalAwardedXp")
        if type(original) is int and 0 <= original <= 1_000_000:
            return reason
    return None


async def deliver_page(bot, guild, *, after="", now=None, limit=5):
    """Bounded, retryable one-page bridge for the future existing cadence.

    No caller-supplied receipt payload. Only committed evidence obtained from
    the Event Manager is forwarded unchanged to the Progression contract.
    A transient or ambiguous result never removes the durable pending item.
    """
    now = int(time.time()) if now is None else now
    if (type(limit) is not int or not 1 <= limit <= 25
            or not isinstance(after, str) or (after and not HEX.fullmatch(after))):
        raise ValueError("Invalid appreciation delivery page.")
    epoch = cutover(guild.id, now=now)
    if epoch is None or not await ready(bot, guild.id, epoch=epoch):
        return ""
    runtime = bot.skill_runtime
    response = await runtime.call_management(guild_id=guild.id, skill_id=EVENT_SKILL,
        contract_id=PENDING, payload={"after": after, "limit": limit, "epoch": epoch})
    if not isinstance(response, Mapping):
        raise ValueError("Invalid appreciation pending page.")
    rows, cursor = response.get("receipts"), response.get("nextCursor")
    if (not isinstance(rows, (tuple, list)) or len(rows) > limit
            or (cursor is not None and (not isinstance(cursor, str)
                or not HEX.fullmatch(cursor) or cursor <= after))):
        raise ValueError("Invalid appreciation pending page.")
    # Validate the page before any awards, including cursor order and duplicates.
    evidence = [parse_evidence(row, guild.id, epoch=epoch, now=now) for row in rows]
    ids = [row["receiptId"] for row in evidence]
    if ids != sorted(set(ids)) or any(ident <= after for ident in ids) or (
            cursor is not None and ids and cursor < ids[-1]):
        raise ValueError("Invalid appreciation page order.")
    for row in evidence:
        try:
            if cutover(guild.id, now=now) != epoch or not await ready(bot, guild.id, epoch=epoch):
                return ""
            result = await runtime.call_management(guild_id=guild.id, skill_id=XP_SKILL,
                                                   contract_id=AWARD, payload=row)
            terminal = terminal_result(result, row)
            if terminal is None:
                continue
            if cutover(guild.id, now=now) != epoch or not await ready(bot, guild.id, epoch=epoch):
                return ""
            ack = await runtime.call_management(guild_id=guild.id, skill_id=EVENT_SKILL,
                contract_id=ACK, payload={"receiptId": row["receiptId"], "epoch": epoch,
                                         "terminal": terminal})
            if (not isinstance(ack, Mapping) or ack.get("receiptId") != row["receiptId"]
                    or ack.get("acknowledged") is not True):
                raise ValueError("Appreciation acknowledgement not verified.")
        except Exception as exc:
            log.warning("Appreciation delivery retained guild=%s error=%s", guild.id, type(exc).__name__)
    return cursor or ""
