"""Read-only data for the public GamerHQ website.

This is a separate listener from the Host Web API on purpose: that one is an
administrative surface with write routes. This one serves a single guild, only
GET, and only fields that every visitor of the website may see. It never returns
member names, member IDs or Discord resource IDs. See docs/public-api.md.
"""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
from contextvars import Context
from datetime import datetime, timezone
import hmac
import json
import logging
import time

from aiohttp import web

from database import db
from services import event_calendar

log = logging.getLogger(__name__)
CACHE_SECONDS = 30


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat().replace("+00:00", "Z")


async def events(runtime, guild):
    """Public sessions of the next days. ``available`` is false while events are off."""
    snapshot = await event_calendar.read_snapshot(runtime, guild)
    items = [] if snapshot is None else event_calendar.sessions(snapshot)
    return {
        "available": snapshot is not None,
        "days": event_calendar.DAYS,
        "events": [{
            "title": item.title,
            "game": item.game or None,
            "startsAt": _iso(item.start_at),
            "players": item.registered,
            "capacity": item.capacity or None,
            "recurring": item.recurring,
            "official": item.official,
            "streamer": event_calendar.is_streamer_session(guild, item),
        } for item in items],
    }


def _tags(raw):
    try:
        tags = json.loads(raw or "[]")
    except ValueError:
        return []
    return [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else []


async def games(runtime, guild):
    """The games members can currently choose, by name."""
    return {"games": [{"name": row["name"], "tags": _tags(row["tags_json"])}
                      for row in db.get_selector_games()]}


ROUTES = {"/public/v1/events": events, "/public/v1/games": games}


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


class _Reader:
    """Caches each answer briefly, so website traffic never multiplies bot work."""

    def __init__(self, bot, runtime, guild_id, source):
        self.bot, self.runtime, self.guild_id, self.source = bot, runtime, guild_id, source
        self.lock, self.value, self.expires = asyncio.Lock(), None, 0.0

    async def _read(self):
        routes = getattr(self.bot, "guild_routes", None)
        if routes is not None and not routes.accepting:
            raise LookupError("Guild routing is not ready.")
        with routes.scope(self.guild_id) if routes is not None else nullcontext():
            guild = self.bot.get_guild(self.guild_id)
            if guild is None:
                raise LookupError("Guild is not available.")
            return await self.source(self.runtime, guild)

    async def __call__(self, request):
        async with self.lock:
            if time.monotonic() >= self.expires:
                try:
                    self.value = await self._read()
                except Exception:
                    log.warning("Public API read failed path=%s", request.path, exc_info=True)
                    return _error(503, "unavailable", "GamerHQ data is temporarily unavailable.")
                self.expires = time.monotonic() + CACHE_SECONDS
            return web.json_response(self.value)


def create_public_api_app(*, bot, skill_runtime, guild_id, secret):
    if len(secret) < 32:
        raise ValueError("The public API secret must be at least 32 characters.")
    app = web.Application(middlewares=[_authenticate])
    app["secret"] = secret
    for path, source in ROUTES.items():
        app.router.add_get(path, _Reader(bot, skill_runtime, guild_id, source))
    return app


class GamerHQPublicApiServer:
    def __init__(self, *, bot, skill_runtime, guild_id, secret, host="127.0.0.1", port=8081):
        self.host, self.port, self._runner = host, port, None
        self.app = create_public_api_app(bot=bot, skill_runtime=skill_runtime, guild_id=guild_id, secret=secret)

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
