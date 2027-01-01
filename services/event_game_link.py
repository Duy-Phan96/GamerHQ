"""Host-only link from an event to a game of the library (owner wish 2026-12-20).

The event team picks the game role in Title & Details. The public event card
then also appears as a copy in that game's channel, with a link to the real
card (where Join, Details and Join Voice work). One copy per event; it follows
the next session and disappears when the public card is retired.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3

import discord

from database import db, tenants

log = logging.getLogger(__name__)


def key(guild_id, event_id):
    return f"event_game:{guild_id}:{event_id}"


def post_key(guild_id, event_id):
    return f"event_game_post:{guild_id}:{event_id}"


def game_for_role(role_id):
    """The active library game whose role this is, else None."""
    if not role_id:
        return None
    try:
        games = db.get_all_games(active_only=True)
    except sqlite3.Error:
        return None
    for game in games:
        if game.get("role_id") and int(game["role_id"]) == int(role_id):
            return game
    return None


# Choices for events without one library game (owner 2026-12-24). Plain text: no game role, no game channel.
# "Board Game Arena" (owner 2026-12-30): board game nights in the browser; the card links to its website.
GENERAL_CHOICES = ("Other Games", "Party & Chill", "Board Game Arena")


def _norm(value):
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _names(game):
    """Normalized name first, then the aliases."""
    try:
        aliases = json.loads(game.get("aliases_json") or "[]")
    except ValueError:
        aliases = []
    return [_norm(game["name"]), *(_norm(a) for a in aliases if isinstance(a, str))]


def exact_game(text, games):
    """The library game with exactly this name or alias; a name wins over an alias."""
    query = _norm(text)
    return next((game for game in games if query == _names(game)[0]),
                next((game for game in games if query and query in _names(game)), None))


def search_games(text, games):
    """The games whose name or alias contains the text; games of a series are aliases of one entry."""
    query = _norm(text)
    return [game for game in games if any(query in name for name in _names(game))] if query else []


def match_game(text):
    """The library game named by the event's Game text (name or alias), if unambiguous.

    Owner feedback 2026-12-20: Discord's role picker lists every role and only a few
    at a time, so the game is matched from the Game field instead.
    """
    query = _norm(text)
    if len(query) < 2:
        return None
    try:
        games = [g for g in db.get_all_games(active_only=True) if g.get("role_id")]
    except sqlite3.Error:
        return None  # no game library yet: the event simply has no game channel
    # A game's own name wins over the same text as an alias of another game (Path of Exile / Path of Exile 2).
    exact = [g for g in games if query == _names(g)[0]] or [g for g in games if query in _names(g)]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    partial = [g for g in games if len(query) >= 3 and any(query in n for n in _names(g))]
    return partial[0] if len(partial) == 1 else None


def get(guild_id, event_id):
    tenants.require_guild(guild_id)
    try:
        raw = db.get_setting(key(guild_id, event_id)) or ""
    except sqlite3.Error:
        return None
    return int(raw) if raw.isdecimal() else None


def set_role(guild_id, event_id, role_id):
    tenants.require_guild(guild_id)
    db.set_setting(key(guild_id, event_id), str(int(role_id)) if role_id else "")


def channel(guild, event_id):
    game = game_for_role(get(guild.id, event_id))
    found = guild.get_channel(int(game["channel_id"])) if game and game.get("channel_id") else None
    if not isinstance(found, discord.TextChannel) or guild.me is None:
        return None
    rights = found.permissions_for(guild.me)
    return found if rights.view_channel and rights.send_messages and rights.embed_links else None


def _state(guild_id, event_id):
    try:
        raw = db.get_setting(post_key(guild_id, event_id))
        return json.loads(raw) if raw else None
    except (sqlite3.Error, ValueError):
        return None


async def _delete(guild, state):
    try:
        old = guild.get_channel(int(state["channelId"]))
        if isinstance(old, discord.TextChannel):
            message = await old.fetch_message(int(state["messageId"]))
            if guild.me is not None and message.author.id == guild.me.id:
                await message.delete()
    except (discord.HTTPException, KeyError, TypeError, ValueError):
        pass


async def retire(guild, event_id):
    state = _state(guild.id, event_id)
    if state:
        await _delete(guild, state)
        db.set_setting(post_key(guild.id, event_id), "")


async def sync(guild, card, embed, card_url):
    """Post/refresh the copy in the game channel; never posts twice for one session."""
    target = channel(guild, card.event_id)
    state = _state(guild.id, card.event_id)
    if target is None:
        if state:
            await retire(guild, card.event_id)
        return
    if state and state.get("channelId") == target.id and state.get("startAt") == card.start_at \
            and state.get("messageId"):
        return
    if state:
        await _delete(guild, state)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open Event to Join", url=card_url))
    message = await target.send(content="📅 **New event for this game**", embed=embed, view=view,
                                allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(post_key(guild.id, card.event_id), json.dumps(
        {"channelId": target.id, "messageId": message.id, "startAt": card.start_at}))
