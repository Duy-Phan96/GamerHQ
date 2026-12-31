"""Delete everything the bot has stored about one member, on request.

Owner only (``/server manage`` → **Members** → **Delete Member Data**). Works by Discord
ID, so the person may have left the server long ago. The preview runs the same deletion
and rolls it back, so its numbers are exact. The real run is one transaction: afterwards
every column of every table is searched for the ID, and a single remaining hit undoes it.

Rows about the person are deleted. In records shared with others (sessions, team log)
only the person is taken out. What stays and why: docs/MEMBER_DATA_DELETION.md.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter

import discord

from database import db, tenants

log = logging.getLogger(__name__)
GONE = object()
REMOVED_TITLE = "Deleted event"

# Every table that names a member. tests/test_member_erasure.py fails for an unlisted table.
ROWS = {  # the whole row is about this person
    "twitch_connections": "discord_user_id", "support_tickets": "creator_discord_id",
    "suggestions": "author_discord_id", "lfg_event_members": "user_id",
    "lfg_voice_notifications": "user_id", "lfg_time_proposals": "proposer_id",
    "streamer_applications": "user_id", "streamer_profiles": "user_id", "streamer_channels": "user_id",
    "member_profile_cards": "member_id", "member_daily_tasks": "member_id",
}
COLUMNS = {  # the row stays without the person: (table, column, replacement)
    ("curated_deals", "created_by", 0), ("managed_message_audit", "actor_id", 0),
    ("support_tickets", "assigned_staff_id", None), ("ticket_audit", "actor_id", None),
    ("structure_change_log", "actor_id", None), ("structure_change_log", "undone_by", None),
    ("temp_voice_channels", "host_id", 0), ("lfg_event_series", "host_id", 0),
    ("lfg_events", "host_id", 0), ("streamer_applications", "reviewed_by", None),
}
KEYED = {  # key/value tables: (key column, JSON column)
    "settings": ("key", "value"), "skill_storage": ("storage_key", "value_json"),
    "skill_managed_resources": ("resource_key", "state_json"), "skill_jobs": ("job_key", "payload_json"),
}
JSON_COLUMNS = {
    ("managed_message_content", "state_json"), ("structure_change_log", "before_json"),
    ("structure_change_log", "after_json"), ("curated_deals", "data_json"),
}
NO_MEMBER_DATA = {
    "twitch_live_deliveries",  # by Twitch account; removed together with the connection
    "processed_affiliate_deals", "games", "skill_guild_state", "skill_secrets", "skill_domain_authority",
    "skill_deployments", "game_channel_candidates", "game_legacy_hints", "deleted_games", "managed_roles",
    "lfg_event_messages", "gamerhq_tenant_identity",
}
AREAS = {
    "support_tickets": "Tickets and applications", "ticket_audit": "Tickets and applications",
    "suggestions": "Suggestions", "member_profile_cards": "Member card", "member_daily_tasks": "Dailies",
    "twitch_connections": "Streamer data", "twitch_live_deliveries": "Streamer data",
    "streamer_applications": "Streamer data", "streamer_profiles": "Streamer data",
    "streamer_channels": "Streamer data", "structure_change_log": "Team log entries (name removed)",
    "managed_message_audit": "Team log entries (name removed)", "curated_deals": "Team log entries (name removed)",
}
SKILL_AREAS = {"progression": "XP, levels and achievements", "event-manager": "Events and Say Thanks",
               "translator": "Translator"}
OWNER_KEYS = ("ownerId", "hostId", "host_id")
TEXTS = {"name": REMOVED_TITLE, "title": REMOVED_TITLE, "description": "", "note": ""}
# Receipts between two members mean nothing without one of them.
PAIR_RECEIPTS = ("receipt.v1:", "thanks.v1:")


class ErasureError(ValueError):
    """An owner-facing reason why nothing (more) was deleted."""


class _Rollback(Exception):
    pass


class Person:
    """Finds and removes one Discord ID inside keys, texts and JSON."""

    def __init__(self, member_id):
        if type(member_id) is not int or not 10**14 <= member_id < 2**64:
            raise ErasureError("That is not a Discord user ID.")
        self.id, self.text = member_id, str(member_id)
        self.token = re.compile(rf"(?<!\d){self.text}(?!\d)")
        self.mention = re.compile(rf"<@!?{self.text}>")

    def within(self, value):
        return self.token.search(str(value)) is not None

    def is_me(self, value):
        return (type(value) is int and value == self.id) or value == self.text

    def scrub(self, value):
        """The value without the person; ``GONE`` when it was nothing but the person."""
        if self.is_me(value):
            return GONE
        if isinstance(value, str):
            return self.token.sub("0", self.mention.sub("a former member", value))
        if isinstance(value, list):
            result = []
            for item in value:
                if (self.is_me(item)  # an entry like [member, damage] or "sender:recipient"
                        or (isinstance(item, list) and any(map(self.is_me, item)))
                        or (isinstance(item, str) and re.fullmatch(r"\d+(:\d+)+", item) and self.within(item))):
                    continue
                result.append(self.scrub(item))
            return result
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if not self.within(key):
                    cleaned = self.scrub(item)
                    result[key] = None if cleaned is GONE else cleaned
            return without_texts(result) if any(self.is_me(value.get(key)) for key in OWNER_KEYS) else result
        return value

    def scrub_text(self, raw):
        """Same for stored text: JSON, a comma list of IDs or plain text."""
        try:
            value = json.loads(raw)
        except ValueError:
            if re.fullmatch(r"\d+(,\d+)*", raw):
                return ",".join(part for part in raw.split(",") if part != self.text)
            return self.scrub(raw)
        value = self.scrub(value)
        return GONE if value is GONE else json.dumps(value, ensure_ascii=False)


def without_texts(record):
    """An event of this person, without what they wrote about it."""
    record = {key: TEXTS[key] if key in TEXTS and isinstance(item, str) else item for key, item in record.items()}
    for key in ("config", "configSnapshot"):
        if isinstance(record.get(key), dict):
            record[key] = {name: TEXTS.get(name, item) for name, item in record[key].items()}
    return record


# ---------------------------------------------------------------- stored data

def _tables(conn):
    return [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _columns(conn, table):
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def _find(conn, person, table, columns):
    """Rows (with rowid) that hold the ID in one of the columns."""
    where = " OR ".join(f'instr(CAST("{name}" AS TEXT), ?) > 0' for name in columns)
    rows = conn.execute(f'SELECT rowid AS _row, * FROM "{table}" WHERE {where}', (person.text,) * len(columns))
    return [row for row in rows.fetchall() if any(person.within(row[name]) for name in columns)]


def residue(conn, person):
    """Every table.column that still names the person."""
    found = set()
    for table in _tables(conn):
        columns = _columns(conn, table)
        found |= {f"{table}.{name}" for row in _find(conn, person, table, columns)
                  for name in columns if person.within(row[name])}
    return sorted(found)


def _storage(conn, prefix):
    return [(row["storage_key"], json.loads(row["value_json"])) for row in conn.execute(
        "SELECT storage_key, value_json FROM skill_storage WHERE skill_id='event-manager' "
        "AND substr(storage_key, 1, ?) = ?", (len(prefix), prefix))]


def _open_team_step(conn, ticket_id):
    row = conn.execute("SELECT value FROM settings WHERE key LIKE ?",
                       (f"team_application_role_effect:%:{ticket_id}",)).fetchone()
    return bool(row and row["value"] and json.loads(row["value"]).get("state") == "PENDING")


def blockers(conn, person):
    """What a person has to finish first, because others or a running process depend on it."""
    reasons = []
    hosted = [event for _, event in _storage(conn, "event.v2:")
              if event.get("status") != "deleted" and person.is_me(event.get("ownerId"))]
    if hosted:
        names = ", ".join(f"**{str(event['config'].get('name', ''))[:60]}**" for event in hosted[:5])
        reasons.append(f"Hosts {len(hosted)} event(s): {names}. Give them another host or delete them.")
    if conn.execute("SELECT 1 FROM lfg_events e WHERE host_id=? AND status='scheduled' AND NOT EXISTS (SELECT 1 FROM "
                    "skill_domain_authority a WHERE a.guild_id=e.guild_id AND a.domain='event-manager')",
                    (person.id,)).fetchone():
        reasons.append("Hosts an open lobby. Close it first.")
    for ident, status in conn.execute("SELECT id, status FROM support_tickets WHERE creator_discord_id=? ORDER BY id",
                                      (person.id,)).fetchall():
        if status != "CLOSED":
            reasons.append(f"Ticket #{ident:04d} is open. Close it first.")
        elif _open_team_step(conn, ident):
            reasons.append(f"Ticket #{ident:04d} waits for a team role. Finish that first.")
    for table in ("streamer_channels", "temp_voice_channels"):
        column = "user_id" if table == "streamer_channels" else "host_id"
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (person.id,)).fetchone():
            reasons.append("Still owns a voice or streamer room. Remove the room first.")
            break
    if conn.execute("SELECT 1 FROM settings WHERE key LIKE 'bot_member:%' AND value=?", (person.text,)).fetchone():
        reasons.append("This ID belongs to a connected bot.")
    receipts = dict(_storage(conn, "completion.v1:"))
    if any(person.within(json.dumps(receipts.get("completion.v1:" + pointer.get("receiptId", ""), {})))
           for _, pointer in _storage(conn, "completion-pending.v1:")):
        reasons.append("XP for a finished event is still being booked. Try again in a few minutes.")
    return reasons


def _delete(conn, table, row):
    conn.execute(f'DELETE FROM "{table}" WHERE rowid=?', (row["_row"],))


def _erase_receipts(conn, person, count):
    """Say Thanks and XP receipts shared with another member, and their hashed pair markers."""
    for row in _find(conn, person, "skill_storage", ("value_json",)):
        key = row["storage_key"]
        if not key.startswith(PAIR_RECEIPTS):
            continue
        evidence = json.loads(row["value_json"]).get("evidence") or {}
        related = []
        if key.startswith("thanks.v1:"):
            pair = (evidence.get("giverId"), evidence.get("recipientId"))
            related = ["thanks-pending.v1:" + key.removeprefix("thanks.v1:"),
                       *("thanks-pair.v1:" + hashlib.sha256(":".join(map(str, order)).encode()).hexdigest()
                         for order in (pair, pair[::-1]))]
        for name in related:
            conn.execute("DELETE FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?",
                         (row["guild_id"], row["skill_id"], name))
        _delete(conn, "skill_storage", row)
        count[SKILL_AREAS.get(row["skill_id"], row["skill_id"])] += 1


def _erase_event_texts(conn, person, count):
    """Finished events of this person keep their dates and other players, not their texts."""
    mine = [event["id"] for _, event in _storage(conn, "event.v2:") if event.get("status") == "deleted"
            and (person.is_me(event.get("ownerId")) or person.is_me(event.get("createdBy")))]
    for event_id in mine:
        for prefix in ("event.v2:", "occurrence.v2:", "change.v2:"):
            for key, value in _storage(conn, prefix + event_id):
                if key == prefix + event_id or key.startswith(prefix + event_id + ":"):
                    conn.execute("UPDATE skill_storage SET value_json=? WHERE skill_id='event-manager' AND storage_key=?",
                                 (_compact(without_texts(value)), key))
        count["Events and Say Thanks"] += 1


def _compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _erase_tickets(conn, person):
    for row in conn.execute("SELECT id FROM support_tickets WHERE creator_discord_id=?", (person.id,)).fetchall():
        conn.execute("DELETE FROM ticket_audit WHERE ticket_id=?", (row["id"],))
        for name in ("ticket_opening", "ticket_recovery_pending", "ticket_delete_pending", "team_decline",
                     "team_application_role_effect", "event_request_event"):
            conn.execute("DELETE FROM settings WHERE key IN (SELECT ? || guild_id || ':' || id FROM support_tickets "
                         "WHERE id=?)", (name + ":", row["id"]))


def _erase(conn, person):
    """Delete inside the caller's transaction; returns the number of records per area."""
    count = Counter()
    tables = set(_tables(conn))
    _erase_receipts(conn, person, count)
    _erase_event_texts(conn, person, count)
    _erase_tickets(conn, person)
    conn.execute("DELETE FROM twitch_live_deliveries WHERE twitch_user_id IN "
                 "(SELECT twitch_user_id FROM twitch_connections WHERE discord_user_id=?)", (person.id,))
    # The invite link of this streamer, with its numbers.
    for row in conn.execute("SELECT key, value FROM settings WHERE key LIKE 'streamer_invites:%'").fetchall():
        data = json.loads(row["value"] or "{}")
        kept = {code: entry for code, entry in data.items() if not person.is_me(entry.get("streamer"))}
        if len(kept) != len(data):
            conn.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(kept), row["key"]))
            count["Streamer data"] += len(data) - len(kept)
    for table in ("lfg_events", "lfg_event_series"):
        conn.execute(f"UPDATE {table} SET title=?, note='' WHERE host_id=?", (REMOVED_TITLE, person.id))
    for table, column in ROWS.items():
        if table in tables:
            count[AREAS.get(table, "Events and Say Thanks")] += conn.execute(
                f"DELETE FROM {table} WHERE {column}=?", (person.id,)).rowcount
    for table, column, replacement in COLUMNS:
        count[AREAS.get(table, "Events and Say Thanks")] += conn.execute(
            f"UPDATE {table} SET {column}=? WHERE {column}=?", (replacement, person.id)).rowcount
    for table, (key, value) in KEYED.items():
        for row in _find(conn, person, table, (key, value)):
            cleaned = GONE if person.within(row[key]) else person.scrub_text(row[value])
            if cleaned is GONE:
                _delete(conn, table, row)
            else:
                if table != "settings":
                    cleaned = _compact(json.loads(cleaned))
                conn.execute(f"UPDATE {table} SET {value}=? WHERE rowid=?", (cleaned, row["_row"]))
            skill = row["skill_id"] if table != "settings" else None
            count[SKILL_AREAS.get(skill, skill) if skill else "Settings and mini games"] += 1
    for table, column in JSON_COLUMNS:
        for row in _find(conn, person, table, (column,)):
            cleaned = person.scrub_text(row[column])
            conn.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?",
                         ("{}" if cleaned is GONE else cleaned, row["_row"]))
            count["Team log entries (name removed)"] += 1
    left = residue(conn, person)
    if left:
        raise ErasureError("Nothing was deleted: the ID would stay in " + ", ".join(left) + ". Please report this.")
    return Counter({area: number for area, number in count.items() if number})


