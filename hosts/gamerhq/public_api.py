"""Read-only data for the public GamerHQ website.

This is a separate listener from the Host Web API on purpose: that one is an
administrative surface with write routes. This one serves a single guild, only
GET, and only fields that every visitor of the website may see. It never returns
member IDs or Discord resource IDs, and member names only for members
who agreed to appear on the website. The one personal route,
/public/v1/me, answers only for the member whose Discord sign-in it can verify.
With its own switch, member_api.py lets that member change their own profile, join events and send requests.
See docs/public-api.md.
"""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
from contextvars import Context
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import time

from aiohttp import ClientSession, ClientTimeout, web

from database import db
from services import (
    event_calendar, event_cohosts, event_languages, progression_member_ui, progression_ranks, streamer_area, website_achievements,
    website_deals, website_games, website_leaderboard, website_news, website_past_events, website_pulse,
)

log = logging.getLogger(__name__)
CACHE_SECONDS = 30
SIGN_IN_SECONDS = 60
DISCORD_IDENTITY_URL = "https://discord.com/api/v10/oauth2/@me"
SIGN_IN_HEADER = "X-Discord-Access-Token"


class Refused(Exception):
    """A request the member can understand and repeat."""

    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _event(guild, item):
    return {
        "title": item.title,
        "game": item.game or None,
        "languages": list(item.languages),
        "startsAt": _iso(item.start_at),
        "players": item.registered,
        "capacity": item.capacity or None,
        "recurring": item.recurring,
        "official": item.official,
        "streamer": event_calendar.is_streamer_session(guild, item),
    }


async def events(runtime, guild):
    """Public sessions of the next days. ``available`` is false while events are off."""
    snapshot = await event_calendar.read_snapshot(runtime, guild)
    items = [] if snapshot is None else [event_languages.attach(guild.id, item) for item in event_calendar.sessions(snapshot)]
    return {"available": snapshot is not None, "days": event_calendar.DAYS,
            "events": [{**_event(guild, item), "minutes": item.minutes, "repeat": item.repeat} for item in items]}


async def past_events(runtime, guild):
    """Public sessions that took place in the last weeks, newest first, never names."""
    items = website_past_events.sessions(guild.id)
    return {"available": items is not None, "days": website_past_events.DAYS,
            "events": [_event(guild, item) for item in items or ()]}


