"""Members who look for players, shown in the channel of their game.

Owner 2026-12-30: a card that pings the game role at most once an hour per channel and
disappears when the search ends. Only searches the member started after the website said so
(``discord`` in ``looking_now``), or that they started with ``/looking-for`` (owner 2027-01-01).
Games without their own role share one card in #gaming-chat, with a link to Steam and a ping of
the role "Other Games".

At most one post per game channel lists everyone who is looking. It is edited in place; a
new member moves it to the bottom at most every ``GAP`` seconds, and one member causes at
most ``MEMBER_POSTS`` new posts an hour, so nobody can fill channels by switching.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict

import discord

import config
from database import db
from services import looking_now, steam_games

log = logging.getLogger(__name__)
GAP = 15 * 60
PING_GAP = 3600
MEMBER_POSTS = 3
SHOWN = 15
OTHER = "other"  # key of the shared card
_locks = defaultdict(asyncio.Lock)
_caused = {}  # (guild, member) -> times of new posts; empty after a restart is fine


def _key(guild_id):
    return f"looking_posts:{guild_id}"


def load(guild_id):
    """{game ID: {channel, message or None, posted, pinged, shown: [[member ID, end time, text], …], named}}.

    ``named`` counts the people in the post: Delete Member Data takes one out of ``shown`` only,
    and the difference updates the post.
    """
    return json.loads(db.get_setting(_key(guild_id)) or "{}")


def _save(guild_id, state):
    db.set_setting(_key(guild_id), json.dumps(state))


def shows(guild, game_id, member_id):
    """Whether the card in the game's channel names this member right now."""
    entry = load(guild.id).get(str(game_id)) or {}
    return bool(entry.get("message")) and any(row[0] == member_id for row in entry["shown"])


def other_games(guild):
    """The shared card, shaped like a game: #gaming-chat and the hand-made role "Other Games"."""
    from services.community_structure_service import core_channel
    from services.role_dividers import other_games_role
    try:
        found = core_channel(guild, "gaming-chat")
    except Exception:  # conflicting identities: never guess a destination
        found = None
    role = other_games_role(guild)
    return {"name": "more games", "channel_id": found.id if found else None, "role_id": role.id if role else 0}


def place(guild, game_id):
    """(key of the card, game) for a search; the game is None if it is no longer in the library."""
    if str(game_id).startswith("steam:"):
        return OTHER, other_games(guild)
    return str(game_id), next((game for game in db.get_selector_games() if str(game["id"]) == str(game_id)), None)


def channel(guild, game):
    """The game's channel if the bot can post there."""
    found = guild.get_channel(int(game["channel_id"])) if game.get("channel_id") else None
    if not isinstance(found, discord.TextChannel) or guild.me is None:
        return None
    rights = found.permissions_for(guild.me)
    return found if rights.view_channel and rights.send_messages and rights.embed_links else None


def can_ping(target, role):
    """Discord notifies nobody if the role is not open for mentions and the bot has no right to mention all."""
    return bool(role is not None and (role.mentionable or target.permissions_for(target.guild.me).mention_everyone))


def unpingable(guild):
    """Names of games with a usable channel whose role the bot cannot ping."""
    return [game["name"] for game in db.get_selector_games() if (target := channel(guild, game))
            and not can_ping(target, guild.get_role(int(game["role_id"])))]


def wanted(guild):
    """{key: [[member ID, end time, text], …]}; members need the game and must not be timed out."""
    roles = {game["id"]: int(game["role_id"]) for game in db.get_selector_games()}
    found = {}
    for member_id, entry in looking_now.entries(guild, discord_only=True).items():
        member, game_id = guild.get_member(member_id), entry["game"]
        steam = str(game_id).startswith("steam:")
        if (steam or roles.get(game_id) in {role.id for role in member.roles}) and not member.is_timed_out():
            title = f"**[{_plain(entry['name'])}]({steam_games.link(game_id[6:])})**" if steam else ""
            text = " · ".join(filter(None, (title, _plain(entry.get("note", "")))))
            found.setdefault(OTHER if steam else str(game_id), []).append([member_id, entry["until"], text])
    return {key: sorted(people) for key, people in found.items()}


def _plain(text):
    """Text of others without formatting; brackets would end the link."""
    return discord.utils.escape_markdown(text.replace("[", "(").replace("]", ")"))


