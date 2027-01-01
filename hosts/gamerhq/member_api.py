"""A signed-in member uses their profile, events, requests and member cards from the GamerHQ website.

Part of the public website listener, but off unless
``GAMERHQ_PUBLIC_API_MEMBER_WRITES`` is true. Every request carries the member's own
Discord sign-in. Discord confirms it for every change, and at most a minute earlier for
a read: the website secret alone changes nothing, and nobody can name another member. The
bot applies each change through the same services as the buttons in Discord. See
docs/public-api.md.
"""
from __future__ import annotations

import json
import logging
import time

import discord
from aiohttp import web

from database import db
from database import member_profiles as store
from hosts.gamerhq import (
    member_achievements, member_cards, member_events, member_hunt, member_invite, member_legends, member_progress, member_requests,
    member_streamer, public_api,
)
from hosts.gamerhq.public_api import Refused
from services import profile_directory_service as directory
from services import contact_switch, member_follows, member_messages, role_service, say_hi, website_consent
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
MAX_CHANGES = 250
WRITES_PER_MINUTE = 20
SETTLE_SECONDS = 10  # until Discord has surely told the bot about a change it just made
# Website name of each option group, and whether only one option can be chosen.
GROUPS = (
    ("platforms", "🖥️ Platform", False),
    ("hobbies", role_service.HOBBY_GROUP, False),
    ("notifications", "🔔 Notifications", False),
    ("content", "📰 Gaming Content", False),
    ("age", "Age group", True),
    ("gender", "Gender", True),
)
TEXTS = {"about": "about", "interests": "interests", "lookingFor": "looking_for"}


def _invalid():
    return Refused(400, "invalid", "This change is not valid.")


async def _member(guild, user_id, *, fresh):
    """The current member with their current roles, under Discord's own rules for buttons.

    Discord keeps the bot's member list up to date, which is enough for most reads.
    ``fresh`` asks Discord instead.
    """
    member = None if fresh else guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            raise Refused(403, "not_a_member", "Join our Discord first.") from None
    if member.bot:
        raise Refused(403, "not_a_member", "Join our Discord first.")
    if member.pending:
        raise Refused(403, "rules_first", "Accept the server rules in Discord first.")
    if member.is_timed_out():
        raise Refused(403, "timed_out", "You are timed out on the server. Try again later.")
    return member


def _chat_link(guild, member, game):
    """The game's own channel, if this member can open it."""
    channel = guild.get_channel(int(game["channel_id"])) if game["channel_id"] else None
    if channel is None or not channel.permissions_for(member).view_channel:
        return None
    return f"https://discord.com/channels/{guild.id}/{channel.id}"


async def read(guild, member, body):
    held = {role.id for role in member.roles}
    # Without the options that are not set up on this server: the member cannot choose them in Discord either.
    usable = role_service.preference_roles(guild)
    groups = [{"id": ident, "single": single, "options": [
        {"key": option.key, "label": option.label, "emoji": option.emoji, "selected": usable[option.key].id in held}
        for option in role_service.ROLE_GROUPS[group] if option.key in usable]} for ident, group, single in GROUPS]
    record = store.get(guild.id, member.id)
    if record is None or record["membership_epoch"] != directory.membership_epoch(member):
        record = dict.fromkeys(store.LIMITS, "")
    return {
        "name": member.display_name,
        "games": [{"id": str(game["id"]), "name": game["name"], "tags": public_api._tags(game["tags_json"]),
                   "selected": int(game["role_id"]) in held, "url": _chat_link(guild, member, game)} for game in db.get_selector_games()],
        "groups": groups,
        "texts": {name: {"value": record[column], "limit": store.LIMITS[column]}
                  for name, column in TEXTS.items()},
        "leaderboard": website_consent.given(website_consent.LEADERBOARD, member),
    }


def _changes(body):
    if not isinstance(body, dict) or set(body) != {"add", "remove"}:
        raise _invalid()
    add, remove = body["add"], body["remove"]
    if not all(isinstance(items, list) and all(isinstance(item, str) for item in items) for items in (add, remove)):
        raise _invalid()
    if len(add) + len(remove) > MAX_CHANGES or set(add) & set(remove):
        raise _invalid()
    return set(add), set(remove)


