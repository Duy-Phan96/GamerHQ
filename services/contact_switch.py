"""Server-wide switch for Say Hi and Follow on member cards; off by default.

Both store member IDs, so the owner turns them on once the website's privacy text
covers them: ``/server manage`` → Members → Member Cards. **Message** stores
nothing and does not depend on it.
"""
from database import db


def _key(guild_id):
    return f"member_card_contact:{int(guild_id)}"


def available(guild_id):
    return db.get_setting(_key(guild_id)) == "1"


def set_available(guild_id, value):
    """Choices and followers are kept while it is off, but joins in between are never reported later."""
    from services import member_follows
    member_follows.restart(guild_id)
    db.set_setting(_key(guild_id), "1" if value else "")
