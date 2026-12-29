"""Private messages members switch on per topic (owner 2026-12-29).

New public events, giveaways, gaming news and gaming deals. Everything is off twice:
an administrator offers a topic on the server (``/server manage`` → **Members** →
**Private Messages**), and each member switches it on for themselves on the website.
Holding a notification role is no such choice. Nothing is posted or pinged in a channel.

News and deals are collected into one message a day. New events and giveaways wait a
few minutes, so a mistake can be corrected, and are bundled to one message an hour.
Messages leave slowly from a stored list; a member is taken off it before sending, so
an uncertain answer from Discord never leads to a second message.

Settings per guild: ``member_messages:<guild>`` ({topic: {member: join time}}),
``member_messages_offered:<guild>`` ([topic]), ``member_messages_seen:<guild>`` (what
was already announced) and ``member_messages_outbox:<guild>`` (what is still to send).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

import config
from database import db, tenants

log = logging.getLogger(__name__)
BERLIN = ZoneInfo("Europe/Berlin")
DIGEST_HOURS = range(18, 22)  # news and deals leave in this time; what is left at 22:00 is dropped
DELAY_SECONDS = 10 * 60
GAP_SECONDS = 60 * 60
GIVEAWAY_HOURS = 12
DAY = 24 * 3600
MAX_ITEMS = 5
PER_CYCLE = 10
PAUSE_SECONDS = 2


@dataclass(frozen=True)
class Topic:
    label: str
    emoji: str
    one: str
    many: str
    channel: str | None = None
    daily: bool = False
    note: str = ""


TOPICS = {
    "new-events": Topic("New Events", "📅", "New event", "New events"),
    "giveaways": Topic("Giveaways", "🎁", "New giveaway", "New giveaways", channel="giveaways",
                       note="Open it to see how to enter. Partner giveaways are advertising."),
    "gaming-news": Topic("Gaming News", "📰", "Gaming news of the day", "Gaming news of the day",
                         channel="gaming-news", daily=True),
    "gaming-deals": Topic("Gaming Deals", "🔥", "Advertising: gaming deals of the day",
                          "Advertising: gaming deals of the day", channel="gaming-deals", daily=True,
                          note="The posts can contain partner links. If you buy through them, "
                               "GamerHQ may earn a commission."),
}


def _get(name, guild_id, empty):
    return json.loads(db.get_setting(f"{name}:{int(guild_id)}") or empty)


def _put(name, guild_id, value):
    tenants.require_guild(guild_id)
    db.set_setting(f"{name}:{int(guild_id)}", json.dumps(value))


# Nothing below awaits between reading and writing a setting, so changes never overlap.
# ---------------------------------------------------------------- choices

def offered(guild_id, topic):
    return topic in _get("member_messages_offered", guild_id, "[]")


def offer(guild_id, topic, value):
    """Switch a topic for the whole server. What happened while it was off is never sent."""
    topics = set(_get("member_messages_offered", guild_id, "[]"))
    (topics.add if value else topics.discard)(topic)
    _put("member_messages_offered", guild_id, [key for key in TOPICS if key in topics])
    seen = _get("member_messages_seen", guild_id, "{}")
    seen.pop(topic, None)
    _put("member_messages_seen", guild_id, seen)
    _put("member_messages_outbox", guild_id,
         [entry for entry in _get("member_messages_outbox", guild_id, "[]") if entry["topic"] != topic])


def _joined(member):
    return int(member.joined_at.timestamp()) if member.joined_at else None


def wants(member, topic):
    joined = _joined(member)
    return joined is not None and _get("member_messages", member.guild.id, "{}").get(topic, {}).get(str(member.id)) == joined


def choose(member, topic, value):
    if topic not in TOPICS:
        raise ValueError("Unknown topic.")
    if not value:
        return _remove(member.guild.id, member.id, (topic,))
    if _joined(member) is None:
        raise ValueError("Your membership could not be checked. Try again later.")
    choices = _get("member_messages", member.guild.id, "{}")
    choices.setdefault(topic, {})[str(member.id)] = _joined(member)
    _put("member_messages", member.guild.id, choices)


def _remove(guild_id, member_id, topics):
    member, choices = str(member_id), _get("member_messages", guild_id, "{}")
    if any(member in choices.get(topic, {}) for topic in topics):
        for topic in topics:
            choices.get(topic, {}).pop(member, None)
        _put("member_messages", guild_id, choices)
    outbox = _get("member_messages_outbox", guild_id, "[]")
    if any(member in entry["to"] and entry["topic"] in topics for entry in outbox):
        for entry in outbox:
            if entry["topic"] in topics:
                entry["to"] = [who for who in entry["to"] if who != member]
        _put("member_messages_outbox", guild_id, outbox)


def forget(guild_id, member_id):
    """The member left: delete every choice."""
    _remove(guild_id, member_id, tuple(TOPICS))


def count(guild_id, topic):
    return len(_get("member_messages", guild_id, "{}").get(topic, {}))


async def _member(guild, member_id):
    """The member while this is still the membership they chose in; otherwise the choices are deleted."""
    try:
        member = guild.get_member(int(member_id)) or await guild.fetch_member(int(member_id))
    except discord.NotFound:
        member = None
    if member is None or not any(ids.get(str(member_id)) == _joined(member)
                                 for ids in _get("member_messages", guild.id, "{}").values()):
        forget(guild.id, member_id)
        return None
    return member


async def forget_departed(guild):
    """Members who left while the bot was offline."""
    for member_id in {who for ids in _get("member_messages", guild.id, "{}").values() for who in ids}:
        await _member(guild, member_id)


# ---------------------------------------------------------------- content

def _channel(guild, topic):
    from services.instant_gaming_service import resolve
    channel = resolve(guild, TOPICS[topic].channel, mapped_only=True)
    if channel is None or guild.me is None:
        return None
    rights = channel.permissions_for(guild.me)
    return channel if rights.view_channel and rights.read_message_history else None


def headline(guild, message):
    """One plain line for a post: the title of its card, otherwise its first line."""
    from services.website_news import plain
    embed = message.embeds[0] if message.embeds else discord.Embed()
    for text in (embed.title, message.content, embed.description):
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", plain(guild, text))
        for line in re.sub(r"https?://\S+", "", text).splitlines():
            line = re.sub(r"^[#>\s-]+|[*_~`|\[\]]|@everyone|@here", "", line).strip()
            if re.search(r"\w", line) and not re.fullmatch(r"(?:@[\w -]+|a role|a member)", line):
                line = " ".join(line.split())
                return line if len(line) <= 100 else line[:99].rstrip() + "…"
    return "New post"


async def posts(guild, channel, after):
    """New posts of a channel, oldest first, without system messages and the bot's own pinned text."""
    found = []
    async for message in channel.history(limit=100, after=discord.Object(after), oldest_first=False):
        if message.is_system() or (message.pinned and message.author.id == guild.me.id):
            continue
        found.append({"name": headline(guild, message), "id": message.id,
                      "url": f"https://discord.com/channels/{guild.id}/{channel.id}/{message.id}"})
    return found[::-1]


