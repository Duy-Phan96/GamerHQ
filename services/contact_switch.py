"""Server-wide switch for **Follow** on Streamer Cards; off by default.

Follows store member IDs, so the owner turns it on once the website's privacy text
covers it: ``/server manage`` → Members → Follow Streamers.

Say Hi and Follow on normal member cards are frozen (owner 2026-12-30): **Message**
and **Say Thanks** are enough there. The code stays; ``MEMBER_CARDS`` brings it back.
"""
from database import db

MEMBER_CARDS = False


def _key(guild_id):
    return f"member_card_contact:{int(guild_id)}"


def available(guild_id):
    return db.get_setting(_key(guild_id)) == "1"


def on_member_cards(guild_id):
    """Say Hi and Follow for every member, not only Follow for streamers."""
    return MEMBER_CARDS and available(guild_id)


def followable(guild_id, member):
    """Whether this member may offer Follow at all: streamers only while member cards are frozen."""
    from services.streamer_area import is_streamer
    return on_member_cards(guild_id) or (available(guild_id) and is_streamer(member))


def set_available(guild_id, value):
    """Choices and followers are kept while it is off, but joins in between are never reported later."""
    from services import member_follows
    member_follows.restart(guild_id)
    db.set_setting(_key(guild_id), "1" if value else "")
