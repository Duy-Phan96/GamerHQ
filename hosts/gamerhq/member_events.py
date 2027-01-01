"""Events for a signed-in member on the website: join, leave, invitations, reminders.

Uses the same path as the buttons in Discord (``cogs/event_manager.py``): the Event
Manager decides, then the event's chat, card and access follow. Whatever needs a longer
dialog (applying, hosting, removing an event) stays in Discord.
"""
from __future__ import annotations

import asyncio
import logging
import time
from types import SimpleNamespace

from services import event_calendar, event_cohosts, event_languages, event_reminders, public_event_cards
from hosts.gamerhq import member_cards
from hosts.gamerhq.public_api import Refused, _iso

log = logging.getLogger(__name__)
DAYS = 28
MAX_SESSIONS = 100
_running = set()  # asyncio itself keeps only weak references to tasks


class _Caller:
    """The part of a Discord interaction that the event functions use."""

    def __init__(self, bot, guild, member):
        self.client, self.guild, self.user = bot, guild, member
        self.followup = SimpleNamespace(send=self._keep)
        self.message = ""

    async def _keep(self, content="", **_view):
        self.message = str(content or "")


def _invalid():
    return Refused(400, "invalid", "This change is not valid.")


def _changed():
    return Refused(409, "changed", "This event changed in the meantime. Reload the page.")


def _parts(member, event, row):
    """(belongs to the event, takes part in this session)"""
    actor = str(member.id)
    belongs = actor == event.get("ownerId") or actor in event.get("members", ())
    joined = actor in row["participants"] and (belongs or actor not in event.get("revokedAccess", ()))
    return belongs, joined


def _hosts(guild, event):
    """Display names of the people named as hosts on the event card, the organizer first."""
    ids = event_cohosts.ordered(event.get("ownerId"), event_cohosts.get(guild.id, event["id"]))
    return [member.display_name for member in (guild.get_member(int(ident)) for ident in ids) if member is not None]


def _player_names(event, row, visible):
    """Display names of the players whose member card is visible on the website."""
    return sorted((member.display_name for member in visible if _parts(member, event, row)[1]), key=str.casefold)


def _sessions(guild, member, snapshot, *, visible=()):
    """Open public sessions and the member's own ones. Other private events are left out.

    ``visible`` are the members whose names may be shown as players.
    """
    now = time.time()
    events = {event["id"]: event for event in snapshot["events"]}
    found = []
    for row in snapshot["occurrences"]:
        event = events.get(row["eventId"])
        if event is None or event["status"] not in ("active", "paused") or row["status"] not in ("scheduled", "active"):
            continue
        config = event["config"]
        belongs, joined = _parts(member, event, row)
        public = config["visibility"] == "public"
        if not (belongs or joined or (public and event["status"] == "active")):
            continue
        duration = row.get("configSnapshot", config)["durationMinutes"]
        if row["startAt"] + duration * 60 <= now or row["startAt"] > now + DAYS * 86400:
            continue
        players, capacity = len(set(row["participants"])), config["maxPlayers"]
        official = event.get("official") is True
        found.append({
            "event": event["id"],
            "start": row["startAt"],
            "startsAt": _iso(row["startAt"]),
            "url": event_reminders.public_card_url(guild, event["id"]),
            "minutes": duration,
            "title": str(config["name"])[:100],
            "game": str(config.get("game") or "")[:100] or None,
            "languages": list(event_languages.for_state(guild.id, event)),
            "description": str(config.get("description") or "")[:500],
            "players": players,
            "playerNames": _player_names(event, row, visible),
            "hosts": _hosts(guild, event),
            "capacity": capacity,
            "recurring": config.get("kind") != "once",
            "official": official,
            "streamer": event_calendar.is_streamer_session(guild, SimpleNamespace(
                event_id=event["id"], owner_id=str(event.get("ownerId") or ""), start_at=row["startAt"], official=official)),
            "public": public,
            "paused": event["status"] == "paused",
            "host": str(member.id) == event.get("ownerId"),
            "member": belongs,
            "joined": joined,
            "needsApplication": config.get("participationMode") == "application_required" and not belongs,
        })
    return sorted(found, key=lambda item: (item["start"], item["event"]))[:MAX_SESSIONS]