def message(guild, topic, items):
    """Text and buttons of one private message."""
    from cogs.event_editor import safe
    kind = TOPICS[topic]
    lines = [f"{kind.emoji} **{kind.one if len(items) == 1 else kind.many}** · {safe(guild.name, 100)}"]
    for item in items[:MAX_ITEMS]:
        start = f" · <t:{item['start']}:F> (<t:{item['start']}:R>)" if "start" in item else ""
        name = safe(item["name"].replace("[", "(").replace("]", ")"), 100).rstrip("\\")
        lines.append(f"• [{name}](<{item['url']}>){start}")
    if len(items) > MAX_ITEMS:
        lines.append(f"• and {len(items) - MAX_ITEMS} more")
    if kind.note:
        lines.append(f"-# {kind.note}")
    lines.append(f"-# You get this because you switched on {kind.label}. "
                 "Switch it off any time with **Notifications** below.")
    view = discord.ui.View()
    if len(items) == 1:
        view.add_item(discord.ui.Button(label="Open", url=items[0]["url"]))
    else:
        view.add_item(discord.ui.Button(label="Open Channel", url=items[0]["url"].rsplit("/", 1)[0]))
    view.add_item(discord.ui.Button(label="Notifications", emoji="🔔",
                                    url=f"{config.GAMERHQ_WEBSITE_URL}/me/notifications"))
    return "\n".join(lines), view


# ---------------------------------------------------------------- what is new

def _queue(guild_id, topic, items, to, until):
    if items and to:
        _put("member_messages_outbox", guild_id, [*_get("member_messages_outbox", guild_id, "[]"),
             {"topic": topic, "items": items, "to": list(to), "until": int(until)}])


