"""News for the public website and the app: announcements the bot has posted in #announcements.

Only posts the server owner sent from a reviewed preview (``bot_posts``). They are read from
Discord, so a later edit or deletion counts here too. The technical part never reaches that
channel. Discord IDs and member names are taken out of the text.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from database import db
from services import bot_posts, channel_archive
from services.onboarding_service import shown_name

CHANNEL = "announcements"
LIMIT = 20
HISTORY = 100

CHANNEL_MENTION = re.compile(r"<#(\d+)>")
CHANNEL_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9-]*)\}")
NEW_CHANNELS = re.compile(r"(🆕 \*\*New channels:\*\* )(.+)")
ROLE_MENTION = re.compile(r"<@&(\d+)>")
MEMBER_MENTION = re.compile(r"<@!?\d+>")
TIMESTAMP = re.compile(r"<t:(-?\d{1,12})(?::[A-Za-z])?>")
CUSTOM_EMOJI = re.compile(r"<a?:\w+:\d+> ?")
DISCORD_URL = r"https?://(?:\w+\.)?discord(?:app)?\.com/(?:channels|users)/[^\s)>]*"
DISCORD_LINK = re.compile(r"\[([^\]]*)\]\(<?" + DISCORD_URL + r">?\)")
BARE_DISCORD_URL = re.compile(r"<?" + DISCORD_URL + r">?")


def sent_posts(guild_id):
    """Message ID to post ID for every post the owner sent."""
    prefix = bot_posts._state_key(guild_id, "")
    with db.connect() as connection:
        rows = connection.execute("SELECT key,value FROM settings WHERE substr(key,1,?)=?",
                                  (len(prefix), prefix)).fetchall()
    found = {bot_posts.sent_message_id(row["value"]): row["key"][len(prefix):] for row in rows}
    found.pop(None, None)
    return found


def _public(guild, channel):
    return channel is not None and channel.permissions_for(guild.default_role).view_channel


def plain(guild, text):
    """Markdown that reads well outside Discord, without IDs or member names."""
    def today(name):
        """The channel members use today; merged channels have a replacement."""
        name = channel_archive.MERGED.get(name, name)
        found = channel_archive.find(guild, name)
        return f"#{found.name if _public(guild, found) else shown_name(name)}"

    def channel(match):
        found = guild.get_channel(int(match.group(1)))
        if _public(guild, found):
            return f"#{found.name}"
        # The archive step names a merged channel "archived-<logical name>".
        merged = found.name.removeprefix(channel_archive.PREFIX) if found else None
        return today(merged) if merged in channel_archive.MERGED else "a channel"

    def placeholder(match):
        # Discord keeps {channel-name} as text when the channel did not exist (or was
        # merged) at the time of posting.
        return today(match.group(1))

    def new_channels(match):
        # Two merged channels can share one replacement.
        return match.group(1) + " · ".join(dict.fromkeys(match.group(2).split(" · ")))

    def role(match):
        found = guild.get_role(int(match.group(1)))
        return f"@{found.name}" if found else "a role"

    def moment(match):
        try:
            value = datetime.fromtimestamp(int(match.group(1)), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return ""
        return f"{value.day} {value:%b %Y, %H:%M} UTC"

    text = (text or "").replace(bot_posts.NEW_CHANNELS_HINT, "")
    text = DISCORD_LINK.sub(r"\1", text)
    text = BARE_DISCORD_URL.sub("Discord", text)
    text = CHANNEL_MENTION.sub(channel, text)
    text = CHANNEL_PLACEHOLDER.sub(placeholder, text)
    text = NEW_CHANNELS.sub(new_channels, text)
    text = ROLE_MENTION.sub(role, text)
    text = MEMBER_MENTION.sub("a member", text)
    text = TIMESTAMP.sub(moment, text)
    text = CUSTOM_EMOJI.sub("", text)
    return re.sub(r"(?m)^-# ", "", text).strip()


def _iso(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


async def read(guild):
    """The newest posts first. Nothing while #announcements is not public."""
    sent = sent_posts(guild.id)
    if not sent:
        return []
    channel = bot_posts.target_channel(guild, CHANNEL)
    if channel is None:
        raise LookupError("The announcements channel is unavailable.")
    if not _public(guild, channel):
        return []
    items = []
    async for message in channel.history(limit=HISTORY):
        if message.id not in sent or message.author.id != guild.me.id or not message.embeds:
            continue
        embed = message.embeds[0]
        items.append({"id": sent[message.id], "title": plain(guild, embed.title),
                      "text": plain(guild, embed.description),
                      "publishedAt": _iso(message.created_at), "editedAt": _iso(message.edited_at)})
        if len(items) == LIMIT:
            break
    return items
