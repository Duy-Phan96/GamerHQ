"""Tenant-scoped authored profile drafts and durable Discord operation intents."""
from __future__ import annotations

import uuid

from contextlib import contextmanager

from database import db, tenants

FIELDS = frozenset({"games", "platforms", "member_since"})
LIMITS = {"about": 400, "interests": 200, "looking_for": 200}
IDLE = ("draft", "published", "review")


class ProfileConflict(ValueError):
    """The editor or operation no longer matches the durable revision."""


def _identity(guild_id, member_id):
    if any(type(value) is not int or value <= 0 for value in (guild_id, member_id)):
        raise ValueError("Invalid profile identity.")
    tenants.require_guild(guild_id)
    return guild_id, member_id


@contextmanager
def _connect():
    # Additive and idempotent: a tenant-pilot startup only verifies the schema
    # and never runs init_db(), so a store provisioned before Profile V2 gets
    # this table on first use instead of refusing startup.
    with db.connect() as conn:
        conn.execute(db.MEMBER_PROFILE_SCHEMA)
        yield conn


def _row(conn, identity):
    row = conn.execute(
        "SELECT * FROM member_profile_cards WHERE guild_id=? AND member_id=?", identity
    ).fetchone()
    return dict(row) if row is not None else None


def get(guild_id, member_id):
    identity = _identity(guild_id, member_id)
    with _connect() as conn:
        return _row(conn, identity)


def ensure(guild_id, member_id, membership_epoch):
    identity = _identity(guild_id, member_id)
    with _connect() as conn:
        conn.execute(
            "INSERT INTO member_profile_cards(guild_id, member_id, marker, membership_epoch) VALUES(?,?,?,?) "
            "ON CONFLICT(guild_id, member_id) DO NOTHING",
            (*identity, uuid.uuid4().hex, membership_epoch),
        )
        return _row(conn, identity)


def _change(record, assignments, params, states):
    """CAS every effect against the current member, revision, marker and state."""
    identity = _identity(record["guild_id"], record["member_id"])
    placeholders = ",".join("?" for _ in states)
    with _connect() as conn:
        cursor = conn.execute(
            f"UPDATE member_profile_cards SET revision=revision+1, {assignments} "
            f"WHERE guild_id=? AND member_id=? AND marker=? AND revision=? "
            f"AND state IN ({placeholders})",
            (*params, *identity, record["marker"], record["revision"], *states),
        )
        if cursor.rowcount != 1:
            raise ProfileConflict("Profile changed; reopen the editor.")
        return _row(conn, identity)


def save_text(record, **values):
    if values.keys() != LIMITS.keys():
        raise ValueError("Invalid profile fields.")
    clean = []
    for key, limit in LIMITS.items():
        value = values[key]
        if not isinstance(value, str) or len(value.encode("utf-16-le")) // 2 > limit:
            raise ValueError("Profile text is too long.")
        if any(ord(char) < 32 and char not in "\n\t" for char in value) or "\x00" in value:
            raise ValueError("Unsupported profile text.")
        clean.append(value.strip())
    return _change(record, "about=?, interests=?, looking_for=?", clean, IDLE)


def save_fields(record, fields):
    selected = set(fields)
    if not selected <= FIELDS:
        raise ValueError("Invalid public fields.")
    return _change(record, "public_fields=?", (",".join(sorted(selected)),), IDLE)


def delete_draft(record):
    state = "review" if record["state"] in ("publishing", "withdrawing") else record["state"]
    return _change(record, "about='', interests='', looking_for='', public_fields='', state=?",
                   (state,), (*IDLE, "publishing", "withdrawing"))


def start_publish(record, channel_id, digest, *, missing=False):
    if record["channel_id"] is not None and record["channel_id"] != channel_id:
        raise ProfileConflict("Directory binding changed.")
    assignments = "state='publishing', channel_id=?, pending_digest=?"
    if missing:
        # A verified absence of the old card is not evidence about a subsequent
        # lost create response. Discard its former ID before sending.
        assignments += ", message_id=NULL, published_revision=NULL, consent_digest=NULL"
    return _change(record, assignments, (channel_id, digest), ("draft", "published"))


def finish_publish(intent, message_id):
    return _change(
        intent, "state='published', message_id=?, published_revision=?, "
        "consent_digest=pending_digest, pending_digest=NULL",
        (message_id, intent["revision"] - 1), ("publishing",),
    )


def start_withdraw(record):
    if record["message_id"] is None:
        raise ProfileConflict("No verified public message to withdraw.")
    return _change(record, "state='withdrawing'", (), ("published", "review", "publishing", "withdrawing"))


def finish_withdraw(intent):
    return _change(
        intent, "state='draft', channel_id=NULL, message_id=NULL, "
        "published_revision=NULL, consent_digest=NULL, pending_digest=NULL",
        (), ("withdrawing",),
    )


def needs_review(intent):
    return _change(intent, "state='review'", (), ("publishing", "withdrawing"))


def refused_publish(intent):
    """Discord explicitly denied the write; no ambiguous new message exists."""
    if intent["message_id"] is None:
        return _change(intent, "state='draft', channel_id=NULL, pending_digest=NULL",
                       (), ("publishing",))
    return _change(intent, "state='published', pending_digest=NULL", (), ("publishing",))


def refused_withdraw(intent, previous_state):
    state = "published" if previous_state == "published" else "review"
    return _change(intent, "state=?", (state,), ("withdrawing",))


def flag_review(record):
    return _change(record, "state='review'", (), ("published",))


def scrub_departed(record):
    """Erase authored data even when uncertain Discord state needs review.

    Retain the identity/revision and exact binding as a minimal tombstone so
    a rejoin or stale editor cannot silently republish.
    """
    state = "review" if record["state"] in ("publishing", "withdrawing") else record["state"]
    return _change(
        record, "about='', interests='', looking_for='', public_fields='', membership_epoch=NULL, state=?",
        (state,), (*IDLE, "publishing", "withdrawing"),
    )


def renew_membership(record, epoch):
    if record["membership_epoch"] is not None:
        raise ProfileConflict("Previous membership has not been reconciled.")
    return _change(record, "membership_epoch=?", (epoch,), IDLE)


def published(guild_id):
    """Every posted card of a guild."""
    tenants.require_guild(guild_id)
    with _connect() as conn:
        return [dict(row) for row in conn.execute(
            "SELECT * FROM member_profile_cards WHERE guild_id=? AND state='published' AND message_id IS NOT NULL",
            (guild_id,))]


def active_members(guild_id, after, *, limit=20):
    tenants.require_guild(guild_id)
    with _connect() as conn:
        return [dict(row) for row in conn.execute(
            "SELECT member_id, membership_epoch FROM member_profile_cards WHERE guild_id=? AND member_id>? "
            "AND membership_epoch IS NOT NULL AND "
            "(state<>'draft' OR about<>'' OR interests<>'' OR looking_for<>'' OR public_fields<>'') "
            "ORDER BY member_id LIMIT ?", (guild_id, after, limit)
        )]
