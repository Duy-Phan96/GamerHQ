"""Active Self-Test journeys (stage 2), only on the protected Staging binding.

A journey runs the same Skill operations as the buttons for the first test
account and removes everything it made. It never touches Discord: the test
event is private and has no chat, voice channel or reminder. The deletion
journey uses an invented member that is not on the server.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import date, timedelta

from skill_runtime import SkillManagementConflictError

log = logging.getLogger(__name__)
SKILL = "event-manager"
TEST_EVENT = "Self-Test (automatic)"
SESSIONS = 3
DEPARTED = 100_000_000_000_000_007  # no real account: nobody with this ID is on the server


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


async def _xp(bot, guild, member_id):
    status = await bot.skill_runtime.call_management(guild_id=guild.id, skill_id="progression", actor_id=member_id,
                                                     contract_id="progression.member-status.v1", payload={})
    return int(status["totalXp"])


async def _store_traces(bot, guild, host_id):
    """What a member who left can leave behind: XP, dailies, settings, suggestion, ticket, event."""
    from database import dailies, db
    from services import event_reminders, member_follows, say_hi
    now = int(time.time())
    for source in ("chat", "voice"):
        await bot.skill_runtime.call_management(
            guild_id=guild.id, skill_id="progression", contract_id="progression.record-activity.v1",
            payload={"memberId": DEPARTED, "source": source, "units": 1, "occurredAt": now,
                     "dedupeKey": f"selftest:{source}:{DEPARTED}:{now}"})
    dailies.add_progress(guild.id, DEPARTED, date.today().isoformat(), "selftest", 1, 2, now)
    say_hi.set_enabled(guild.id, DEPARTED, False)
    event_reminders.set_dm_enabled(guild.id, DEPARTED, False)
    member_follows.set_allowed(guild.id, DEPARTED, True)
    with db.connect() as conn:
        conn.execute("INSERT INTO suggestions(guild_id,author_discord_id,title,content,created_at,updated_at,"
                     "staff_channel_id) VALUES(?,?,'Self-Test','Self-Test',?,?,0)", (guild.id, DEPARTED, now, now))
        ticket = conn.execute("INSERT INTO support_tickets(guild_id,creator_discord_id,subject,description,status,"
                              "created_at,updated_at,closed_at) VALUES(?,?,'Self-Test','Self-Test','CLOSED',?,?,?)",
                              (guild.id, DEPARTED, now, now, now)).lastrowid
        conn.execute("INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,'opened',?)",
                     (ticket, DEPARTED, now))
    draft = (await _call(bot, guild, host_id, "describe", {}))["defaultDraft"]
    draft.update(name=TEST_EVENT, kind="once", startDate=(date.today() + timedelta(days=2)).isoformat(),
                 localTime="12:00", timezone="UTC", visibility="private", chatEnabled=False, voiceEnabled=False,
                 remindersEnabled=False, members=f"{host_id},{DEPARTED}", requestId=f"selftest-{uuid.uuid4()}")
    return (await _call(bot, guild, host_id, "create", draft))["event"]["id"]


async def erasure_journey(bot, guild, host_id) -> str:
    """Store data of an invented departed member, delete it, and check that others keep theirs."""
    from services import member_erasure as erasure
    await _remove(bot, guild, host_id)  # from an interrupted run
    erasure.erase_stored(guild.id, DEPARTED)
    before = await _xp(bot, guild, host_id)
    try:
        event_id = await _store_traces(bot, guild, host_id)
        planned, reasons = erasure.preview(guild.id, DEPARTED)
        _expect(reasons, [], "Deletion blocked by")
        for area in ("XP, levels and achievements", "Events and Say Thanks", "Tickets and applications", "Dailies"):
            _expect(area in planned, True, f"{area} found")
        if not erasure.remaining(guild.id, DEPARTED):
            raise AssertionError("The preview changed stored data")
        count, _ = await erasure.erase(bot, guild, DEPARTED, note=False)
        _expect(erasure.remaining(guild.id, DEPARTED), [], "Data left after deleting")
        saved = await _call(bot, guild, host_id, "get", {"eventId": event_id})
        _expect(saved["state"]["ownerId"], str(host_id), "Host of the shared event")
        if await _xp(bot, guild, host_id) < before:
            raise AssertionError("Another member lost XP")
    finally:
        await _remove(bot, guild, host_id)
        erasure.erase_stored(guild.id, DEPARTED)
    return f"{sum(count.values())} records of a departed member in {len(planned)} areas deleted, nothing left."
