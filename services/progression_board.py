"""Public Progression board: how to earn XP, ranks and the opt-in leaderboard.

The board is one managed text message in an owner-selected channel. It only
shows members who opted in through My Progression; publication and refresh
are admin actions, so the Skill's actor-bound leaderboard contract is called
with the confirming admin as actor. No XP, role or Skill state changes.
"""
from __future__ import annotations

import time

import discord

from database import db
from services import progression_event_voice, progression_ranks

LEADERBOARD_API = "progression.leaderboard.v1"
CHANNEL_KEY = "progression_board_channel_id"
MESSAGE_KEY = "progression_board_message_id"
LIMIT = 2000

# Only sources with a Host adapter. Tournament XP is configurable in the Skill
# but no Host adapter delivers it, so the board must not promise it.
SOURCES = (
    ("voice", "Voice chat with other members"),
    ("chat", "Writing in text channels"),
    ("lfgParticipation", "Taking part in a completed event"),
    ("eventHost", "Hosting a completed event (on top)"),
    ("communityEvent", "Taking part in an official GamerHQ event"),
    ("eventVoice", "Time in the voice of an event you joined (on top)"),
)


# Owner decision 2026-12-24: no daily XP limits. The Skill needs a number, and an
# older version must still read the configuration, so "no limit" is stored as the
# highest value every Progression version accepts.
NO_DAILY_LIMIT = 1_000_000


def daily_limit(policy):
    """The daily XP limit a source really has, or None when there is none."""
    cap = int((policy or {}).get("dailyCap") or 0)
    return cap if 0 < cap < NO_DAILY_LIMIT else None


def limit_text(policy):
    """For admin texts: "max 80 XP/day" or "no daily limit"."""
    cap = daily_limit(policy)
    return "no daily limit" if cap is None else f"max {cap:,} XP/day"


def safe(value, limit=80):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


def source_lines(config):
    lines = []
    sources = (config or {}).get("xpSources") or {}
    for key, label in SOURCES:
        item = sources.get(key) or {}
        if item.get("enabled") is not True:
            continue
        if key == progression_event_voice.SOURCE and not progression_event_voice.active(config):
            continue
        xp = int(item.get("xp", 0))
        if key == "voice":
            amount = f"{xp} XP per {int(item.get('windowMinutes', 10))} active minutes"
        elif key == "chat":
            amount = f"{xp} XP at most every {int(item.get('cooldownMinutes', 10))} minutes"
        elif key == progression_event_voice.SOURCE:
            amount = (f"{xp} XP per {progression_event_voice.WINDOW_SECONDS // 60} minutes, "
                      f"+{xp * progression_event_voice.HOUR_UNITS} XP after about an hour")
        else:
            amount = f"{xp} XP"
        cap = daily_limit(item)
        lines.append(f"• {label}: {amount}" + (f" (max {cap} XP/day)" if cap else ""))
    return lines


def render(config, leaderboard, *, now=None):
    """Return board text within Discord's limit. Leaderboard rows are opt-in only."""
    now = int(time.time() if now is None else now)
    # Owner wish 2026-12-17: XP sources and ranks live in the #xp-progression
    # guide; the board shows only the opt-in leaderboard (no duplicate text).
    head = ["# 🏆 Progression", "Top members who joined the leaderboard (opt-in)."]
    tail = ["", "Open `/profile` → **My Progression** to see your level and rank or to join the leaderboard.",
            f"-# Updated <t:{now}:R>"]
    board = ["", "## 🏅 Leaderboard"]
    if not (leaderboard or {}).get("enabled"):
        board.append("The leaderboard is currently disabled.")
    else:
        rows = [f"**#{int(row['rank'])}** {safe(row['displayName'])} — Level {int(row['level'])} · {int(row['totalXp']):,} XP"
                for row in (leaderboard.get("entries") or ())[:10]]
        board += rows or ["No members have joined the leaderboard yet."]
    while True:
        text = "\n".join(head + board + tail)
        if len(text) <= LIMIT or len(board) <= 3:
            return text[:LIMIT]
        board.pop()


async def build(runtime, guild, actor_id):
    """Read config and the opt-in leaderboard through public Skill contracts."""
    status = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (status.installed and status.enabled and status.running):
        raise ValueError("Progression is not enabled for this server.")
    response = await runtime.call_management(guild_id=guild.id, skill_id="progression",
        contract_id=progression_ranks.GET_CONFIG_API, payload={})
    config = dict((response or {}).get("config") or {})
    leaderboard = {"enabled": False}
    if (config.get("leaderboard") or {}).get("enabled"):
        leaderboard = await runtime.call_management(guild_id=guild.id, skill_id="progression",
            contract_id=LEADERBOARD_API, actor_id=int(actor_id), payload={"limit": 10})
    return render(config, dict(leaderboard or {}))


HEADER = "# 🏆 Progression\n"


def is_board(message):
    """Only a bot-owned earlier version of this board may be edited or recovered."""
    me = getattr(getattr(message, "guild", None), "me", None)
    author = getattr(message, "author", None)
    return bool(me and author and author.id == me.id and str(message.content).startswith(HEADER))


def stored_channel_id():
    value = db.get_setting(CHANNEL_KEY)
    return int(value) if value and str(value).isdigit() else None


def check_channel(guild, channel):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise ValueError("Choose a text channel in this server.")
    stored = stored_channel_id()
    if stored and stored != channel.id and db.get_setting(MESSAGE_KEY):
        raise ValueError(f"The board is already published in <#{stored}>. Refresh it there, "
                         "or remove that message and clear the board first.")
    me = guild.me
    perms = channel.permissions_for(me) if me else None
    if not perms or not (perms.view_channel and perms.send_messages and perms.read_message_history
                         and perms.manage_messages):
        raise ValueError("GamerHQ needs View, Send, Read History and Manage Messages in that channel.")
    return channel


async def publish(guild, channel, content):
    from services.server_service import upsert_fixed_message
    check_channel(guild, channel)
    message = await upsert_fixed_message(channel, setting_key=MESSAGE_KEY, content=content, pin=True,
        recover_match=is_board, allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(CHANNEL_KEY, str(channel.id))
    return message


def clear_mapping():
    """Forget the stored board after the owner removed it; never deletes messages."""
    db.set_setting(MESSAGE_KEY, "")
    db.set_setting(CHANNEL_KEY, "")