async def save_games(guild, member, body):
    add, remove = _changes(body)
    games = {str(game["id"]): game for game in db.get_selector_games()}
    if not add | remove <= games.keys():
        raise ValueError("A game is no longer selectable.")
    await role_service.set_game_selection(member, [
        (games[ident]["id"], int(games[ident]["role_id"]), ident in add, False) for ident in sorted(add | remove)])


async def save_options(guild, member, body):
    await role_service.set_preferences(member, *_changes(body))


async def _refresh_card(guild, member):
    try:
        await directory.sync_card(guild, member.id)
    except (ValueError, PermissionError, discord.HTTPException, ServerMessageError) as error:
        # The choice is saved; the regular card pass repeats this step.
        log.warning("Member card refresh pending after a website change (%s)", type(error).__name__)


async def save_texts(guild, member, body):
    if not isinstance(body, dict) or set(body) != set(TEXTS) or not all(isinstance(v, str) for v in body.values()):
        raise _invalid()
    values = {column: body[name].replace("\r\n", "\n") for name, column in TEXTS.items()}
    if any(len(value.encode("utf-16-le", "surrogatepass")) // 2 > store.LIMITS[column]
           for column, value in values.items()):
        raise Refused(400, "too_long", "This text is too long.")
    record = await directory.load_draft(guild, member.id)
    await directory.save_member_text(guild, member.id, record, values)
    await _refresh_card(guild, member)


async def save_leaderboard(guild, member, body):
    if not isinstance(body, dict) or set(body) != {"visible"} or not isinstance(body["visible"], bool):
        raise _invalid()
    website_consent.set_consent(website_consent.LEADERBOARD, member, body["visible"])


async def read_messages(guild, member, _body):
    """Only the switches this server offers: topics of the bot, then Follow for streamers."""
    switches = [{"key": key, "on": member_messages.wants(member, key)}
                for key in member_messages.TOPICS if member_messages.offered(guild.id, key)]
    if contact_switch.on_member_cards(guild.id):
        switches.append({"key": "say-hi", "on": say_hi.enabled(guild.id, member.id)})
    if contact_switch.followable(guild.id, member):
        switches.append({"key": "let-follow", "on": member_follows.allowed(guild.id, member.id)})
    return {"messages": switches}


async def save_message(guild, member, body):
    if (not isinstance(body, dict) or set(body) != {"key", "on"} or not isinstance(body["key"], str)
            or not isinstance(body["on"], bool)):
        raise _invalid()
    key, on = body["key"], body["on"]
    if key not in (*member_messages.TOPICS, "say-hi", "let-follow"):
        raise _invalid()
    if not any(item["key"] == key for item in (await read_messages(guild, member, None))["messages"]):
        raise ValueError("This switch is not offered on the server.")
    if key == "say-hi":
        say_hi.set_enabled(guild.id, member.id, on)
    elif key == "let-follow":
        if on != member_follows.allowed(guild.id, member.id):
            member_follows.set_allowed(guild.id, member.id, on)
            await _refresh_card(guild, member)  # shows or removes Follow on the card
    else:
        member_messages.choose(member, key, on)


WRITES = {"games": save_games, "options": save_options, "texts": save_texts, "leaderboard": save_leaderboard,
          "messages": save_message}