def card(game, people):
    lines = []
    for member_id, until, text in people[:SHOWN]:
        line = f"• <@{member_id}> until <t:{until}:t>" + (f" · {text}" if text else "")
        if sum(map(len, lines)) + len(line) > 3800:  # Discord: 4096 characters
            break
        lines.append(line)
    if len(people) > len(lines):
        lines.append(f"… and {len(people) - len(lines)} more")
    return discord.Embed(
        title=f"🎮 Looking for players: {discord.utils.escape_markdown(game['name'])}"[:256], colour=0x57F287,
        description="\n".join([*lines, "", "-# Open a name to send a message, or just answer here. Looking too? Use `/looking-for`."]))


def _view():
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Look for Players", url=f"{config.GAMERHQ_WEBSITE_URL}/me/members"))
    return view


def _recent(guild_id, member_id, now):
    times = [at for at in _caused.pop((guild_id, member_id), ()) if at > now - 3600]
    if times:
        _caused[guild_id, member_id] = times
    return times


async def _delete(guild, entry):
    """True once the post is certainly gone; otherwise the next pass tries again."""
    target = guild.get_channel(entry["channel"])
    if not entry["message"] or target is None:
        return True
    try:
        await target.get_partial_message(entry["message"]).delete()
    except discord.NotFound:
        return True
    except discord.HTTPException as error:
        log.warning("Search post not deleted guild=%s status=%s", guild.id, error.status)
        return False
    return True


async def _sync_game(guild, state, key, game, people, now, ping):
    entry = state.get(key)
    target = channel(guild, game) if game else None
    if entry and entry["message"] and (not people or target is None or target.id != entry["channel"]):
        if not await _delete(guild, entry):
            return
        entry.update(message=None, shown=[])
        _save(guild.id, state)
    if not people or target is None:
        if entry:
            entry["shown"] = []
            if now - entry["posted"] >= GAP and now - entry["pinged"] >= PING_GAP:
                del state[key]
            _save(guild.id, state)
        return
    known = {row[0] for row in entry["shown"]} if entry else set()
    # Over the limit: not named until older posts of this member are an hour old.
    people = [row for row in people if row[0] in known or len(_recent(guild.id, row[0], now)) < MEMBER_POSTS]
    if not people or (entry and entry["shown"] == people and entry["named"] == len(people)):
        return
    new = [row[0] for row in people if row[0] not in known]
    if entry and (now - entry["posted"] < GAP or not new):
        if entry["message"]:
            try:
                await target.get_partial_message(entry["message"]).edit(embed=card(game, people))
            except discord.NotFound:
                entry["message"] = None  # removed by staff: only somebody new brings a post back
            entry.update(shown=people, named=len(people))
            _save(guild.id, state)
        return
    if entry and not await _delete(guild, entry):
        return
    # Saved first, so a failed send waits for the gap instead of repeating every minute.
    role, pinged = guild.get_role(int(game["role_id"])), entry["pinged"] if entry else 0
    ping = ping and now - pinged >= PING_GAP and can_ping(target, role)
    entry = state[key] = {"channel": target.id, "message": None, "posted": int(now),
                          "pinged": int(now) if ping else pinged, "shown": [], "named": 0}
    _save(guild.id, state)
    message = await target.send(
        content=f"{role.mention} Who wants to play?" if ping else None, embed=card(game, people), view=_view(),
        silent=not ping, allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=[role] if ping else False))
    entry.update(message=message.id, shown=people, named=len(people))
    _save(guild.id, state)
    for member_id in new:
        _caused.setdefault((guild.id, member_id), []).append(now)


async def sync(guild, *, ping=True):
    """Bring all posts in line with the running searches; ``ping`` is off only in the Self-Test."""
    if guild.unavailable:
        return
    async with _locks[guild.id]:
        state, people = load(guild.id), wanted(guild)
        if not state and not people:
            return
        games = {str(game["id"]): game for game in db.get_selector_games()}
        if OTHER in state or OTHER in people:
            games[OTHER] = other_games(guild)
        for key in sorted({*state, *people}):
            try:
                await _sync_game(guild, state, key, games.get(key), people.get(key, []),
                                 time.time(), ping)
            except discord.HTTPException as error:
                log.warning("Search post failed guild=%s game=%s status=%s", guild.id, key, error.status)
