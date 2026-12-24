"""How many members play each game, for the public website: totals only, no names or IDs."""
from __future__ import annotations

from database import db
from services import role_service

MIN_PLAYERS = 8  # Smaller games show no numbers, so nobody can be recognised from them.
MIN_SHARED = 3
ALSO_PLAY = 5
PLATFORMS = "🖥️ Platform"


def _members(role):
    return {member.id for member in role.members if not member.bot} if role else set()


def players(guild):
    """Members (no bots) holding the role of each game that can be chosen today."""
    return {game["name"]: _members(guild.get_role(int(game["role_id"]))) for game in db.get_selector_games()}


def ranked(counts):
    """Highest number first, then by name."""
    return [{"name": name, "players": count} for name, count in
            sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))]


def _platforms(guild):
    found = {}
    for option in role_service.ROLE_GROUPS[PLATFORMS]:
        try:
            found[option.label] = _members(role_service.preference_role(guild, "base", option.key))
        except ValueError:
            continue  # Not set up on this server.
    return found


def _shared(group, others):
    counts = {name: len(group & members) for name, members in others.items()}
    return ranked({name: count for name, count in counts.items() if count >= MIN_SHARED})


def details(guild):
    """Numbers by game name; a game with fewer than ``MIN_PLAYERS`` players is left out."""
    games = players(guild)
    if all(len(members) < MIN_PLAYERS for members in games.values()):
        return {}
    platforms = _platforms(guild)
    return {name: {
        "players": len(members),
        "platforms": _shared(members, platforms),
        "alsoPlay": _shared(members, {other: held for other, held in games.items() if other != name})[:ALSO_PLAY],
    } for name, members in games.items() if len(members) >= MIN_PLAYERS}