def _run(member_id, *, keep):
    person, count = Person(member_id), Counter()
    db.current_path()  # verified guild scope
    try:
        with db.connect() as conn:
            conn.execute("PRAGMA secure_delete=ON")  # overwrite, do not only unlink
            conn.execute("BEGIN IMMEDIATE")
            reasons = blockers(conn, person)
            if keep and reasons:
                raise ErasureError(" ".join(reasons))
            count = _erase(conn, person)
            if not keep:
                raise _Rollback
    except _Rollback:
        return count, reasons
    return count, reasons


def preview(guild_id, member_id):
    """(records per area, blocking reasons). Changes nothing."""
    tenants.require_guild(guild_id)
    return _run(member_id, keep=False)


def erase_stored(guild_id, member_id):
    """Delete the stored data; all or nothing."""
    tenants.require_guild(guild_id)
    return _run(member_id, keep=True)[0]


def remaining(guild_id, member_id):
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        return residue(conn, Person(member_id))


# ---------------------------------------------------------------- Discord

async def find_user(bot, guild, member_id):
    """The Discord user behind the ID. A channel, role or bot ID must never get further."""
    Person(member_id)
    user = guild.get_member(member_id)
    if user is None:
        try:
            user = await bot.fetch_user(member_id)
        except discord.NotFound:
            raise ErasureError("Discord knows no user with this ID.") from None
        except Exception as error:
            log.warning("Erasure identity unavailable guild=%s error=%s", guild.id, type(error).__name__)
            raise ErasureError("Discord could not confirm this user right now. Nothing was changed.") from None
    if user.bot:
        raise ErasureError("This ID belongs to a bot.")
    return user


