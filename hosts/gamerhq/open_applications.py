"""Applications from website visitors who are not on the server.

The visitor needs no sign-in, so the website secret is enough here and the website has to
limit requests per visitor. The bot adds a server-wide limit. See docs/public-api.md.
"""
from __future__ import annotations

import logging

import discord
from aiohttp import web

from hosts.gamerhq import member_api, member_requests, public_api
from hosts.gamerhq.public_api import Refused
from services import streamer_join, ticket_service as tickets, website_applications as website
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
PATH = "/public/v1/applications"
FIELDS = {"position", "motivation", "contribution", "email"}


def _parse(body):
    """The answers under the same limits as a member's application, plus the e-mail address."""
    if not isinstance(body, dict) or set(body) != FIELDS or not isinstance(body["email"], str | None):
        raise member_requests._invalid()
    answers = {name: body[name] for name in FIELDS - {"email"}}
    _, values = member_requests._fields({"kind": "application", "fields": answers})
    return values, (body["email"] or "").strip()


def add_routes(app, *, bot, guild_id, sign_ins):
    async def _name(user_id):
        try:
            return (await bot.fetch_user(user_id)).name
        except (discord.HTTPException, TimeoutError):
            return None  # The ID is enough to find the account.

    def on(guild):
        if not website.enabled(guild):
            raise Refused(404, "off", "Applications without membership are off.")

    async def read(request):
        async def run(guild):
            on(guild)
            return {"applications": member_requests.open_positions(guild),
                    "streamer": {"open": streamer_join.is_open(guild)}}
        return await run_safely(request, run)

    async def send(request):
        async def run(guild):
            on(guild)
            values, email = _parse(await member_api._json(request))
            token = request.headers.get(public_api.SIGN_IN_HEADER, "")
            user_id = await sign_ins.user_id(token, fresh=True) if token else None
            if token and user_id is None:
                raise Refused(403, "sign_in_required", "Sign in with Discord again.")
            if not website.valid_email(email) if email else user_id is None:
                raise Refused(400, "contact_missing", "Enter an e-mail address or sign in with Discord.")
            kind = values["position"]
            if kind not in tickets.TEAM_APPLICATIONS or not tickets.recruitment_enabled(guild, kind):
                raise Refused(409, "closed", "This position is not open right now.")
            try:
                await website.submit(guild, kind, values["motivation"], values["contribution"], email=email or None,
                                     user_id=user_id, user_name=await _name(user_id) if user_id else None)
            except website.TooMany:
                raise Refused(429, "too_many", "Too many applications. Try again tomorrow.") from None
            except ServerMessageError as error:
                log.warning("Website application needs staff setup detail=%s", str(error)[:200])
                raise Refused(409, "not_ready", "The team has to set this up first.") from None
            except ValueError:
                raise member_requests._invalid() from None
            return {"saved": True}
        return await run_safely(request, run)

    async def run_safely(request, run):
        try:
            answer = await public_api._in_guild(bot, guild_id, run)
        except Refused as refused:
            return public_api._error(refused.status, refused.code, refused.message)
        except Exception as error:
            # No traceback: nothing the visitor typed may reach the bot log.
            log.warning("Website application failed (%s)", type(error).__name__)
            return public_api._error(503, "unavailable", "GamerHQ data is temporarily unavailable.")
        return web.json_response(answer, headers={"Cache-Control": "no-store"})

    app.router.add_get(PATH, read)
    app.router.add_put(PATH, send)
