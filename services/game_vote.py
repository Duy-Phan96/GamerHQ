"""Weekly vote: which game should the next game night be about?

One vote per member, Monday to Sunday in Berlin time. Only counts are ever shown. When the
week ends, the team gets the result once in the private staff-suggestions channel; events stay
in the hands of the event team (owner 2026-12-17), so nothing is created automatically.
Members vote in #discussions (services/game_vote_post.py).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, time as clock, timedelta
import json
import time

import discord

from database import db
from services.progression_fun import LOCAL_TZ


def _key(guild_id):
    return f"game_vote:{guild_id}"


def _monday(now=None):
    today = datetime.fromtimestamp(time.time() if now is None else now, LOCAL_TZ).date()
    return today - timedelta(days=today.weekday())


def ends_at():
    return int(datetime.combine(_monday() + timedelta(days=7), clock(), LOCAL_TZ).timestamp())


def _counts(guild, votes):
    """Votes per game of members who are still here."""
    found = Counter()
    for member_id, vote in votes.items():
        member = guild.get_member(int(member_id))
        if member is not None and member.joined_at and int(member.joined_at.timestamp()) == vote["joined"]:
            found[vote["game"]] += 1
    return found


def _state(guild):
    """This week's state. The first look in a new week turns the old votes into a result."""
    week = _monday().isoformat()
    state = json.loads(db.get_setting(_key(guild.id)) or "{}")
    if state.get("week") == week:
        return state
    counts = _counts(guild, state.get("votes", {}))
    best = max(counts.values(), default=0)
    state = {"week": week, "votes": {}, "reported": not best, "announced": not best,
             "last": {"games": sorted(game for game, votes in counts.items() if votes == best), "votes": best}
                     if best else None}
    _save(guild.id, state)
    return state


def _save(guild_id, state):
    db.set_setting(_key(guild_id), json.dumps(state))


def vote(member, game_id):
    """Set, change or (None) take back the member's vote."""
    state = _state(member.guild)
    state["votes"].pop(str(member.id), None)
    if game_id is not None:
        state["votes"][str(member.id)] = {"game": game_id, "joined": int(member.joined_at.timestamp())}
    _save(member.guild.id, state)


def forget(guild_id, member_id):
    state = json.loads(db.get_setting(_key(guild_id)) or "{}")
    if state.get("votes", {}).pop(str(member_id), None) is not None:
        _save(guild_id, state)


def counts(guild):
    return _counts(guild, _state(guild)["votes"])


def own(member):
    """The game this member voted for this week, or None."""
    found = _state(member.guild)["votes"].get(str(member.id))
    return found and found["game"]


def last(guild):
    """Last week's {"games", "votes"}, or None without votes."""
    return _state(guild)["last"]


def claim_announcement(guild):
    """True once per finished week, for the winner message in the vote post."""
    state = _state(guild)
    if state.get("announced", True):
        return False
    state["announced"] = True
    _save(guild.id, state)
    return True


async def report(guild):
    """Tell the team last week's result. At most once, also when Discord does not confirm it."""
    if not db.get_setting(_key(guild.id)):
        return False
    state = _state(guild)
    if state["reported"]:
        return False
    from cogs.suggestions import inbox
    channel = inbox(guild)
    state["reported"] = True
    _save(guild.id, state)
    names = {game["id"]: game["name"] for game in db.get_selector_games()}
    winners = [names[game] for game in state["last"]["games"] if game in names]
    if not winners:
        return False
    votes = state["last"]["votes"]
    await channel.send(
        "🗳️ **Game night vote**\n"
        f"Last week's winner: **{discord.utils.escape_markdown(', '.join(winners))}** "
        f"with {votes} {'vote' if votes == 1 else 'votes'}{' each' if len(winners) > 1 else ''}.\n"
        "Event Managers can now plan the event with **Create Event**.",
        allowed_mentions=discord.AllowedMentions.none())
    return True
