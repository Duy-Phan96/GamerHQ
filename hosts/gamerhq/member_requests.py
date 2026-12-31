"""Requests a signed-in member sends to the team from the website.

Support tickets, event ideas, team applications and suggestions go through the same
services as the forms in Discord. A ticket is a private Discord chat, so the
conversation itself stays there.
"""
from __future__ import annotations

import logging

from database import db
from hosts.gamerhq.public_api import Refused, _iso
from services import rank_perks, streamer_area, streamer_join, ticket_service as tickets
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
SHOWN = 20
# Fields of each request with their longest text, in characters as Discord counts them.
FIELDS = {
    "support": {"subject": 100, "text": 900},
    "event": {"title": 80, "game": 70, "schedule": 100, "rhythm": 50, "description": 300},
    "application": {"position": 40, "motivation": 250, "contribution": 250},
    "suggestion": {"title": 100, "idea": 1000, "reason": 1000},
    "game": {"name": 100},
    "streamer": {"link": 200},
}
OPTIONAL = {"reason"}
MULTILINE = {"text", "description", "motivation", "contribution", "idea", "reason"}


def _invalid():
    return Refused(400, "invalid", "This request is not valid.")


def _fields(body):
    if not isinstance(body, dict) or set(body) != {"kind", "fields"} or not isinstance(body["kind"], str):
        raise _invalid()
    limits, fields = FIELDS.get(body["kind"]), body["fields"]
    if limits is None or not isinstance(fields, dict) or set(fields) != set(limits):
        raise _invalid()
    values = {}
    for name, limit in limits.items():
        if not isinstance(fields[name], str):
            raise _invalid()
        value = values[name] = fields[name].replace("\r\n", "\n").strip()
        if (not value and name not in OPTIONAL) or (name not in MULTILINE and "\n" in value):
            raise _invalid()
        if len(value.encode("utf-16-le", "surrogatepass")) // 2 > limit:
            raise Refused(400, "too_long", "This text is too long.")
    return body["kind"], values


def open_positions(guild):
    return [{"position": kind, "label": label, "question": question}
            for kind, (label, question) in tickets.TEAM_APPLICATIONS.items()
            if tickets.recruitment_enabled(guild, kind)]


def _link(guild, member, item):
    """The ticket chat, only while this member can open it."""
    channel = guild.get_channel(item["channel_id"]) if item.get("channel_id") else None
    if channel is None or not item.get("opening_message_id"):
        return None
    access = channel.permissions_for(member)
    if not (access.view_channel and access.read_message_history):
        return None
    return f"https://discord.com/channels/{guild.id}/{channel.id}"


async def _suggest(guild, member, title, idea, reason=""):
    from cogs import suggestions
    result = await suggestions.deliver(guild, member.id, title, idea, reason)
    if result == "wait":
        raise Refused(429, "too_many", "Wait a moment before the next suggestion.")
    return {"saved": True, "pending": result == "processing"}


async def _join_streamer(guild, member, link):
    """Join as a Streamer: the role at once, the same step as in Discord."""
    try:
        link = streamer_area.validate_link(link)
    except ValueError:
        raise Refused(400, "invalid_link", "Use your Twitch, YouTube, Kick or TikTok channel link.") from None
    try:
        result = await streamer_join.join(guild, member, link)
    except streamer_join.Removed:
        raise Refused(409, "removed", "The team removed your Streamer role.") from None
    except streamer_join.Paused:
        raise Refused(409, "closed", "Joining as a streamer is paused.") from None
    setup = streamer_area.channel(guild, streamer_area.SETUP)
    return {"saved": True, "existing": result == streamer_join.ALREADY,
            "url": f"https://discord.com/channels/{guild.id}/{setup.id}" if setup else None}


def actions(bot):
    """The read action and the change, for ``member_api.add_routes``."""

    async def level_of(guild, member):
        """Shown to the event team for context only."""
        from types import SimpleNamespace
        from services.progression_member_ui import STATUS, member_call
        try:
            level = (await member_call(SimpleNamespace(client=bot, guild=guild, user=member), STATUS))["level"]
        except Exception:
            log.info("Event request level unavailable for guild=%s", guild.id)
            return None
        return level if type(level) is int and level >= 0 else None

    async def read(guild, member, body):
        with db.connect() as conn:
            own = [dict(row) for row in conn.execute(
                "SELECT * FROM support_tickets WHERE guild_id=? AND creator_discord_id=? ORDER BY id DESC LIMIT ?",
                (guild.id, member.id, SHOWN))]
            ideas = conn.execute(
                "SELECT title,status,created_at FROM suggestions WHERE guild_id=? AND author_discord_id=? ORDER BY id DESC LIMIT ?",
                (guild.id, member.id, SHOWN)).fetchall()
        return {
            "eventRequests": tickets.event_request_role(guild) is not None,
            "applications": open_positions(guild),
            "streamer": {"open": streamer_join.is_open(guild), "joined": streamer_area.is_streamer(member)},
            "tickets": [{"type": tickets.TICKET_TYPES.get(item["ticket_type"], "Request"), "subject": item["subject"],
                         "status": item["status"], "createdAt": _iso(item["created_at"]),
                         "url": _link(guild, member, item)} for item in own],
            "suggestions": [{"title": row["title"], "status": row["status"], "createdAt": _iso(row["created_at"])}
                            for row in ideas],
        }

    async def send(guild, member, body):
        kind, values = _fields(body)
        try:
            if kind == "suggestion":
                return await _suggest(guild, member, values["title"], values["idea"], values["reason"])
            if kind == "game":
                known = db.get_game_by_name(values["name"])
                if known and known.get("selectable"):
                    raise Refused(409, "game_exists", "This game is already available.")
                return await _suggest(guild, member, f"Game: {values['name']}"[:100], values["name"])
            if kind == "streamer":
                return await _join_streamer(guild, member, values["link"])
            if kind == "support":
                item, created = await tickets.open_ticket(guild, member, values["subject"], values["text"])
            elif kind == "event":
                if values["rhythm"] not in tickets.REPEAT_CHOICES:
                    raise _invalid()
                hosted = await rank_perks.hosted_events(bot, member) if rank_perks.event_limit(member) else 0
                item, created = await tickets.open_event_request(
                    guild, member, values["title"], values["game"], values["schedule"], values["rhythm"],
                    values["description"], level=await level_of(guild, member), hosted=hosted)
            else:
                if values["position"] not in tickets.TEAM_APPLICATIONS or not tickets.recruitment_enabled(guild, values["position"]):
                    raise Refused(409, "closed", "This position is not open right now.")
                item, created = await tickets.open_team_application(
                    guild, member, values["position"], values["motivation"], values["contribution"])
        except ServerMessageError as error:
            log.warning("Website request needs staff setup kind=%s detail=%s", kind, str(error)[:200])
            raise Refused(409, "not_ready", "The team has to set this up first.") from None
        except ValueError as error:
            if "Please wait" in str(error):
                raise Refused(429, "wait", "One event idea per day, three per week.") from None
            if "at the same time" in str(error):
                raise Refused(409, "event_limit", str(error)) from None
            raise
        return {"saved": True, "existing": not created, "url": _link(guild, member, item)}

    return read, {"requests": send}
