"""Private, read-only My Events channel projection owned by the Host.

Event Manager's public list API remains the only event/ownership authority.
Never discover by channel name; pending remote operations fail closed.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time

import discord

from database import db, tenants
from hosts.gamerhq.event_cutover import owns_events
from services.discord_permissions import missing
from services.guild_channels import fetch_channels as _fetch_guild_channels

SKILL = "event-manager"
CHANNELS_ENABLED = False
_LOCKS = {}


def project(snapshot, *, now=None):
    """Only current owners with an open session or future schedule."""
    now = time.time() if now is None else now
    upcoming = {}
    for row in snapshot["occurrences"]:
        if row["status"] in ("scheduled", "active"):
            upcoming.setdefault(row["eventId"], []).append(row)
    result = {}
    seen = set()
    for event in snapshot["events"]:
        event_id = event["id"]
        if event_id in seen:
            raise ValueError("Duplicate event identity.")
        seen.add(event_id)
        owner = event.get("ownerId")
        if not isinstance(owner, str) or not owner.isascii() or not owner.isdecimal() or not 0 < int(owner) < 2**64:
            continue
        if event["status"] not in ("active", "paused"):
            continue
        config = event["config"]
        open_rows = [row for row in upcoming.get(event_id, ())
                     if row["startAt"] + row.get("configSnapshot", config)["durationMinutes"] * 60 > now]
        stamp = min((row["startAt"] for row in open_rows), default=None)
        if stamp is None:
            stamp = event.get("nextOccurrence")
            if type(stamp) is not int or stamp <= now:
                continue
        result.setdefault(int(owner), []).append((stamp, event_id, str(config["name"])[:100], event["status"]))
    return {owner: sorted(events) for owner, events in result.items()}


def prefix(guild_id):
    return f"my_events_channel:{guild_id}:"


def records(guild_id):
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        rows = conn.execute("SELECT key,value FROM settings WHERE key LIKE ? AND value != ''",
                            (prefix(guild_id) + "%",)).fetchall()
    result = {}
    for row in rows:
        state = json.loads(row["value"])
        owner = state["ownerId"]
        if type(owner) is not int or owner <= 0 or row["key"] != prefix(guild_id) + str(owner):
            raise ValueError("My Events stored identity is invalid.")
        if not isinstance(state.get("marker"), str) or not state["marker"].startswith("gamerhq-my-events:"):
            raise ValueError("My Events stored marker is invalid.")
        result[owner] = state
    return result


def save(guild_id, owner, state):
    tenants.require_guild(guild_id)
    db.set_setting(prefix(guild_id) + str(owner), json.dumps(state, sort_keys=True) if state else "")


# Discord's Create Guild Channel endpoint restricts overwrites to the bot's
# guild grants. MANAGE_ROLES overwrites require Administrator, even for a deny.
# Neither Manage Webhooks nor Administrator is a My Events dependency.
REQUIRED = ("view_channel", "send_messages", "read_message_history",
            "manage_channels", "manage_roles", "embed_links")


def restricted_owner(member):
    # Administrators bypass all channel overwrites anyway. A non-admin who
    # already holds these guild grants could alter privacy or post via a webhook.
    permissions = member.guild_permissions
    return not permissions.administrator and (permissions.manage_roles or permissions.manage_webhooks)


def overwrites(guild, member):
    visible = not restricted_owner(member)
    return {
        guild.default_role: discord.PermissionOverwrite(view_channel=False, send_messages=False,
            read_message_history=False, manage_channels=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
            manage_channels=True, embed_links=True),
        member: discord.PermissionOverwrite(view_channel=visible, read_message_history=visible,
            send_messages=False, manage_channels=False),
    }


def require_permissions(guild, parent):
    if (missing(guild.me.guild_permissions, REQUIRED)
            or missing(parent.permissions_for(guild.me), REQUIRED)):
        raise PermissionError("My Events requires the existing Core channel permissions.")


def definitely_rejected(error):
    # A client error is not equivalent to a timeout or unknown server outcome.
    return isinstance(error, discord.HTTPException) and error.status in (400, 401, 403, 404)


def acl_signature(values):
    return {target.id: tuple(value.value for value in overwrite.pair()) for target, overwrite in values.items()}


def locate(guild, parent, state, channels):
    marked = [c for c in channels if isinstance(c, discord.TextChannel) and c.topic == state["marker"]]
    bound = next((c for c in channels if c.id == state.get("channelId")), None)
    if len(marked) > 1 or (bound is not None and (len(marked) != 1 or marked[0].id != bound.id)):
        raise ValueError("My Events channel ownership is ambiguous or changed.")
    if state.get("channelId") and bound is None and marked:
        raise ValueError("My Events stored channel identity changed.")
    channel = bound or (marked[0] if marked else None)
    if channel is not None and (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
                                or channel.category_id != parent.id):
        raise ValueError("My Events channel parent or guild changed.")
    return channel


def render(events, marker):
    lines = []
    for stamp, _, name, status in events[:25]:
        safe = discord.utils.escape_markdown(discord.utils.escape_mentions(name))
        lines.append(f"• **{safe}** — <t:{stamp}:F>" + (" (paused)" if status == "paused" else ""))
    if len(events) > 25:
        lines.append(f"… and {len(events) - 25} more. Use /lfg manage for all events.")
    description = "\n".join(lines)
    embed = discord.Embed(title="My Events", description=description[:3900] +
        "\n\nUse /lfg manage to edit or manage your events.")
    embed.set_footer(text=marker)
    return embed


def owned_message(guild, message, marker):
    return message.author.id == guild.me.id and any(getattr(e.footer, "text", None) == marker for e in message.embeds)


async def retire(guild, parent, owner, state, channels):
    channel = locate(guild, parent, state, channels)
    if channel is None and state.get("creating"):
        raise ValueError("My Events creation outcome is uncertain; review required.")
    if channel is not None:
        state.update(channelId=channel.id, retiring=True, creating=False)
        save(guild.id, owner, state)
        try:
            await channel.delete(reason="Owner has no open events")
        except discord.NotFound:
            pass
    save(guild.id, owner, None)


async def publish(guild, parent, member, events, state, channels):
    owner = member.id
    if state and state.get("retiring"):
        # Complete previously requested retirement before creating a new generation.
        await retire(guild, parent, owner, state, channels)
        state = None
    state = state or {"ownerId": owner, "marker": "gamerhq-my-events:" + secrets.token_hex(24)}
    channel = locate(guild, parent, state, channels)
    expected = overwrites(guild, member)
    if channel is None:
        if state.get("creating"):
            raise ValueError("My Events creation outcome is uncertain; review required.")
        if restricted_owner(member):
            raise PermissionError("My Events owner has elevated channel-management permissions; review required.")
        require_permissions(guild, parent)
        state.update(creating=True, channelId=None, messageId=None, messagePending=False, digest=None)
        save(guild.id, owner, state)
        try:
            channel = await guild.create_text_channel("my-events", category=parent, topic=state["marker"],
                overwrites=expected, reason="Private event owner overview")
        except discord.HTTPException as error:
            if definitely_rejected(error):
                # If an earlier attempt reached Discord, adopt its exact marker
                # on the next pass instead of losing identity. If inventory
                # cannot be verified, keep the pending intent fail-closed.
                observed = await _fetch_guild_channels(guild)
                if not any(getattr(row, "topic", None) == state["marker"] for row in observed):
                    state["creating"] = False
                    save(guild.id, owner, state)
            raise
    if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
            or channel.topic != state["marker"] or channel.category_id != parent.id):
        raise ValueError("My Events channel identity could not be verified.")
    state.update(channelId=channel.id, creating=False)
    save(guild.id, owner, state)
    if acl_signature(channel.overwrites) != acl_signature(expected):
        await channel.edit(overwrites=expected, reason="Restore private My Events access")
        channel = await guild.fetch_channel(channel.id)
        if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
                or channel.topic != state["marker"] or channel.category_id != parent.id
                or acl_signature(channel.overwrites) != acl_signature(expected)):
            raise ValueError("My Events privacy could not be verified.")
    message = None
    if state.get("messageId"):
        try:
            message = await channel.fetch_message(state["messageId"])
        except discord.NotFound:
            state.update(messageId=None, messagePending=False)
        if message is not None and not owned_message(guild, message, state["marker"]):
            raise ValueError("My Events message ownership changed.")
    if message is None and state.get("messagePending"):
        matches = [m async for m in channel.history(limit=100) if owned_message(guild, m, state["marker"])]
        if len(matches) != 1:
            raise ValueError("My Events publication outcome is uncertain; review required.")
        message = matches[0]
    digest = hashlib.sha256(json.dumps(events, ensure_ascii=False).encode()).hexdigest()
    if message is None:
        state.update(messagePending=True, digest=None)
        save(guild.id, owner, state)
        message = await channel.send(embed=render(events, state["marker"]), allowed_mentions=discord.AllowedMentions.none())
    elif state.get("digest") != digest or state.get("messagePending"):
        await message.edit(embed=render(events, state["marker"]), allowed_mentions=discord.AllowedMentions.none())
    state.update(messageId=message.id, messagePending=False, digest=digest)
    save(guild.id, owner, state)


async def sync(runtime, guild):
    """Periodic authoritative projection, independent of public card authorization."""
    tenants.require_guild(guild.id)
    async with _LOCKS.setdefault(guild.id, asyncio.Lock()):
        if not (runtime.registry.contains(SKILL) and owns_events(guild.id)
                and await runtime.state.is_enabled(guild_id=guild.id, skill_id=SKILL)
                and runtime.manager.is_running(guild_id=guild.id, skill_id=SKILL)):
            return
        known = records(guild.id)
        snapshot = await runtime.call_management(guild_id=guild.id, skill_id=SKILL,
            contract_id="event-manager.list.v1", payload={})
        # Owner decision 2026-12-23: no private #my-events channel per owner; the
        # **My Events** button is enough. Existing channels are retired (only
        # bot-created, marker-verified ones) and no new ones are created.
        desired = project(snapshot) if CHANNELS_ENABLED else {}
        if not known and not desired:
            return
        raw = db.get_setting(f"managed_category:{guild.id}:events")
        if not raw or not raw.isdecimal() or guild.me is None:
            raise ValueError("My Events requires the mapped EVENTS category.")
        parent = await guild.fetch_channel(int(raw))
        if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id:
            raise ValueError("My Events parent identity could not be verified.")
        channels = await _fetch_guild_channels(guild)
        failure = None
        # Retire departed owners first; each owner is isolated from other failures.
        for owner in sorted(set(known) | set(desired), key=lambda value: (value in desired, value)):
            try:
                state = known.get(owner)
                member = guild.get_member(owner) if owner in desired else None
                if owner in desired and member is None:
                    try:
                        member = await guild.fetch_member(owner)
                    except discord.NotFound:
                        member = None
                if member is None:
                    if state:
                        await retire(guild, parent, owner, state, channels)
                    continue
                if member.guild.id != guild.id or member.id != owner or member.bot:
                    raise ValueError("My Events owner identity is invalid.")
                await publish(guild, parent, member, desired[owner], state, channels)
            except Exception as error:
                if failure is None:
                    failure = error
                logging.getLogger(__name__).warning("My Events reconciliation pending guild=%s error=%s",
                    guild.id, type(error).__name__ + (
                        f" status={error.status} code={error.code}" if isinstance(error, discord.HTTPException) else ""))
        if failure is not None:
            raise failure