async def _delete_message(guild, channel_id, message_id):
    """Delete one message of the bot; already gone is fine, anything unclear stops."""
    try:
        channel = guild.get_channel_or_thread(channel_id) or await guild.fetch_channel(channel_id)
        message = await channel.fetch_message(message_id)
        if message.author.id == guild.me.id:
            await message.delete()
    except discord.NotFound:
        return


async def _delete_ticket_chat(guild, ticket):
    from services.ticket_service import marker
    try:
        channel = await guild.fetch_channel(ticket["channel_id"])
        if getattr(channel, "topic", None) != marker(guild.id, ticket["id"]):
            raise ErasureError(f"The chat of ticket #{ticket['id']:04d} could not be verified. Delete it by hand first.")
        await channel.delete(reason=f"GamerHQ data deletion on request, ticket #{ticket['id']:04d}")
    except discord.NotFound:
        return


def _streamer_notices(guild, member_id):
    """The team messages from Join as a Streamer; they name the member and the channel link."""
    prefix = f"streamer_join_notice:{guild.id}:"
    with db.connect() as conn:
        rows = conn.execute("SELECT key FROM settings WHERE substr(key, 1, ?)=? AND value=?",
                            (len(prefix), prefix, str(member_id))).fetchall()
    if not rows:
        return []
    from cogs.suggestions import inbox
    from services.server_service import ServerMessageError
    try:
        channel = inbox(guild)
    except ServerMessageError as error:
        raise ErasureError(f"The team message about this streamer could not be checked: {error}") from None
    return [{"channel_id": channel.id, "message_id": int(row["key"][len(prefix):])} for row in rows]