def _save_seen(guild_id, topic, state):
    _put("member_messages_seen", guild_id, _get("member_messages_seen", guild_id, "{}") | {topic: state})


def new_events(guild, snapshot, now):
    """Announce public events seen for the first time, once their card is posted."""
    from services.event_reminders import public_card_url
    from services.member_follows import upcoming
    by_id = {event["id"]: event for event in snapshot["events"] if event["status"] != "deleted"}
    state = _get("member_messages_seen", guild.id, "{}").get("new-events")
    if state is None:
        known = {ident: 0 for ident, event in by_id.items() if event["config"]["visibility"] == "public"}
        return _save_seen(guild.id, "new-events", {"known": known, "sent": 0})
    before = json.dumps(state)
    public = upcoming(snapshot, now)
    # The time an event was first seen; 0 once it was announced.
    known = {ident: seen for ident, seen in state["known"].items() if ident in by_id}
    for ident in public:
        known.setdefault(ident, int(now))
    items = [{"event": ident, "name": public[ident]["name"], "start": public[ident]["start"], "url": url}
             for ident, seen in known.items()
             if seen and now - seen >= DELAY_SECONDS and ident in public and (url := public_card_url(guild, ident))]
    state = {"known": known, "sent": state["sent"]}
    if items and now - state["sent"] >= GAP_SECONDS:
        items.sort(key=lambda item: item["start"])
        known.update({item["event"]: 0 for item in items})
        state["sent"] = int(now)
        # Hosts and players of all these events know them already.
        involved = set.intersection(*({str(by_id[item["event"]].get("ownerId")), *public[item["event"]]["players"]}
                                      for item in items))
        to = [who for who in _get("member_messages", guild.id, "{}")["new-events"] if who not in involved]
        _queue(guild.id, "new-events", items, to, max(item["start"] for item in items))
    if json.dumps(state) != before:
        _save_seen(guild.id, "new-events", state)


async def new_giveaways(guild, now):
    state = _get("member_messages_seen", guild.id, "{}").get("giveaways")
    if state is None:
        return _save_seen(guild.id, "giveaways", {"after": _snowflake(now), "sent": 0})
    channel = _channel(guild, "giveaways")
    last = (channel.last_message_id or 0) if channel is not None else 0  # before Discord answers: later posts wait
    if last <= state["after"] or now - state["sent"] < GAP_SECONDS:
        return
    found = await posts(guild, channel, state["after"])
    items = [item for item in found if item["id"] <= _snowflake(now - DELAY_SECONDS)]
    if found and not items:
        return
    if not offered(guild.id, "giveaways"):
        return  # switched off while Discord answered
    after = items[-1]["id"] if items else last
    _save_seen(guild.id, "giveaways", {"after": after, "sent": int(now) if items else state["sent"]})
    _queue(guild.id, "giveaways", items, _get("member_messages", guild.id, "{}").get("giveaways", {}),
           now + GIVEAWAY_HOURS * 3600)


async def daily(guild, topic, now):
    local = datetime.fromtimestamp(now, BERLIN)
    today = local.date().isoformat()
    state = _get("member_messages_seen", guild.id, "{}").get(topic)
    if local.hour not in DIGEST_HOURS or state == today:
        return
    channel = _channel(guild, topic)
    if channel is None:
        return
    items = await posts(guild, channel, _snowflake(now - DAY))
    if not offered(guild.id, topic):
        return  # switched off while Discord answered
    _save_seen(guild.id, topic, today)
    items = list({item["name"]: item for item in items}.values())[::-1]  # newest first, each title once
    until = local.replace(hour=DIGEST_HOURS.stop, minute=0, second=0, microsecond=0).timestamp()
    _queue(guild.id, topic, items, _get("member_messages", guild.id, "{}").get(topic, {}), until)


def _snowflake(when):
    return discord.utils.time_snowflake(datetime.fromtimestamp(when, BERLIN))


async def collect(runtime, guild, now):
    """Put what is new on the list to send; topics nobody chose are not read at all."""
    for topic in TOPICS:
        if not offered(guild.id, topic):
            continue
        if not count(guild.id, topic):
            seen = _get("member_messages_seen", guild.id, "{}")
            if topic in ("new-events", "giveaways") and seen.pop(topic, None) is not None:
                _put("member_messages_seen", guild.id, seen)
            continue
        try:
            if topic == "new-events":
                from services.event_calendar import read_snapshot
                snapshot = await read_snapshot(runtime, guild)
                if snapshot is not None and offered(guild.id, topic) and count(guild.id, topic):
                    new_events(guild, snapshot, now)
            elif topic == "giveaways":
                await new_giveaways(guild, now)
            else:
                await daily(guild, topic, now)
        except Exception as error:
            log.warning("Private messages not collected guild=%s topic=%s error=%s", guild.id, topic, type(error).__name__)


