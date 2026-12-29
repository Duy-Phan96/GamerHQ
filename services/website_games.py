"""How many members play each game, for the public website: totals only, no names or IDs."""
from __future__ import annotations

from collections import Counter
from itertools import chain

from database import db
from services import role_service

MIN_PLAYERS = 8  # Smaller games show no numbers, so nobody can be recognised from them.
MIN_SHARED = 3
ALSO_PLAY = 5
PLATFORMS = "🖥️ Platform"


def _choices(guild, wanted):
    """What each member (no bots) chose: one list of keys per member, from the role of each key.

    Goes through the members once. ``role.members`` would go through all of them again
    for every role and keep the bot busy meanwhile.
    """
    keys = {}
    for key, role_id in wanted.items():
        keys.setdefault(int(role_id), []).append(key)
    return [[key for role in member.roles for key in keys.get(role.id, ())]
            for member in guild.members if not member.bot]


def _games():
    return {game["name"]: game["role_id"] for game in db.get_selector_games()}


def players(guild):
    """How many members (no bots) hold the role of each game that can be chosen today; games without any are missing."""
    return Counter(chain.from_iterable(_choices(guild, _games())))


def ranked(counts):
    """Highest number first, then by name."""
    return [{"name": name, "players": count} for name, count in
            sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))]


def _shared(counts, names):
    return ranked({name: counts[key] for key, name in names.items() if counts[key] >= MIN_SHARED})


def details(guild):
    """Numbers by game name; a game with fewer than ``MIN_PLAYERS`` players is left out."""
    games = _games()
    usable = role_service.preference_roles(guild)  # Without the platforms not set up on this server.
    # Keyed by option, so a game with the name of a platform stays apart.
    platforms = {option: option.label for option in role_service.ROLE_GROUPS[PLATFORMS] if option.key in usable}
    choices = _choices(guild, {**games, **{option: usable[option.key].id for option in platforms}})
    totals = Counter(chain.from_iterable(choices))
    shared = {name: Counter() for name in games if totals[name] >= MIN_PLAYERS}
    for chosen in choices:
        for name in chosen:
            if name in shared:
                shared[name].update(chosen)
    return {name: {
        "players": totals[name],
        "platforms": _shared(counts, platforms),
        "alsoPlay": _shared(counts, {other: other for other in games if other != name})[:ALSO_PLAY],
    } for name, counts in shared.items()}
