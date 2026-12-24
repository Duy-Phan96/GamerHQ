"""Members' own consent to appear on the public website, one choice per kind.

Consent for the internet is separate from what is visible inside Discord. It is
stored with the member's join time, so leaving the server ends it for good.
"""
from __future__ import annotations

import json

import config
from database import db

LEADERBOARD = "leaderboard"
STREAMER = "streamer"
ACHIEVEMENTS = "achievements"  # Name next to a discovered hidden achievement; anonymous without it.
CARD_HIDDEN = "card-hidden"  # The reverse: signed-in members see a card unless its member hides it.
KINDS = (LEADERBOARD, STREAMER, ACHIEVEMENTS, CARD_HIDDEN)


def offered(guild):
    """Members are asked only where the website can really show them."""
    return config.GAMERHQ_PUBLIC_API_ENABLED and guild.id == config.GUILD_ID


def _key(kind, guild_id):
    if kind not in KINDS:
        raise ValueError(f"Unknown website consent: {kind}")
    return f"website_consent:{kind}:{guild_id}"


def _load(kind, guild_id):
    return json.loads(db.get_setting(_key(kind, guild_id)) or "{}")


def _save(kind, guild_id, entries):
    db.set_setting(_key(kind, guild_id), json.dumps(entries))


def _joined(member):
    return int(member.joined_at.timestamp()) if member.joined_at else None


def given(kind, member):
    joined = _joined(member)
    return joined is not None and _load(kind, member.guild.id).get(str(member.id)) == joined


def set_consent(kind, member, visible):
    joined = _joined(member)
    if visible and joined is None:
        raise ValueError("Your membership could not be checked. Try again later.")
    entries = _load(kind, member.guild.id)
    if visible:
        entries[str(member.id)] = joined
    else:
        entries.pop(str(member.id), None)
    _save(kind, member.guild.id, entries)


def forget(guild_id, member_id):
    """The member left: delete every consent."""
    for kind in KINDS:
        entries = _load(kind, guild_id)
        if entries.pop(str(member_id), None) is not None:
            _save(kind, guild_id, entries)


def members(kind, guild):
    """Current members with this choice."""
    found = ((guild.get_member(int(member_id)), joined) for member_id, joined in _load(kind, guild.id).items())
    return [member for member, joined in found
            if member is not None and not member.bot and _joined(member) == joined]
