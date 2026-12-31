"""Buttons under a member card and in ``/profile member``: Message, Say Hi, Follow and Say Thanks.

**Message** (owner 2026-12-29) opens the member's Discord profile, where one can
write to them. The bot sends nothing; Discord decides who may message whom.
**Say Hi** has the bot send a short private message instead (``services/say_hi.py``).
**Follow** (``services/member_follows.py``) appears only while the member allows it.
Say Hi and Follow are frozen here (owner 2026-12-30, ``services/contact_switch.py``).
"""
import discord

from services import contact_switch, member_follows, profile_thanks, say_hi


def profile_url(member_id):
    return f"https://discord.com/users/{int(member_id)}"


def view(guild_id, member_id):
    result = discord.ui.View(timeout=None)
    result.add_item(discord.ui.Button(label="Message", emoji="💬", url=profile_url(member_id)))
    if contact_switch.on_member_cards(guild_id):
        result.add_item(say_hi.SayHiButton(member_id))
        if member_follows.allowed(guild_id, member_id):
            result.add_item(member_follows.FollowButton(member_id))
    if profile_thanks.enabled(guild_id):
        result.add_item(profile_thanks.ProfileThanksButton(member_id))
    return result


def _targets(items):
    return [getattr(item, "custom_id", None) or getattr(item, "url", None) for item in items]


def current(message, expected):
    """Whether a posted card already has exactly the expected buttons."""
    return (_targets(item for row in message.components for item in getattr(row, "children", ()))
            == _targets(getattr(item, "item", item) for item in expected.children))
