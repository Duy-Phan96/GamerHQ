"""Dispatch due native reminders from the existing event projection loop."""
import logging
import re
import sqlite3
import time

import discord

from database import db, tenants
from hosts.gamerhq.event_cutover import owns_events
from hosts.gamerhq.skill_resources import event_reminder_identity, event_invitation_identity, event_card_id
from cogs.event_editor import safe

SKILL = "event-manager"
CONTRACTS = frozenset(("event-manager.reminders-due.v1", "event-manager.reminder-claim.v1"))
FIELDS = ("eventId", "startAt", "eventRevision", "occurrenceRevision")
PROJECTION = FIELDS + ("name", "voiceEnabled", "card", "sendBefore")
MAX_DISPATCHES = 25
DISPATCH_BUDGET_SECONDS = 8
log = logging.getLogger(__name__)


def canonical_id(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None and int(value) < 2**64


async def call(runtime, guild, operation, payload):
    return await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
        contract_id=f"event-manager.{operation}.v1", payload=payload)


async def verified_card(guild, item):
    card = item.get("card")
    if (not isinstance(card, dict) or card.get("resourceKey") != "event:" + item["eventId"]
            or not canonical_id(card.get("channelId")) or not canonical_id(card.get("messageId"))):
        return None
    try:
        channel = await guild.fetch_channel(int(card["channelId"]))
        if not isinstance(channel, discord.TextChannel) or channel.id != int(card["channelId"]):
            return None
        message = await channel.fetch_message(int(card["messageId"]))
        if message.id != int(card["messageId"]) or not event_reminder_identity(
                channel, message, guild_id=guild.id, event_id=item["eventId"]):
            return None
        if item["voiceEnabled"] and not any(
                getattr(component, "label", None) == "Join Event Voice"
                and getattr(component, "custom_id", None) == event_card_id(channel.topic, "voice")
                for row in message.components for component in row.children):
            return None
        return channel, message
    except (discord.HTTPException, TimeoutError, OSError):
        return None


def dm_key(guild_id, member_id):
    return f"event_dm_reminders_off:{guild_id}:{member_id}"


def dm_enabled(guild_id, member_id):
    """Members can turn personal reminder DMs off (owner wish 2026-12-20); default on."""
    try:
        return db.get_setting(dm_key(guild_id, member_id)) != "1"
    except sqlite3.Error:
        return True


def set_dm_enabled(guild_id, member_id, enabled):
    tenants.require_guild(guild_id)
    db.set_setting(dm_key(guild_id, member_id), "" if enabled else "1")


def public_card_url(guild, event_id):
    """Link to the verified public event card, the fallback for events without a private chat."""
    from services import public_event_cards
    try:
        state = public_event_cards.load(guild.id, event_id)
    except (TypeError, ValueError, sqlite3.Error):
        return None
    if not state or state.get("pending") or not state.get("messageId") or not state.get("channelId"):
        return None
    return f"https://discord.com/channels/{guild.id}/{state['channelId']}/{state['messageId']}"


def message_content(item, guild, destination, place=None, public_url=None, personal=False):
    verb = "Started" if time.time() >= item["startAt"] else "Starts"
    text = (f"**Event reminder: {safe(item['name'], 100)}**\n{verb} <t:{item['startAt']}:R> · <t:{item['startAt']}:F>"
            " (your local time).")
    view = discord.ui.View()
    if place is not None:
        from services import event_voice_place
        text += f"\nWe meet in the voice channel **{safe(place.name, 100)}**. Use **Join Voice** below."
        view.add_item(discord.ui.Button(label="Join Voice", emoji="🔊", url=event_voice_place.url(guild.id, place.id)))
    if destination:
        channel, message = destination
        url = f"https://discord.com/channels/{guild.id}/{channel.id}/{message.id}"
        if place is None:
            text += ("\nOpen the event chat and choose **Join Event Voice** when you're ready."
                     if item["voiceEnabled"] else "\nOpen the event chat for details.")
        view.add_item(discord.ui.Button(label="Open Event Chat", url=url))
    elif public_url:
        if place is None:
            text += ("\nOpen the event and choose **Join Event Voice** when you're ready."
                     if item["voiceEnabled"] else "\nOpen the event for details.")
        view.add_item(discord.ui.Button(label="Open Event", url=public_url))
    elif place is None:
        text += "\nOpen **My Events** in the server to find your event."
    if personal:
        # Owner wish 2026-12-20: say how to stop these DMs, with the way there.
        where = ("the event chat → **Manage**" if destination else
                 "the event card → **Details** → **My Options**" if public_url else "**My Events**")
        text += f"\n-# Don't want reminder DMs? Turn them off with **DM Reminder** in {where}."
    return text, (view if view.children else None)