class _Limit:
    """At most WRITES_PER_MINUTE changes per member, so a script cannot flood Discord."""

    def __init__(self):
        self.window, self.counts = 0, {}

    def take(self, user_id):
        window = int(time.monotonic() // 60)
        if window != self.window:
            self.window, self.counts = window, {}
        self.counts[user_id] = self.counts.get(user_id, 0) + 1
        if self.counts[user_id] > WRITES_PER_MINUTE:
            raise Refused(429, "too_many", "Too many changes. Wait a minute.")


class _Changed:
    """Members who just changed something: the bot's member list may not show it yet."""

    def __init__(self):
        self.until = {}

    def mark(self, user_id):
        now = time.monotonic()
        self.until = {other: until for other, until in self.until.items() if until > now}
        self.until[user_id] = now + SETTLE_SECONDS

    def recently(self, user_id):
        return time.monotonic() < self.until.get(user_id, 0.0)


async def _json(request):
    if request.content_type != "application/json":
        raise _invalid()
    try:
        return json.loads(await request.read())
    except (ValueError, RecursionError, web.HTTPRequestEntityTooLarge):
        raise _invalid() from None


def add_routes(app, *, bot, guild_id, sign_ins, leaderboard):
    limit, changed = _Limit(), _Changed()

    def route(action, *, write, query="page"):
        async def handle(request):
            try:
                user_id = await sign_ins.user_id(
                    request.headers.get(public_api.SIGN_IN_HEADER, ""), fresh=write)
                if user_id is None:
                    raise Refused(403, "sign_in_required", "Sign in with Discord again.")
                # What a read asks for: one card, one page of a list, one month or a search text.
                body = request.match_info.get("card") or request.query.get(query)
                if write:
                    limit.take(user_id)
                    body = await _json(request)

                async def run(guild):
                    member = await _member(guild, user_id, fresh=write or changed.recently(user_id))
                    if not write:
                        return await action(guild, member, body)
                    try:
                        return await action(guild, member, body)
                    finally:
                        changed.mark(user_id)  # A failed change can still have changed a part.
                answer = await public_api._in_guild(bot, guild_id, run)
            except Refused as refused:
                return public_api._error(refused.status, refused.code, refused.message)
            except ValueError as error:
                # Service messages name Discord menus and staff repairs; the website says it its own way.
                log.info("Website change refused path=%s (%s)", request.path, type(error).__name__)
                return public_api._error(409, "changed", "This choice changed in the meantime. Reload the page.")
            except Exception:
                return public_api._unavailable(request)
            return web.json_response(answer or {"saved": True}, headers={"Cache-Control": "no-store"})
        return handle

    app.router.add_get("/public/v1/me/profile", route(read, write=False))
    app.router.add_get("/public/v1/me/messages", route(read_messages, write=False))
    writes = dict(WRITES)
    for name, module in (("events", member_events), ("requests", member_requests)):
        read_action, changes = module.actions(bot)
        app.router.add_get(f"/public/v1/me/{name}", route(read_action, write=False))
        writes.update(changes)

    app.router.add_get("/public/v1/me/achievements", route(member_achievements.Collection(bot).read, write=False))

    async def dailies(guild, member, _body):
        return await member_progress.dailies(bot, guild, member)

    async def history(guild, member, page):
        return await member_progress.history(bot, guild, member, page)

    async def month(guild, member, wanted):
        return await member_progress.month(bot, guild, member, wanted)
    app.router.add_get("/public/v1/me/month", route(month, write=False, query="month"))
    app.router.add_get("/public/v1/me/dailies", route(dailies, write=False))
    app.router.add_get("/public/v1/me/xp-history", route(history, write=False))
    app.router.add_get("/public/v1/me/legends", route(member_legends.Legends(bot).read, write=False))
    app.router.add_get("/public/v1/me/leaderboard", route(leaderboard.read, write=False))
    app.router.add_get("/public/v1/me/streamer-card", route(member_streamer.read, write=False))
    hunt = member_hunt.Hunt(bot)
    app.router.add_get("/public/v1/me/hunt", route(hunt.read, write=False))
    writes["hunt-hit"] = hunt.hit
    cards = member_cards.Cards(bot)
    app.router.add_get("/public/v1/me/members", route(cards.read, write=False))
    app.router.add_get(r"/public/v1/me/members/{card:\d+}", route(cards.read_one, write=False))
    app.router.add_get("/public/v1/me/steam-games", route(cards.steam, write=False, query="search"))
    writes.update(card=cards.save, looking=cards.look)
    writes["looking-alerts"] = cards.alerts
    app.router.add_get("/public/v1/me/invite", route(member_invite.read, write=False))
    writes["invite"] = member_invite.save
    writes.update({"streamer-card": member_streamer.save, "streamer-card-visible": member_streamer.show})
    for name, action in writes.items():
        app.router.add_put(f"/public/v1/me/{name}", route(action, write=True))