def _tags(raw):
    try:
        tags = json.loads(raw or "[]")
    except ValueError:
        return []
    return [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else []


async def games(runtime, guild):
    """The games members can currently choose, by name; numbers only for games with enough players."""
    numbers = website_games.details(guild)
    return {"games": [{"name": row["name"], "tags": _tags(row["tags_json"]), **numbers.get(row["name"], {})}
                      for row in db.get_selector_games()]}


async def streamers(runtime, guild):
    """Only streamer cards whose streamers agreed to appear on the public website, with their next public events."""
    try:
        snapshot = await event_calendar.read_snapshot(runtime, guild)
        hosted = [] if snapshot is None else [
            (event_cohosts.ordered(item.owner_id, event_cohosts.get(guild.id, item.event_id)),
             {"title": item.title, "startsAt": _iso(item.start_at)}) for item in event_calendar.sessions(snapshot)]
    except Exception:  # The cards do not depend on the Event Manager.
        log.warning("Events of streamers unavailable guild=%s", guild.id, exc_info=True)
        hosted = []
    return {"streamers": streamer_area.website_streamers(guild, hosted)}


async def achievements(runtime, guild):
    """Hidden achievements found so far and how many percent of the members have them, never who or how."""
    return await website_achievements.read(runtime, guild)


async def news(runtime, guild):
    """Announcements the owner sent through the bot, without the staff-only technical part."""
    return {"news": await website_news.read(guild)}


async def pulse(runtime, guild):
    """Community totals of the last days, never names."""
    return await website_pulse.read(runtime, guild)


async def deals(runtime, guild):
    """Deals staff posted with /deals that are still running."""
    return website_deals.read(guild)


ROUTES = {"/public/v1/achievements": achievements, "/public/v1/events": events, "/public/v1/games": games,
          "/public/v1/streamers": streamers, "/public/v1/news": news, "/public/v1/deals": deals,
          "/public/v1/pulse": pulse, "/public/v1/past-events": past_events}


def _error(status, code, message):
    return web.json_response({"code": code, "message": message}, status=status)


@web.middleware
async def _authenticate(request, handler):
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    # Bytes: compare_digest rejects non-ASCII text with an exception.
    if scheme != "Bearer" or not hmac.compare_digest(
            token.encode("utf-8", "surrogateescape"), request.app["secret"].encode()):
        return _error(401, "unauthorized", "Website authentication failed.")
    return await handler(request)


async def _in_guild(bot, guild_id, read):
    """Run ``read(guild)`` bound to the one configured guild."""
    routes = getattr(bot, "guild_routes", None)
    if routes is not None and not routes.accepting:
        raise LookupError("Guild routing is not ready.")
    with routes.scope(guild_id) if routes is not None else nullcontext():
        guild = bot.get_guild(guild_id)
        if guild is None:
            raise LookupError("Guild is not available.")
        return await read(guild)


def _unavailable(request):
    log.warning("Public API read failed path=%s", request.path, exc_info=True)
    return _error(503, "unavailable", "GamerHQ data is temporarily unavailable.")


class _Reader:
    """Caches each answer briefly, so website traffic never multiplies bot work."""

    def __init__(self, bot, runtime, guild_id, source):
        self.bot, self.runtime, self.guild_id, self.source = bot, runtime, guild_id, source
        self.lock, self.value, self.expires = asyncio.Lock(), None, 0.0

    async def __call__(self, request):
        async with self.lock:
            if time.monotonic() >= self.expires:
                try:
                    self.value = await _in_guild(
                        self.bot, self.guild_id, lambda guild: self.source(self.runtime, guild))
                except Exception:
                    return _unavailable(request)
                self.expires = time.monotonic() + CACHE_SECONDS
            return web.json_response(self.value)


async def verified_user_id(token, client_id):
    """The Discord user who signed in to our website, or None.

    Discord itself vouches for the token. The application check refuses tokens that
    a member gave to some other website.
    """
    if not token or not token.isascii() or not token.isprintable() or len(token) > 200:
        return None
    async with ClientSession(timeout=ClientTimeout(total=5)) as session:
        async with session.get(DISCORD_IDENTITY_URL, headers={"Authorization": f"Bearer {token}"},
                               allow_redirects=False) as response:
            if response.status == 401:
                return None
            response.raise_for_status()
            if response.status != 200:
                raise ValueError("Unexpected Discord answer.")
            body = await response.json()
    if str(body["application"]["id"]) != client_id or "user" not in body:
        return None
    return int(body["user"]["id"])


class SignIns:
    """Remembers a confirmed sign-in briefly, so one page view asks Discord once.

    Only confirmed sign-ins are kept, by a hash of the token. Requests that arrive
    together share one question to Discord.
    """

    def __init__(self, client_id):
        self.client_id, self.known, self.asking = client_id, {}, {}

    async def user_id(self, token, *, fresh=False):
        """The member of this token, or None. ``fresh`` always asks Discord."""
        key = hashlib.sha256(token.encode("utf-8", "surrogateescape")).digest()
        if fresh:
            return await self._ask(key, token)
        user_id, expires = self.known.get(key, (None, 0.0))
        if time.monotonic() < expires:
            return user_id
        task = self.asking.get(key)
        if task is None:
            task = self.asking[key] = asyncio.create_task(self._ask(key, token))
            task.add_done_callback(lambda _: self.asking.pop(key, None))
        # One visitor who leaves must not cancel the answer for the others.
        return await asyncio.shield(task)

    async def _ask(self, key, token):
        user_id = await verified_user_id(token, self.client_id)
        now = time.monotonic()
        self.known = {other: entry for other, entry in self.known.items() if entry[1] > now and other != key}
        if user_id is not None:
            self.known[key] = (user_id, now + SIGN_IN_SECONDS)
        return user_id


def _rank(rank):
    return None if rank is None else {"name": rank.name, "level": rank.level}


async def require_progression(bot, runtime, guild):
    if not progression_member_ui.supports_member_progression(bot):
        raise LookupError("Progression is unavailable.")
    state = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (state.installed and state.enabled and state.running):
        raise LookupError("Progression is not enabled.")


async def progress(bot, runtime, guild, user_id):
    """The signed-in member's own numbers, the same as My Progression in Discord."""
    member = guild.get_member(user_id)
    if member is None or member.bot:
        return {"member": False}
    await require_progression(bot, runtime, guild)
    status = await runtime.call_management(
        guild_id=guild.id, skill_id="progression", contract_id=progression_member_ui.STATUS,
        actor_id=member.id, payload={})
    level = int(status["level"])
    current, upcoming = progression_ranks.rank_for_level(
        await progression_ranks.load_ladder(runtime, guild.id), level)
    labels = progression_member_ui.SOURCE_LABELS
    sources = {}
    for key, xp in dict(status.get("sourceXp") or {}).items():
        label = labels.get(key, labels["other"])
        sources[label] = sources.get(label, 0) + int(xp)
    return {
        "member": True,
        "level": level,
        "totalXp": int(status["totalXp"]),
        "levelXp": int(status["currentLevelXp"]),
        "levelXpNeeded": int(status["xpToNextLevel"]) or None,
        "rank": _rank(current),
        "nextRank": _rank(upcoming),
        "sources": [{"label": label, "xp": xp} for label, xp in
                    sorted(sources.items(), key=lambda item: (-item[1], item[0])) if xp > 0],
        "achievements": [{"name": str(item["name"]), "times": int(item["occurrences"])}
                         for item in status.get("achievementDetails") or ()],
    }


def _member_reader(bot, runtime, guild_id, sign_ins):
    async def me(request):
        try:
            user_id = await sign_ins.user_id(request.headers.get(SIGN_IN_HEADER, ""))
            if user_id is None:
                return _error(403, "sign_in_required", "Sign in with Discord again.")
            body = await _in_guild(bot, guild_id, lambda guild: progress(bot, runtime, guild, user_id))
        except Exception:
            return _unavailable(request)
        return web.json_response(body, headers={"Cache-Control": "no-store"})
    return me


def create_public_api_app(*, bot, skill_runtime, guild_id, secret, client_id="", member_writes=False):
    if len(secret) < 32:
        raise ValueError("The public API secret must be at least 32 characters.")
    app = web.Application(middlewares=[_authenticate], client_max_size=16_384)
    app["secret"] = secret
    board = website_leaderboard.Leaderboard(skill_runtime)
    for path, source in {**ROUTES, "/public/v1/leaderboard": board.public}.items():
        app.router.add_get(path, _Reader(bot, skill_runtime, guild_id, source))
    if client_id:
        sign_ins = SignIns(client_id)
        app.router.add_get("/public/v1/me", _member_reader(bot, skill_runtime, guild_id, sign_ins))
        if member_writes:
            from hosts.gamerhq import member_api, open_applications
            member_api.add_routes(app, bot=bot, guild_id=guild_id, sign_ins=sign_ins, leaderboard=board)
            open_applications.add_routes(app, bot=bot, guild_id=guild_id, sign_ins=sign_ins)
    return app


class GamerHQPublicApiServer:
    def __init__(self, *, bot, skill_runtime, guild_id, secret, client_id="", member_writes=False,
                 host="127.0.0.1", port=8081):
        self.host, self.port, self._runner = host, port, None
        self.app = create_public_api_app(
            bot=bot, skill_runtime=skill_runtime, guild_id=guild_id, secret=secret, client_id=client_id,
            member_writes=member_writes)

    async def start(self):
        if self._runner is None:
            # Requests bind their own guild; never inherit setup_hook's scope.
            await asyncio.create_task(self._listen(), context=Context())

    async def _listen(self):
        runner = web.AppRunner(self.app, access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, host=self.host, port=self.port).start()
        except Exception:
            await runner.cleanup()
            raise
        self._runner = runner

    async def close(self):
        runner, self._runner = self._runner, None
        if runner is not None:
            await runner.cleanup()
