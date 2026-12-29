"""Host-owned public LFG projection; the Event Manager remains the domain authority.

One Discord message per event, showing its earliest open occurrence. Only verified
Host-authored cards may be edited/deleted. A pending send is never blindly retried.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import hashlib
import json
import time

import discord

from database import db, tenants
from hosts.gamerhq.event_cutover import owns_events
from services.event_chat_topic import is_skill_topic

SKILL = "event-manager"
_LOCKS = {}


def guild_lock(guild_id):
    return _LOCKS.setdefault(guild_id, asyncio.Lock())


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def card_token(guild_id, event_id):
    return _digest([guild_id, event_id])[:32]


def prefix(guild_id):
    return f"public_lfg_card:{guild_id}:"


def key(guild_id, event_id):
    return prefix(guild_id) + card_token(guild_id, event_id)


def load(guild_id, event_id):
    tenants.require_guild(guild_id)
    raw = db.get_setting(key(guild_id, event_id))
    return json.loads(raw) if raw else None


def records(guild_id):
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        rows = conn.execute("SELECT key,value FROM settings WHERE key LIKE ? AND value != ''",
                            (prefix(guild_id) + "%",)).fetchall()
    result = {}
    for row in rows:
        state = json.loads(row["value"])
        event_id = state["eventId"]
        if row["key"] != key(guild_id, event_id):
            raise ValueError("Public LFG card identity is inconsistent.")
        result[event_id] = state
    return result


def save(guild_id, event_id, state):
    tenants.require_guild(guild_id)
    db.set_setting(key(guild_id, event_id), json.dumps(state, sort_keys=True) if state else "")


@dataclass(frozen=True)
class PublicCard:
    event_id: str
    title: str
    game: str
    description: str
    owner_id: str
    start_at: int
    registered: int
    capacity: int
    recurring: bool
    application_required: bool = False
    official: bool = False
    voice_channel_id: int | None = None
    cohost_ids: tuple = ()
    languages: tuple = ()


def project(snapshot, *, now=None):
    """Never return private, paused, deleted or expired occurrences."""
    now = time.time() if now is None else now
    events, occurrences = snapshot["events"], snapshot["occurrences"]
    if not isinstance(events, list) or not isinstance(occurrences, list):
        raise ValueError("Invalid Event Manager list response.")
    upcoming = {}
    for row in occurrences:
        if row["status"] in ("scheduled", "active"):
            upcoming.setdefault(row["eventId"], []).append(row)
    cards = {}
    seen = set()
    for event in events:
        event_id = event["id"]
        if not isinstance(event_id, str) or not event_id or event_id in seen:
            raise ValueError("Invalid or duplicate event identity.")
        seen.add(event_id)
        config = event["config"]
        if event["status"] != "active" or config["visibility"] != "public":
            continue
        sessions = [row for row in upcoming.get(event_id, ())
                    if row["startAt"] + row.get("configSnapshot", config)["durationMinutes"] * 60 > now]
        if not sessions:
            continue
        row = min(sessions, key=lambda value: value["startAt"])
        capacity = config["maxPlayers"]
        if type(capacity) is not int or capacity < 1 or type(row["startAt"]) is not int:
            raise ValueError("Invalid public event capacity or occurrence.")
        cards[event_id] = PublicCard(event_id, str(config["name"])[:100], str(config.get("game") or "")[:100],
            str(config.get("description") or "")[:500], str(event.get("ownerId") or ""),
            row["startAt"], len(set(row["participants"])), capacity, config.get("kind") != "once",
            application_required=config.get("participationMode") == "application_required", official=event.get("official") is True)
    return cards


def marker(guild_id, event_id):
    return "GamerHQ LFG • " + card_token(guild_id, event_id)


def controls(guild_id, card):
    token = card_token(guild_id, card.event_id)
    view = discord.ui.View(timeout=None)
    for action, label, style in (
        ("apply", "Apply", discord.ButtonStyle.success) if card.application_required else ("join", "Join", discord.ButtonStyle.success),
        ("leave", "Leave", discord.ButtonStyle.secondary),
        ("details", "Details", discord.ButtonStyle.secondary),
        ("share", "Share", discord.ButtonStyle.secondary),
    ):
        view.add_item(discord.ui.Button(label=label, style=style,
            custom_id=f"gamerhq:lfg-card:{action}:{token}:{card.start_at}",
            disabled=action in ("join", "apply") and card.registered >= card.capacity))
    if card.voice_channel_id:
        # Only players get the voice (checked on click), so no public link here.
        view.add_item(discord.ui.Button(label="Join Voice", emoji="🔊", style=discord.ButtonStyle.secondary,
            custom_id=f"gamerhq:lfg-card:voice:{token}:{card.start_at}"))
    return view


def _safe(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value))


def render(guild_id, card):
    embed = discord.Embed(title=_safe(card.title), description=_safe(card.description) or None)
    if card.official:
        embed.add_field(name="Event type", value="🏆 Official GamerHQ Event", inline=False)
    if card.game:
        from services.game_websites import linked
        embed.add_field(name="Game", value=linked(card.game, _safe(card.game)))
    if card.languages:
        from services.event_languages import label
        embed.add_field(name="Language", value=label(card.languages))
    from services.event_cohosts import mentions
    hosts = mentions(card.owner_id, card.cohost_ids)
    if hosts:
        embed.add_field(name="Organizer" if len(hosts) == 1 else "Hosts", value=", ".join(hosts))
    embed.add_field(name="Date", value=f"<t:{card.start_at}:F> · <t:{card.start_at}:R>\n"
                    "-# Shown in your own time zone.", inline=False)
    if card.voice_channel_id:
        embed.add_field(name="Voice", value=f"🔊 <#{card.voice_channel_id}>")
    embed.add_field(name="Players", value=f"{card.registered} / {card.capacity}")
    embed.add_field(name="Schedule", value="Recurring" if card.recurring else "One-time")
    if card.application_required:
        embed.add_field(name="Participation", value="Application Required")
    # Owner wish 2026-12-20: no technical "GamerHQ LFG • <id>" footer for members.
    # Ownership is proven by the card's own button IDs (see owned_message).
    return embed


def _custom_ids(message):
    for row in getattr(message, "components", None) or ():
        for child in getattr(row, "children", None) or (row,):
            value = getattr(child, "custom_id", None)
            if isinstance(value, str):
                yield value


def owned_message(guild, message, event_id):
    if guild.me is None or message.author.id != guild.me.id:
        return False
    if any(getattr(embed.footer, "text", None) == marker(guild.id, event_id) for embed in message.embeds):
        return True  # cards posted before 2026-12-20 still carry the footer
    token = card_token(guild.id, event_id)
    return any(value.startswith("gamerhq:lfg-card:") and value.split(":")[3:4] == [token]
               for value in _custom_ids(message))


def public_allowed(guild_id):
    try:
        policy = json.loads(db.get_setting(f"skill_resources:{guild_id}:{SKILL}") or "{}")
        return isinstance(policy, dict) and policy.get("allowPublic") is True
    except (TypeError, ValueError):
        return False


async def destination(guild):
    raw = db.get_setting(f"managed_channel:{guild.id}:public-events")
    if not raw or not raw.isdecimal():
        return None
    channel = await guild.fetch_channel(int(raw))
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise ValueError("Public LFG destination identity could not be verified.")
    with db.connect() as conn:
        skill_owned = conn.execute("SELECT 1 FROM skill_managed_resources WHERE guild_id=? "
            "AND json_extract(state_json,'$.channelId')=? LIMIT 1", (guild.id, channel.id)).fetchone()
    if skill_owned or is_skill_topic(channel.topic):
        raise ValueError("Public LFG destination is Skill-owned.")
    if channel.nsfw or guild.me is None or channel.category_id is None:
        raise ValueError("Public LFG destination is not a verified public board.")
    events_id = db.get_setting(f"managed_category:{guild.id}:events")
    if not events_id or events_id != str(channel.category_id):
        raise ValueError("Public Events must use the mapped EVENTS category.")
    parent = await guild.fetch_channel(channel.category_id)
    if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id:
        raise ValueError("Public LFG parent identity could not be verified.")
    everyone = guild.default_role
    parent_rights = parent.overwrites_for(everyone)
    if parent_rights.view_channel is False or parent_rights.read_message_history is False:
        raise ValueError("Public LFG parent restricts public access.")
    rights = channel.permissions_for(everyone)
    bot_rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.read_message_history and bot_rights.view_channel
            and bot_rights.read_message_history and bot_rights.send_messages and bot_rights.embed_links):
        raise ValueError("Public LFG board permissions require review.")
    return channel


async def _message(guild, channel, event_id, state):
    if state.get("messageId"):
        try:
            message = await channel.fetch_message(state["messageId"])
        except discord.NotFound:
            return None
        if not owned_message(guild, message, event_id):
            raise ValueError("Stored public LFG message is not verified as Host-owned.")
        return message
    if state.get("pending"):
        matches = [message async for message in channel.history(limit=100)
                   if owned_message(guild, message, event_id)]
        if len(matches) != 1:
            raise ValueError("Public LFG publication outcome is uncertain; manual review required.")
        return matches[0]
    return None


async def retire(guild, event_id, state):
    """Remove only our verified card, never the event chat or member content."""
    try:
        from services import event_game_link
        await event_game_link.retire(guild, event_id)
    except Exception:
        pass  # the copy is cosmetic; the real card below is what matters
    try:
        channel = await guild.fetch_channel(state["channelId"])
    except discord.NotFound:
        save(guild.id, event_id, None)
        return
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise ValueError("Stored public LFG channel identity is invalid.")
    message = await _message(guild, channel, event_id, state)
    if message is not None:
        try:
            await message.delete()
        except discord.NotFound:
            pass
    save(guild.id, event_id, None)


async def publish(guild, channel, card, state=None):
    event_id = card.event_id
    if state and state["channelId"] != channel.id:
        await retire(guild, event_id, state)
        state = None
    state = state or {"eventId": event_id, "channelId": channel.id}
    message = await _message(guild, channel, event_id, state)
    projection = asdict(card)
    if not card.application_required:
        projection.pop("application_required")
    if not card.official:
        projection.pop("official")
    projection["footer"] = 0  # cards without footer: every existing card is edited once
    if not card.cohost_ids:
        projection.pop("cohost_ids")
    else:
        projection["cohost_ids"] = list(card.cohost_ids)
    if not card.languages:
        projection.pop("languages")  # unchanged cards keep their digest
    from services.game_websites import website
    if website(card.game):
        projection["game_url"] = website(card.game)  # a new or changed link edits the card once
    if not card.voice_channel_id:
        projection.pop("voice_channel_id")
    else:
        projection["voice_controls"] = 2  # Join Voice became a player-only button

    fingerprint = _digest(projection)
    if message is None:
        state.update(messageId=None, pending=True, digest=None)
        save(guild.id, event_id, state)
        message = await channel.send(embed=render(guild.id, card), view=controls(guild.id, card),
                                     allowed_mentions=discord.AllowedMentions.none())
    elif state.get("digest") != fingerprint or state.get("pending"):
        await message.edit(embed=render(guild.id, card), view=controls(guild.id, card),
                           allowed_mentions=discord.AllowedMentions.none())
    updated = {"eventId": event_id, "channelId": channel.id, "messageId": message.id,
               "pending": False, "digest": fingerprint, "startAt": card.start_at}
    if updated != state:
        save(guild.id, event_id, updated)


def with_voice_places(guild, cards):
    """Attach the Host-only extras: fixed voice place, co-hosts and languages."""
    from dataclasses import replace
    from services import event_voice_place, event_cohosts, event_languages
    result = {}
    for event_id, card in cards.items():
        place = event_voice_place.resolve(guild, event_id)
        card = replace(card, voice_channel_id=place.id) if place else card
        cohosts = tuple(event_cohosts.get(guild.id, event_id))
        card = replace(card, cohost_ids=cohosts) if cohosts else card
        result[event_id] = event_languages.attach(guild.id, card)
    return result


async def _game_copy(guild, card):
    """Best effort: a copy of the card in the linked game's channel (never blocks the board)."""
    from services import event_game_link
    try:
        state = load(guild.id, card.event_id)
        if not state or not state.get("messageId"):
            return
        url = f"https://discord.com/channels/{guild.id}/{state['channelId']}/{state['messageId']}"
        await event_game_link.sync(guild, card, render(guild.id, card), url)
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning("Game channel event copy pending guild=%s error=%s",
                                            guild.id, type(error).__name__)


