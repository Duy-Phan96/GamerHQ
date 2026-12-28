"""Active Self-Test journeys (stage 2), only on the protected Staging binding.

A journey runs the same Skill operations as the buttons for the first test
account and removes everything it made. It never touches Discord: the test
event is private and has no chat, voice channel or reminder.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from skill_runtime import SkillManagementConflictError

log = logging.getLogger(__name__)
SKILL = "event-manager"
TEST_EVENT = "Self-Test (automatic)"
SESSIONS = 3


def allowed(bot) -> bool:
    """Only Staging runs with the tenant pilot binding, which excludes the Production bot and server."""
    return getattr(bot, "guild_routes", None) is not None


async def _call(bot, guild, member_id, operation, payload):
    return await bot.skill_runtime.call_management(guild_id=guild.id, skill_id=SKILL, actor_id=member_id,
        contract_id=f"event-manager.{operation}.v1", payload=payload)


async def _change(bot, guild, member_id, operation, event_id, **values):
    """Use the current revision; the event loop may change it in between."""
    for attempt in range(3):
        current = (await _call(bot, guild, member_id, "get", {"eventId": event_id}))["event"]
        payload = {"eventId": event_id, "revision": current["revision"], **values}
        if operation == "update":
            state = {key: value for key, value in current.items() if key not in ("id", "revision")}
            payload = {**state, **payload}
        try:
            return await _call(bot, guild, member_id, operation, payload)
        except SkillManagementConflictError:
            if attempt == 2:
                raise


async def _leftovers(bot, guild, member_id):
    events = (await _call(bot, guild, member_id, "list", {}))["events"]
    return [event["id"] for event in events if event["config"]["name"] == TEST_EVENT
            and event.get("ownerId") == str(member_id) and event["status"] != "deleted"]


async def _remove(bot, guild, member_id):
    for event_id in await _leftovers(bot, guild, member_id):
        await _change(bot, guild, member_id, "delete-retire", event_id)


def _expect(value, wanted, what):
    if value != wanted:
        raise AssertionError(f"{what}: expected {wanted}, got {value}")


async def event_journey(bot, guild, member_id) -> str:
    """Create a recurring event with a last date, check its sessions, edit it, delete it."""
    await _remove(bot, guild, member_id)  # from an interrupted run
    first = date.today() + timedelta(days=2)
    draft = (await _call(bot, guild, member_id, "describe", {}))["defaultDraft"]
    draft.update(name=TEST_EVENT, kind="recurring", weekdays=list(range(7)), startDate=first.isoformat(),
                 lastDate=(first + timedelta(days=SESSIONS - 1)).isoformat(), localTime="12:00", timezone="UTC",
                 visibility="private", chatEnabled=False, voiceEnabled=False, remindersEnabled=False,
                 requestId=f"selftest-{uuid.uuid4()}")
    try:
        event_id = (await _call(bot, guild, member_id, "create", draft))["event"]["id"]
        saved = await _call(bot, guild, member_id, "get", {"eventId": event_id})
        _expect(saved["state"]["ownerId"], str(member_id), "Host")
        _expect(len(saved["history"]["occurrences"]), SESSIONS, "Sessions until the last date")
        await _change(bot, guild, member_id, "update", event_id, maxPlayers=7)
        saved = await _call(bot, guild, member_id, "get", {"eventId": event_id})
        _expect(saved["event"]["maxPlayers"], 7, "Player limit after editing")
    finally:
        await _remove(bot, guild, member_id)
    _expect(await _leftovers(bot, guild, member_id), [], "Events left after deleting")
    return f"Created with {SESSIONS} sessions, edited and deleted."