async def dispatch(runtime, guild, item, target, destination, place=None, public_url=None):
    if target == "chat":
        if destination is None:
            return False  # no reservation; try once the actual card is ready
        recipient, message = destination
        bot = guild.me
        if bot is None:
            return False
        rights = recipient.permissions_for(bot)
        if not (rights.view_channel and rights.send_messages and rights.read_message_history):
            return False
    else:
        if not canonical_id(target):
            return False
        recipient = await guild.fetch_member(int(target))
        if recipient.id != int(target) or recipient.guild.id != guild.id or recipient.bot:
            return False
        if destination and not event_invitation_identity(destination[0], recipient,
                guild_id=guild.id, event_id=item["eventId"]):
            destination = None
    payload = {key: item[key] for key in FIELDS} | {"target": target}
    claim = await call(runtime, guild, "reminder-claim", payload)
    if (claim.get("sendAuthorized") is not True or claim.get("target") != target
            or any(claim.get(key) != item.get(key) for key in PROJECTION)
            or type(item.get("sendBefore")) is not int or time.time() >= item["sendBefore"]):
        return False
    # Fresh domain claim and synchronous ownership/ACL checks immediately
    # before dispatch. Discord delivery cannot be atomic with the domain CAS.
    if destination and not event_reminder_identity(destination[0], destination[1],
            guild_id=guild.id, event_id=item["eventId"]):
        if target == "chat":
            return False
        destination = None
    if destination and target != "chat" and not event_invitation_identity(destination[0], recipient,
            guild_id=guild.id, event_id=item["eventId"]):
        destination = None
    text, view = message_content(item, guild, destination, place, public_url, personal=target != "chat")
    await recipient.send(text, view=view, allowed_mentions=discord.AllowedMentions.none())
    return True


async def sync(runtime, guild):
    tenants.require_guild(guild.id)
    if (guild.unavailable or not runtime.registry.contains(SKILL) or not owns_events(guild.id)
            or not await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
            or not runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)):
        return
    exposed = {api.id for api in runtime.registry.get(SKILL).manifest.management_apis.exposes}
    if not CONTRACTS <= exposed:
        return
    snapshot = await call(runtime, guild, "reminders-due", {})
    # Each recipient has its own durable reservation. A failed DM never
    # prevents other participants or chat reminders, and is not resent.
    remaining = MAX_DISPATCHES
    deadline = time.monotonic() + DISPATCH_BUDGET_SECONDS
    for item in snapshot["reminders"]:
        if remaining <= 0 or time.monotonic() >= deadline:
            return
        if type(item.get("sendBefore")) is not int or time.time() >= item["sendBefore"]:
            continue
        destination = await verified_card(guild, item)
        from services import event_voice_place
        place = event_voice_place.resolve(guild, item["eventId"])
        public_url = public_card_url(guild, item["eventId"])
        for target in item["targets"]:
            if remaining <= 0 or time.monotonic() >= deadline:
                return
            if time.time() >= item["sendBefore"]:
                break
            if target == "chat" and destination is None:
                continue
            if target != "chat" and not dm_enabled(guild.id, target):
                continue
            remaining -= 1
            try:
                await dispatch(runtime, guild, item, target, destination, place, public_url)
            except Exception as error:
                log.warning("Event reminder dispatch unconfirmed guild=%s error=%s", guild.id, type(error).__name__)