def actions(bot):
    """The read action and the changes, for ``member_api.add_routes``."""

    async def call(caller, operation, payload):
        from cogs.event_manager import call as event_call
        return await event_call(caller, operation, payload)

    async def snapshot_of(guild):
        snapshot = await event_calendar.read_snapshot(bot.skill_runtime, guild)
        if snapshot is None:
            raise Refused(409, "events_off", "Events are not available right now.")
        return snapshot

    def follow_up(caller, event_id, message):
        """Bring chat, access and card up to date after the answer.

        That takes several Discord requests per player of the event, so the member
        does not wait for it. The Event Manager's own schedule repeats a failed pass.
        """
        started = time.monotonic()

        async def run():
            try:
                await bot.get_cog("EventManager").finish(caller, event_id, message, after_member_change=True)
                log.info("Website event follow-up done seconds=%.1f complete=%s",
                         time.monotonic() - started, caller.message == message)
            except Exception as error:
                log.warning("Website event follow-up pending (%s)", type(error).__name__)

        routes = getattr(bot, "guild_routes", None)
        task = routes.create_retry(caller.guild.id, run) if routes is not None else asyncio.create_task(run())
        _running.add(task)
        task.add_done_callback(_running.discard)
        return {"saved": True, "pending": True}

    async def read(guild, member, body):
        from cogs.event_manager import supports_attendance
        reminders = event_reminders.dm_enabled(guild.id, str(member.id))
        snapshot = await event_calendar.read_snapshot(bot.skill_runtime, guild)
        if snapshot is None:
            return {"available": False, "sessions": [], "invitations": [], "reminders": reminders}
        caller = _Caller(bot, guild, member)
        invitations = (await call(caller, "invitations", {}))["invitations"] if supports_attendance(caller) else []
        return {
            "available": True,
            # Not cached: hiding a card takes effect at once.
            "sessions": _sessions(guild, member, snapshot, visible=[person for _, person in member_cards.shown(guild)]),
            "invitations": [{"event": item["eventId"], "revision": item["revision"], "title": str(item["name"])[:100],
                             "needsApplication": item.get("participationMode") == "application_required"}
                            for item in invitations],
            "reminders": reminders,
        }

    async def save_attendance(guild, member, body):
        """Join or leave one session, or leave a weekly event for good."""
        from cogs.event_manager import CONFLICTS, member_write, require_event_ready
        if (not isinstance(body, dict) or set(body) != {"event", "start", "action"} or not isinstance(body["event"], str)
                or type(body["start"]) is not int or body["action"] not in ("join", "leave", "leave-event")):
            raise _invalid()
        event_id, start, action = body["event"], body["start"], body["action"]
        caller = _Caller(bot, guild, member)

        async def write():
            # The public card takes the same lock: identity check and write belong together.
            async with public_event_cards.guild_lock(guild.id):
                snapshot = await snapshot_of(guild)
                session = next((item for item in _sessions(guild, member, snapshot)
                                if item["event"] == event_id and item["start"] == start), None)
                if session is None:
                    raise _changed()
                if action == "join":
                    if session["paused"]:
                        raise Refused(409, "paused", "This event is paused.")
                    if session["needsApplication"]:
                        raise Refused(409, "application", "Apply for this event in Discord.")
                    if not session["joined"] and session["players"] >= session["capacity"]:
                        raise Refused(409, "full", "This session is full.")
                elif session["host"] and (action == "leave-event" or not session["recurring"]):
                    # Leaving hands the event over or removes it. Discord asks first.
                    raise Refused(409, "host", "You host this event. Manage it in Discord.")
                await require_event_ready(caller, public=session["public"])
                if action == "leave-event":
                    revision = next(event["revision"] for event in snapshot["events"] if event["id"] == event_id)
                    message = (await call(caller, "leave-membership",
                                          {"eventId": event_id, "revision": revision}))["message"]
                else:
                    message = await bot.get_cog("EventManager").member_action(
                        caller, event_id, action, start_at=start, defer_finish=True)
            return message

        try:
            message = await member_write(guild.id, event_id, write)
            if not message:
                raise _changed()
            return follow_up(caller, event_id, message)
        except (ValueError, PermissionError, *CONFLICTS) as error:
            log.info("Website event change refused action=%s (%s)", action, type(error).__name__)
            if "full" in str(error):  # a weekly event can be full in a later session
                raise Refused(409, "full", "This event is full.") from None
            raise _changed() from None

    async def answer_invitation(guild, member, body):
        from cogs.event_manager import CONFLICTS, member_write
        if (not isinstance(body, dict) or set(body) != {"event", "revision", "accept"} or not isinstance(body["event"], str)
                or type(body["revision"]) is not int or not isinstance(body["accept"], bool)):
            raise _invalid()
        await snapshot_of(guild)
        caller = _Caller(bot, guild, member)

        async def write():
            current = (await call(caller, "invitations", {}))["invitations"]
            invitation = next((item for item in current if item["eventId"] == body["event"]), None)
            if invitation is None or invitation["revision"] != body["revision"]:
                raise _changed()
            if body["accept"] and invitation.get("participationMode") == "application_required":
                raise Refused(409, "application", "Apply for this event in Discord.")
            return await call(caller, "invite-response", {
                "eventId": body["event"], "revision": body["revision"], "accept": body["accept"]})

        try:
            result = await member_write(guild.id, body["event"], write)
            if result["state"] != ("accepted" if body["accept"] else "declined"):
                raise _changed()
            if result.get("synchronizationPending") is True:
                return follow_up(caller, body["event"], "Invitation answered.")
        except (ValueError, PermissionError, *CONFLICTS) as error:
            log.info("Website invitation answer refused (%s)", type(error).__name__)
            raise _changed() from None

    async def save_reminders(guild, member, body):
        if not isinstance(body, dict) or set(body) != {"on"} or not isinstance(body["on"], bool):
            raise _invalid()
        event_reminders.set_dm_enabled(guild.id, str(member.id), body["on"])

    return read, {"events": save_attendance, "invitations": answer_invitation, "reminders": save_reminders}
