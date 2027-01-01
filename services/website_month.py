"""One member's own month for the website: time in voice, events and XP.

Counted from records the Skills already keep in the Host's ``skill_storage``. A
number the records cannot prove is None, never an estimate. Months are calendar
months in Berlin. Read-only.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from database import db, tenants
from services import website_pulse

BERLIN = ZoneInfo("Europe/Berlin")
MONTH = re.compile(r"20[0-9]{2}-(0[1-9]|1[0-2])")
JOURNAL_FULL = 600  # XP awards the Skill keeps per member and day; a full day may have lost some


def month_of(moment):
    return datetime.fromtimestamp(moment, BERLIN).strftime("%Y-%m")


def bounds(month):
    """First second of the month and of the next one."""
    year, number = map(int, month.split("-"))
    after = (year + 1, 1) if number == 12 else (year, number + 1)
    return tuple(int(datetime(*start, 1, tzinfo=BERLIN).timestamp()) for start in ((year, number), after))


def valid(month, *, now=None):
    """A real month that has begun."""
    return bool(isinstance(month, str) and MONTH.fullmatch(month)
                and month <= month_of(time.time() if now is None else now))


def recent_members(guild_id, limit=10):
    """Members whose XP changed last, for the Self-Test."""
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        rows = conn.execute("SELECT storage_key FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
                            "AND storage_key>=? AND storage_key<? ORDER BY updated_at DESC LIMIT ?",
                            (guild_id, *_range("member.v1:"), limit)).fetchall()
    return [int(row[0].removeprefix("member.v1:")) for row in rows]


def _range(prefix):
    return prefix, prefix[:-1] + ";"


def _first(conn, guild_id, column, prefix):
    """The smallest value of ``column`` among all members' records under ``prefix``."""
    return conn.execute(
        f"SELECT MIN({column}) FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
        "AND storage_key>=? AND storage_key<?", (guild_id, *_range(prefix))).fetchone()[0]


def _voice(conn, guild_id, member_id, state, window, start, end):
    """Minutes in voice with others. One receipt is one full window, whatever XP it gave."""
    total, here = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(at>=? AND at<?),0) FROM (SELECT json_extract(value_json,'$.occurredAt') AS at "
        "FROM skill_storage WHERE guild_id=? AND skill_id='progression' AND storage_key>=? AND storage_key<? "
        "AND json_extract(value_json,'$.source')='voice')",
        (start, end, guild_id, *_range(f"receipt.v1:{member_id}:activity:"))).fetchone()
    # A receipt does not say how long its window was. They only add up to the member's
    # own total while that length never changed and no time is older than the receipts.
    if total * window != int((state.get("metrics") or {}).get("voiceMinutes", 0)):
        return None
    return here * window


def _xp(conn, guild_id, member_id, state, month, began):
    """XP from the journal; older awards only where they can belong to no other month."""
    days = [json.loads(row[0]) for row in conn.execute(
        "SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
        "AND storage_key>=? AND storage_key<?", (guild_id, *_range(f"xp-journal.v1:{member_id}:")))]
    start, end = bounds(month)
    here = sum(row["xp"] for day in days for row in day if start <= row["awardedAt"] < end)
    day = _first(conn, guild_id, "substr(storage_key,-8)", "xp-journal.v1:")
    journal = f"{day[:4]}-{day[4:6]}" if day else None
    if journal and month > journal:
        full = any(len(rows) >= JOURNAL_FULL and any(start <= row["awardedAt"] < end for row in rows) for rows in days)
        return None if full else here
    older = int(state.get("totalXp", 0)) - sum(row["xp"] for day in days for row in day)
    if not older:
        return here
    if older < 0 or any(len(rows) >= JOURNAL_FULL for rows in days):
        return None
    # Everything before the journal happened in this month when XP itself began in it.
    return here + older if month == journal == began else None


def _events(guild_id, member_id, start, end):
    """Sessions that took place with the member and at least one other person signed up."""
    from hosts.gamerhq.event_cutover import owns_events
    if not owns_events(guild_id):
        return None
    me = str(member_id)
    with db.connect() as conn:
        first = conn.execute(
            "SELECT MIN(json_extract(value_json,'$.startAt')) FROM skill_storage WHERE guild_id=? "
            "AND skill_id='event-manager' AND storage_key>=? AND storage_key<?",
            (guild_id, *_range("occurrence.v2:"))).fetchone()[0]
    if first is None or first >= end:
        return None
    return sum(1 for row in website_pulse.stored(guild_id, "event-manager", "occurrence.v2:", start)
               if row["status"] == "completed" and start <= row["startAt"] < end
               and me in row["participants"] and len(set(row["participants"])) > 1)


def read(guild_id, member_id, month, *, window):
    """``window`` are the minutes of one voice window; None while voice time is not counted."""
    tenants.require_guild(guild_id)
    start, end = bounds(month)
    voice = xp = None
    with db.connect() as conn:
        conn.execute("BEGIN")  # An award between two reads would not add up.
        row = conn.execute("SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id='progression' "
                           "AND storage_key=?", (guild_id, f"member.v1:{member_id}")).fetchone()
        state = json.loads(row[0]) if row else {}
        first = _first(conn, guild_id, "updated_at", "receipt.v1:")
        began = month_of(first) if first else None
        if began and month >= began:
            voice = None if window is None else _voice(conn, guild_id, member_id, state, window, start, end)
            xp = _xp(conn, guild_id, member_id, state, month, began)
    return {"month": month, "voiceMinutes": voice, "events": _events(guild_id, member_id, start, end), "xp": xp}