def _streamer_events(guild, cards):
    """Best effort: streamer cards link the streamer's next event (never blocks the board)."""
    from services import streamer_area
    try:
        streamer_area.remember_events(guild, cards, records(guild.id) if cards else {})
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning("Streamer card events pending guild=%s error=%s",
                                            guild.id, type(error).__name__)


class PublicCardSyncBlocked(ValueError):
    """Safe, actionable public projection failure."""


async def sync(runtime, guild, *, only_event_id=None):
    """Converge public projection; a manual event sync verifies its own card."""
    async with guild_lock(guild.id):
        known = records(guild.id)
        enabled = (runtime.registry.contains(SKILL) and owns_events(guild.id)
                   and await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
                   and runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)
                   and public_allowed(guild.id))
        if not enabled:
            if only_event_id is not None:
                raise PublicCardSyncBlocked("Public event publication is not enabled. Review Event Manager settings.")
            for event_id, state in known.items():
                await retire(guild, event_id, state)
            _streamer_events(guild, ())
            return
        snapshot = await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
            contract_id="event-manager.list.v1", payload={})
        desired = with_voice_places(guild, project(snapshot))
        if only_event_id is not None:
            known = {key: value for key, value in known.items() if key == only_event_id}
            desired = {key: value for key, value in desired.items() if key == only_event_id}
        for event_id in known.keys() - desired.keys():
            await retire(guild, event_id, known[event_id])
        if not desired:
            if only_event_id is None:
                _streamer_events(guild, ())
            return "NO_OPEN_OCCURRENCE"
        channel = await destination(guild)
        if channel is None:
            raise PublicCardSyncBlocked("The managed Public Events board is missing. Ask the owner to review EVENTS setup.")
        # Owner 2026-12-22: every event card, streamer slots included, is in #events.
        # A card still in #streamer-events moves over with this publish.
        for event_id, card in desired.items():
            await publish(guild, channel, card, known.get(event_id))
            await _game_copy(guild, card)
        if only_event_id is None:
            _streamer_events(guild, desired.values())
        return "PUBLISHED"


async def before_private_update(runtime, guild_id, payload):
    """Called under guild_lock before the portable API can commit private visibility.

    Failure to remove a public card blocks the visibility change rather than leaving
    its now-private details published. Invalid/rejected updates can be republished
    from the still-public authoritative snapshot on the next pass.
    """
    event_id = payload.get("eventId")
    if payload.get("visibility") != "public" and isinstance(event_id, str):
        state = load(guild_id, event_id)
        if state:
            await retire(runtime._guild(guild_id), event_id, state)


def resolve_control(guild, channel, message, token, start_at):
    if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
            or str(channel.id) not in {db.get_setting(f"managed_channel:{guild.id}:public-events"),
                                       db.get_setting(f"managed_channel:{guild.id}:streamer-events")}):
        return None
    for event_id, state in records(guild.id).items():
        if (card_token(guild.id, event_id) == token and state.get("channelId") == channel.id
                and state.get("messageId") == message.id and not state.get("pending")
                and state.get("startAt") == start_at and owned_message(guild, message, event_id)):
            return event_id, state["startAt"]
    return None