async def _clear_discord(bot, guild, member_id):
    """Cards, suggestions and closed ticket chats of this person. Safe to repeat."""
    from services import streamer_area
    with db.connect() as conn:
        def read(sql):
            return [dict(row) for row in conn.execute(sql, (guild.id, member_id)).fetchall()]
        posts = read("SELECT channel_id, message_id FROM member_profile_cards WHERE guild_id=? AND member_id=?") \
            if "member_profile_cards" in _tables(conn) else []
        posts += read("SELECT staff_channel_id AS channel_id, staff_message_id AS message_id FROM suggestions "
                      "WHERE guild_id=? AND author_discord_id=?")
        tickets = read("SELECT id, channel_id FROM support_tickets WHERE guild_id=? AND creator_discord_id=?")
        connected = read("SELECT 1 FROM twitch_connections WHERE guild_id=? AND discord_user_id=?")
    card = streamer_area.load_card(guild.id, member_id) or {}
    cards = streamer_area.channel(guild, "streamer-cards") if card.get("message_id") else None
    if cards is not None:
        posts.append({"channel_id": cards.id, "message_id": int(card["message_id"])})
    collab = json.loads(db.get_setting(f"streamer_collab:{guild.id}:{member_id}") or "{}")
    if collab.get("thread_id"):
        posts.append({"channel_id": collab["thread_id"], "message_id": collab["thread_id"]})
    posts += _streamer_notices(guild, member_id)
    for post in posts:
        if post["channel_id"] and post["message_id"]:
            await _delete_message(guild, post["channel_id"], post["message_id"])
    for ticket in tickets:
        if ticket["channel_id"]:
            await _delete_ticket_chat(guild, ticket)
    if connected and getattr(bot, "twitch_hub", None) is not None:
        await bot.twitch_hub.disconnect(guild, member_id)