# ---------------------------------------------------------------- sending

def _take(guild_id, now):
    """The next (topic, items, member) and the list without it; None when nothing is left."""
    outbox = _get("member_messages_outbox", guild_id, "[]")
    if not outbox:
        return None
    outbox = [entry for entry in outbox if entry["until"] > now and entry["to"]]
    found = None
    if outbox:
        found = outbox[0]["topic"], outbox[0]["items"], outbox[0]["to"].pop(0)
    _put("member_messages_outbox", guild_id, [entry for entry in outbox if entry["to"]])
    return found


def _still_open(guild, item, member, now):
    """The member can open it, and an event has not started or been removed meanwhile."""
    if "event" in item:
        from services.event_reminders import public_card_url
        if item["start"] <= now or public_card_url(guild, item["event"]) != item["url"]:
            return False
    channel = guild.get_channel(int(item["url"].split("/")[-2]))
    return channel is not None and channel.permissions_for(member).view_channel


async def send(guild, *, now=None, pause=PAUSE_SECONDS):
    """Send the next few messages; returns how many Discord accepted."""
    now, sent = time.time() if now is None else now, 0
    for number in range(PER_CYCLE):
        found = _take(guild.id, now)
        if found is None:
            break
        topic, items, member_id = found
        member = await _member(guild, member_id)
        if member is None or not wants(member, topic):
            continue
        items = [item for item in items if _still_open(guild, item, member, now)]
        if not items:
            continue
        if number and pause:
            await asyncio.sleep(pause)
            if not wants(member, topic) or not offered(guild.id, topic):
                continue
        text, view = message(guild, topic, items)
        try:
            await member.send(text, view=view, allowed_mentions=discord.AllowedMentions.none())
            sent += 1
        except discord.Forbidden:
            continue  # closed their private messages
        except Exception as error:
            # Discord slows the bot down or is unavailable: go on in the next cycle.
            log.warning("Private message unconfirmed guild=%s topic=%s error=%s", guild.id, topic, type(error).__name__)
            break
    return sent


async def sync(runtime, guild, *, now=None, pause=PAUSE_SECONDS):
    if guild.unavailable:
        return 0
    now = time.time() if now is None else now
    await collect(runtime, guild, now)
    return await send(guild, now=now, pause=pause)


async def preview(runtime, guild, topic, now):
    """What a member would get for the current content, or None when there is none."""
    if topic == "new-events":
        from services.event_calendar import read_snapshot
        from services.event_reminders import public_card_url
        from services.member_follows import upcoming
        snapshot = await read_snapshot(runtime, guild)
        items = [{"name": event["name"], "start": event["start"], "url": url}
                 for ident, event in upcoming(snapshot, now).items()
                 if (url := public_card_url(guild, ident))] if snapshot else []
        items = items[:1]
    else:
        channel = _channel(guild, topic)
        items = await posts(guild, channel, _snowflake(now - (DAY if TOPICS[topic].daily else 30 * DAY))) if channel else []
        items = list({item["name"]: item for item in items}.values())[::-1]
        items = items if TOPICS[topic].daily else items[:1]
    return message(guild, topic, items) if items else None


def status_text(guild):
    lines = ["# 🔔 Private Messages",
             "Members choose on the website what the bot writes to them privately. Everyone starts with "
             "everything off, and nothing is posted in a channel.", ""]
    for key, topic in TOPICS.items():
        chosen = count(guild.id, key)
        lines.append(f"{topic.emoji} **{topic.label}:** {'✅ On' if offered(guild.id, key) else '⏸️ Off'} · "
                     f"chosen by {chosen} member{'' if chosen == 1 else 's'}")
    lines += ["", f"News and deals: one message a day from {DIGEST_HOURS.start}:00 (Berlin). New events and giveaways: "
              "after 10 minutes, at most one message an hour.",
              "-# Turn a topic on only after the privacy text on the website covers it. "
              "**Preview** shows the message only to you."]
    return "\n".join(lines)
