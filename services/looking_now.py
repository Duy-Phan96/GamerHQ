"""Members who are looking for players right now, for a few hours at most.

Set by the member on the website (owner 2026-12-23) or with ``/looking-for`` (owner 2027-01-01). Entries hold the member's join time, so
they end when the member leaves, and an end time, so nobody stays listed by accident.
``discord`` is only set when the website told the member that the search also appears in the
game's channel (``services/looking_posts.py``). A game without its own role is ``steam:<app ID>``
and has its ``name`` in the entry; ``note`` is an optional short text of the member.
"""
from __future__ import annotations

import json
import time

from database import db

HOURS = (1, 2, 4)


def _key(guild_id):
    return f"looking_now:{guild_id}"


def _load(guild_id):
    now = time.time()
    stored = json.loads(db.get_setting(_key(guild_id)) or "{}")
    return {member_id: entry for member_id, entry in stored.items() if entry["until"] > now}


def start(member, game_id, hours, *, discord=False, note="", name=""):
    if hours not in HOURS:
        raise ValueError("Unsupported duration.")
    stored = _load(member.guild.id)
    stored[str(member.id)] = {"game": game_id, "until": int(time.time()) + hours * 3600,
                               "joined": int(member.joined_at.timestamp()), "discord": discord}
    stored[str(member.id)].update({key: text for key, text in (("note", note), ("name", name)) if text})
    db.set_setting(_key(member.guild.id), json.dumps(stored))


def stop(guild_id, member_id):
    stored = _load(guild_id)
    if stored.pop(str(member_id), None) is not None:
        db.set_setting(_key(guild_id), json.dumps(stored))


def entries(guild, *, discord_only=False):
    """{member ID: entry} of everyone who is looking now."""
    found = {}
    for member_id, entry in _load(guild.id).items():
        if discord_only and not entry.get("discord"):
            continue
        member = guild.get_member(int(member_id))
        if member is not None and member.joined_at and int(member.joined_at.timestamp()) == entry["joined"]:
            found[member.id] = entry
    return found


def current(guild, *, discord_only=False):
    """{member ID: (game ID, end time)} of everyone who is looking now."""
    return {who: (entry["game"], entry["until"]) for who, entry in entries(guild, discord_only=discord_only).items()}