async def _leave_events(bot, guild, member_id):
    """Upcoming events: leave through the Event Manager, so access and cards follow."""
    from services.event_calendar import read_snapshot
    from services.event_departures import _remove, participations
    snapshot = await read_snapshot(bot.skill_runtime, guild)
    for event_id in participations(snapshot or {"events": [], "occurrences": []}).get(str(member_id), ()):
        await _remove(bot.skill_runtime, guild, event_id, member_id)


async def _remove_ranks(bot, guild, member_id):
    """Someone who is still here starts at zero, so the rank roles go as well."""
    from services.progression_ranks import load_ladder
    member = guild.get_member(member_id)
    if member is None:
        return
    earned = {rank.role_id for rank in await load_ladder(bot.skill_runtime, guild.id)}
    if roles := [role for role in member.roles if role.id in earned]:
        await member.remove_roles(*roles, reason="GamerHQ data deletion on request")


async def erase(bot, guild, member_id, *, note=True):
    """The complete deletion. Returns (records per area, notes for the owner)."""
    _, reasons = preview(guild.id, member_id)
    if reasons:
        raise ErasureError(" ".join(reasons))
    from services.profile_directory_service import member_lock
    async with member_lock(guild.id, member_id):
        try:
            await _clear_discord(bot, guild, member_id)
            await _leave_events(bot, guild, member_id)
        except ErasureError:
            raise
        except Exception as error:
            log.warning("Member erasure stopped guild=%s error=%s", guild.id, type(error).__name__)
            raise ErasureError("A card, ticket chat or event could not be cleared, so the stored data is untouched. "
                               "It is safe to try again.") from None
        count = erase_stored(guild.id, member_id)
    notes = []
    try:
        await _remove_ranks(bot, guild, member_id)
    except Exception as error:
        log.warning("Rank roles left after erasure guild=%s error=%s", guild.id, type(error).__name__)
        notes.append("The rank roles could not be removed. Please take them off by hand.")
    if guild.get_member(member_id) is not None:
        notes.append("This person is still on the server: new activity is stored again from now on.")
    if not note:  # the automatic Self-Test
        return count, notes
    from services.server_log_service import emit
    # Never the ID or name: the note about a deletion must not keep the person.
    await emit(guild, f"member-erasure:{time.time_ns()}", "🗑️ Member data deleted",
               f"On request, confirmed by the server owner. {sum(count.values())} records.", management=False)
    return count, notes
