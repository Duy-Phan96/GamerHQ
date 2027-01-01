"""Members who look for players on the website, shown in the channel of their game.

Owner 2026-12-30: a card that pings the game role at most once an hour per channel and
disappears when the search ends. Only searches the member started after the website said so
(``discord`` in ``looking_now``).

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
from services import looking_now

log = logging.getLogger(__name__)
GAP = 15 * 60
PING_GAP = 3600
MEMBER_POSTS = 3
SHOWN = 15
_locks = defaultdict(asyncio.Lock)
_caused = {}  # (guild, member) -> times of new posts; empty after a restart is fine


def _key(guild_id):
    return f"looking_posts:{guild_id}"


def load(guild_id):
    """{game ID: {channel, message or None, posted, pinged, shown: [[member ID, end time], …], named}}.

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
    """{game ID: [[member ID, end time], …]}; members need the game and must not be timed out."""
    roles = {game["id"]: int(game["role_id"]) for game in db.get_selector_games()}
    found = {}
    for member_id, (game_id, until) in looking_now.current(guild, discord_only=True).items():
        member = guild.get_member(member_id)
        if roles.get(game_id) in {role.id for role in member.roles} and not member.is_timed_out():
            found.setdefault(game_id, []).append([member_id, until])
    return {game_id: sorted(people) for game_id, people in found.items()}


def card(game, people):
    lines = [f"• <@{member_id}> until <t:{until}:t>" for member_id, until in people[:SHOWN]]
    if len(people) > SHOWN:
        lines.append(f"… and {len(people) - SHOWN} more")
    return discord.Embed(
        title=f"🎮 Looking for players: {discord.utils.escape_markdown(game['name'])}"[:256], colour=0x57F287,
        description="\n".join([*lines, "", "-# Open a name to send a message, or just answer here."]))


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
    known = {member_id for member_id, _ in entry["shown"]} if entry else set()
    # Over the limit: not named until older posts of this member are an hour old.
    people = [row for row in people if row[0] in known or len(_recent(guild.id, row[0], now)) < MEMBER_POSTS]
    if not people or (entry and entry["shown"] == people and entry["named"] == len(people)):
        return
    new = [member_id for member_id, _ in people if member_id not in known]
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
        games = {game["id"]: game for game in db.get_selector_games()}
        for game_id in sorted({*map(int, state), *people}):
            try:
                await _sync_game(guild, state, str(game_id), games.get(game_id), people.get(game_id, []),
                                 time.time(), ping)
            except discord.HTTPException as error:
                log.warning("Search post failed guild=%s game=%s status=%s", guild.id, game_id, error.status)
