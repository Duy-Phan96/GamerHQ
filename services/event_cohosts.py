"""Host-only co-hosts for an event (owner wish 2026-12-20).

The Event Manager Skill keeps one owner per event. Co-hosts are a presentation
choice on top, like the fixed voice place: they are named with the owner on the
public card, in Details and in Announce Event, so members see who runs it
(for example a Meet & Greet with two hosts). Co-hosts get no extra rights.
Mentions are rendered without pings.
"""
from __future__ import annotations

import json
import sqlite3

from database import db, tenants

LIMIT = 3


def key(guild_id, event_id):
    return f"event_cohosts:{guild_id}:{event_id}"


def get(guild_id, event_id):
    tenants.require_guild(guild_id)
    try:
        raw = db.get_setting(key(guild_id, event_id)) or "[]"
        values = json.loads(raw)
    except (sqlite3.Error, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return [int(v) for v in values if isinstance(v, int) and 0 < v < 2**64][:LIMIT]


def set_hosts(guild_id, event_id, user_ids):
    tenants.require_guild(guild_id)
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("Invalid event identity.")
    ids = []
    for value in user_ids or ():
        value = int(value)
        if 0 < value < 2**64 and value not in ids:
            ids.append(value)
    db.set_setting(key(guild_id, event_id), json.dumps(ids[:LIMIT]))


def ordered(owner_id, cohost_ids):
    """Owner first, then co-hosts, each once, as ID texts."""
    result = []
    for value in (owner_id, *(cohost_ids or ())):
        text = str(value or "")
        if text.isdecimal() and len(text) <= 20 and text not in result:
            result.append(text)
    return result


def mentions(owner_id, cohost_ids):
    """The same order as ``<@id>`` mentions."""
    return [f"<@{text}>" for text in ordered(owner_id, cohost_ids)]
