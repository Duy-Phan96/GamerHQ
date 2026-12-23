"""The weekly game night vote for signed-in members (services/game_vote.py). Counts only, no names."""
from __future__ import annotations

from database import db
from hosts.gamerhq.public_api import Refused, _iso
from services import game_vote


async def read(guild, member, _body):
    counts, own, last = game_vote.current(guild, member)
    games = db.get_selector_games()
    names = {game["id"]: game["name"] for game in games}
    winners = [names[game] for game in last["games"] if game in names] if last else []
    return {
        "endsAt": _iso(game_vote.ends_at()),
        "own": str(own) if own in names else None,
        "games": [{"id": str(game["id"]), "name": game["name"], "votes": counts[game["id"]]} for game in games],
        "last": {"games": winners, "votes": last["votes"]} if winners else None,
    }


async def save(guild, member, body):
    if not isinstance(body, dict) or set(body) != {"game"} or not isinstance(body["game"], (str, type(None))):
        raise Refused(400, "invalid", "This change is not valid.")
    game = None
    if body["game"] is not None:
        game = next((row["id"] for row in db.get_selector_games() if str(row["id"]) == body["game"]), None)
        if game is None:
            raise ValueError("This game is no longer selectable.")
    game_vote.vote(member, game)
