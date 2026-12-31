"""Discord interaction adapter for the installed Event Manager's public API.

No Event persistence, recurrence or participant policy is implemented here.
Host authorization and rendering wrap the Skill-owned management operations.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, timedelta
import re
import logging
import time

from database import db
from services.tenant_routing import add_shared_entry_view
from hosts.gamerhq.skill_resources import (event_channel_identity, event_voice_identity,
    event_invitation_identity, event_voice_departure_identity)
from hosts.gamerhq.event_voice_observations import DEPARTURE_GRACE_SECONDS
from skill_runtime import ManagementConflictError
from skill_runtime.runtime.management_router import SkillManagementConflictError, SkillManagementError
from cogs.event_navigation import EventPicker, EventActions, ConfirmEventChange, session_open, EVENT_MENU_NAMES
from cogs.event_attendance import AttendanceView, InvitationView, LeaveMembershipView

import discord
# Imported at cog load so its PROCESS_STARTED marks this bot process start.
from services import event_claim_recovery
from discord import app_commands
from discord.ext import commands, tasks
from services.tenant_routing import tenant_cycle
from database import tenants
from services import public_event_cards, my_event_channels

from cogs.event_editor import SkillEventEditor, safe
from cogs.event_applications import (APPLICATION_OPERATIONS, NOTIFICATION_OPERATIONS,
    supports_applications, editor_policy, open_application, show_review, MyApplicationsEntry)

SKILL = "event-manager"
INVITE_NOTIFICATION_OPERATIONS = frozenset(("invite-notification-claim", "invite-notification-result"))
UNKNOWN_CHANNEL = 10003


def public_share_link(guild, channel, message):
    """Call only after public-card identity and current projection validation."""
    identifiers = (guild.id, channel.id, message.id)
    if any(type(value) is not int or not 0 < value < 2**64 for value in identifiers):
        raise ValueError("This public event link is unavailable.")
    if message.guild is None or message.guild.id != guild.id or message.channel.id != channel.id:
        raise ValueError("This public event link is unavailable.")
    return "https://discord.com/channels/" + "/".join(str(value) for value in identifiers)


def can_manage(member, event):
    """Owner, admins and the event team manage events (owner 2026-12-21).

    Official events use the Event Manager skill's actor-scoped answer, which
    the Host authority grants to the same event team.
    """
    if event.get("official") is True:
        return event.get("canManageOfficial") is True
    rights = member.guild_permissions
    return bool(rights.administrator or rights.manage_guild or str(member.id) == event.get("ownerId")
                or is_event_manager(member))


def is_event_manager(member):
    """Holds the owner-reviewed Event Manager role (by ID). Never Staff."""
    guild = getattr(member, "guild", None)
    if guild is None or getattr(member, "bot", False):
        return False
    from services import team_recruitment_roles as roles
    bound = roles.mapping(guild, roles.EVENT)
    return bool(isinstance(bound, dict) and type(bound.get("role_id")) is int
                and roles.holds(member, bound["role_id"]))


def can_view(member, event):
    return can_manage(member, event) or event["config"]["visibility"] == "public" or str(member.id) in event["members"]


def supports_official(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if registry is None or not registry.contains(SKILL):
        return False
    exposed = {api.id for api in registry.get(SKILL).manifest.management_apis.exposes}
    return all(f"event-manager.{name}.v1" in exposed for name in
               ("official-mine", "official-reassign-preview", "official-reassign"))


def supports_event_voice(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and registry.contains(SKILL) and any(
        api.id in ("event-manager.voice-join.v1", "event-manager.event-voice-join.v1") for api in registry.get(SKILL).manifest.management_apis.exposes))


def supports_event_scoped_voice(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and registry.contains(SKILL) and any(
        api.id == "event-manager.event-voice-join.v1"
        for api in registry.get(SKILL).manifest.management_apis.exposes))


async def send_voice_place(interaction, member, place):
    """Fixed meeting place: an existing (non-private) voice channel such as Chill Lounge."""
    guild = interaction.guild
    if not place.permissions_for(member).connect:
        raise PermissionError("You can't join this event's voice channel. Ask a moderator.")
    source = getattr(getattr(member, "voice", None), "channel", None)
    if source is not None and source.id == place.id:
        return await interaction.followup.send(f"You are already in <#{place.id}>.", ephemeral=True,
                                               allowed_mentions=discord.AllowedMentions.none())
    if (source is not None and source.guild.id == guild.id and guild.me is not None
            and source.permissions_for(guild.me).move_members and place.permissions_for(guild.me).move_members):
        try:
            await member.move_to(place, reason="Participant requested Join Event Voice")
            return await interaction.followup.send(f"You were moved to <#{place.id}>.", ephemeral=True,
                                                   allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, TimeoutError, OSError):
            pass
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Join Voice", url=f"https://discord.com/channels/{guild.id}/{place.id}"))
    await interaction.followup.send(f"This event meets in <#{place.id}>.", view=view, ephemeral=True,
                                   allowed_mentions=discord.AllowedMentions.none())


def _session_row(result, start_at):
    return next((row for row in result.get("history", {}).get("occurrences", ())
                 if row.get("startAt") == start_at), None)


def _takes_part(member, state, row):
    actor = str(member.id)
    if actor in state.get("revokedAccess", ()):
        return False
    return (actor == state.get("ownerId") or can_manage(member, state)
            or bool(row and actor in row.get("participants", ())))


async def public_card_voice(interaction, event_id, start_at):
    """Join Voice on the public card: only for players of this session (owner wish 2026-12-20)."""
    result = await call(interaction, "get", {"eventId": event_id})
    state = result["state"]
    if not _takes_part(interaction.user, state, _session_row(result, start_at)):
        return await interaction.followup.send(
            "Join the event first with **Join** on the card, then you can enter its voice channel.",
            ephemeral=True)
    from services import event_voice_place
    place = event_voice_place.resolve(interaction.guild, event_id)
    if place is not None:
        member = await interaction.guild.fetch_member(interaction.user.id)
        return await send_voice_place(interaction, member, place)
    await join_event_voice(interaction, event_id)


class EventDetailsView(discord.ui.View):
    def __init__(self, cog, actor_id, event_id, *, joined=True):
        super().__init__(timeout=600)
        self.cog, self.actor_id, self.event_id = cog, actor_id, event_id
        if not joined:
            # Owner wish 2026-12-20: visible but greyed out until the member joins.
            self.manage.disabled = True
            self.manage.label = "My Options (join first)"

    async def interaction_check(self, interaction):
        return interaction.user.id == self.actor_id

    @discord.ui.button(label="My Options", emoji="⚙️", style=discord.ButtonStyle.secondary)
    async def manage(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            await self.cog.action(interaction, self.event_id, "manage")
        except (ValueError, PermissionError, ManagementConflictError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True)


def details_embed(guild, state, row, start_at, place=None):
    config = state["config"]
    embed = discord.Embed(title=safe(config["name"], 200),
                          description=safe(config.get("description") or "", 4000) or "No description yet.",
                          colour=discord.Colour.blurple())
    from services import event_cohosts
    hosts = event_cohosts.mentions(state.get("ownerId"), event_cohosts.get(guild.id, state["id"]))
    if hosts:
        embed.add_field(name="Host" if len(hosts) == 1 else "Hosts", value=", ".join(hosts))
    if config.get("game"):
        from services.game_websites import linked
        embed.add_field(name="Game", value=linked(config["game"], safe(config["game"], 100)))
    from services import event_languages
    spoken = event_languages.label(event_languages.for_state(guild.id, state))
    if spoken:
        embed.add_field(name="Language", value=spoken)
    embed.add_field(name="Next session", value=f"<t:{start_at}:F>\n<t:{start_at}:R> · your time zone", inline=False)
    recurring = config.get("kind") == "recurring"
    embed.add_field(name="Type", value="🔁 Recurring event" if recurring else "📅 One-time event")
    if state.get("summary"):
        embed.add_field(name="Schedule", value=safe(state["summary"], 300), inline=False)
    if place is not None:
        embed.add_field(name="Voice", value=f"🔊 <#{place.id}>")
    elif config.get("voiceEnabled"):
        embed.add_field(name="Voice", value="A voice channel opens when the first player joins. "
                                                    "Everyone sees it, only players can enter.")
    players = list((row or {}).get("participants", ()))
    shown = " ".join(f"<@{p}>" for p in players[:20] if str(p).isdecimal()) or "Nobody yet. Be the first!"
    embed.add_field(name=f"Players ({len(players)}/{config['maxPlayers']})", value=shown, inline=False)
    embed.set_footer(text="Press Join on the card to take part. Players get a reminder before it starts "
                          "and can use My Options.")
    return embed


async def send_event_details(cog, interaction, event_id, start_at):
    """Details tells members about the event; options only for people who take part."""
    result = await call(interaction, "get", {"eventId": event_id})
    state = result["state"]
    if state["status"] != "active" or state["config"]["visibility"] != "public":
        raise ValueError("This event is no longer publicly available.")
    row = _session_row(result, start_at)
    from services import event_voice_place
    place = event_voice_place.resolve(interaction.guild, event_id)
    member_of = _takes_part(interaction.user, state, row) or str(interaction.user.id) in state.get("members", ())
    view = EventDetailsView(cog, interaction.user.id, event_id, joined=member_of)
    await interaction.followup.send(embed=details_embed(interaction.guild, state, row, start_at, place),
                                   view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def join_event_voice(interaction, event_id):
    """A persistent card is only an entry point, not participation authority."""
    guild = interaction.guild
    if not supports_event_voice(interaction):
        raise ValueError("Event voice requires a compatible Event Manager update.")
    if not isinstance(interaction.user, discord.Member):
        raise PermissionError("Use this event as a current server member.")
    member = await guild.fetch_member(interaction.user.id)
    if member.id != interaction.user.id or member.guild.id != guild.id or member.bot:
        raise PermissionError("Use this event as a current server member.")
    result = await call(interaction, "get", {"eventId": event_id})
    state = result["state"]
    if state.get("id") != event_id or state["status"] != "active":
        raise ValueError("This event is not active.")
    from services import event_voice_place
    place = event_voice_place.resolve(guild, event_id)
    if place is not None:
        return await send_voice_place(interaction, member, place)
    if state["config"].get("voiceEnabled") is not True:
        raise ValueError("Event voice is off. Ask the host to enable Temporary voice channel in Event Settings.")
    scoped = supports_event_scoped_voice(interaction)
    await require_event_ready(interaction, public=state["config"]["visibility"] == "public", voice_join=True)
    if scoped:
        joined = await call(interaction, "event-voice-join",
                            {"eventId": event_id, "eventRevision": state["revision"]})
        key = f"voice:{event_id}"
        valid_session = "startAt" not in joined
    else:
        session = state.get("nextSession") or {}
        row = next((row for row in result.get("history", {}).get("occurrences", ())
                    if row["startAt"] == session.get("startAt")), None)
        if not row or not session_open(row, state):
            raise ValueError("There is no available voice session for this event.")
        joined = await call(interaction, "voice-join", {"eventId": event_id, "startAt": row["startAt"],
                             "eventRevision": state["revision"], "occurrenceRevision": row["revision"]})
        key = f"voice:{event_id}:{row['startAt']}"
        valid_session = joined.get("startAt") == row["startAt"]
    channel_id = joined.get("channelId")
    if (joined.get("eventId") != event_id or not valid_session
            or joined.get("resourceKey") != key or not isinstance(channel_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", channel_id) or int(channel_id) >= 2**64
            or type(joined.get("joinGraceUntil")) is not int):
        raise ValueError("The event voice resource could not be verified.")
    channel = await guild.fetch_channel(int(channel_id))
    member = await guild.fetch_member(member.id)
    if (member.id != interaction.user.id or getattr(channel, "id", None) != int(channel_id)
            or time.time() >= joined["joinGraceUntil"]
            or not event_voice_identity(channel, member, guild_id=guild.id, key=key)):
        raise PermissionError("Your event voice access could not be verified.")
    source = getattr(getattr(member, "voice", None), "channel", None)
    message = None
    if source is not None and source.guild.id == guild.id and guild.me is not None:
        if source.id == channel.id:
            message = f"You are already in <#{channel.id}>."
        elif (source.permissions_for(guild.me).move_members
                and channel.permissions_for(guild.me).move_members
                and channel.permissions_for(guild.me).connect):
            try:
                await member.move_to(channel, reason="Participant requested Join Event Voice")
                message = f"You were moved to <#{channel.id}>."
            except (discord.HTTPException, TimeoutError, OSError):
                pass  # The verified private link remains a recovery path.
    if message is not None:
        return await interaction.followup.send(message, ephemeral=True,
                                               allowed_mentions=discord.AllowedMentions.none())
    # Discord requires a native join for a user not already in voice.
    # Offer the verified channel mention and a link-button fallback privately.
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Join Voice", url=f"https://discord.com/channels/{guild.id}/{channel.id}"))
    await interaction.followup.send(f"Join <#{channel.id}> using Discord's Join Voice control.",
                                   view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def official_policy(interaction, described=None):
    if not supports_official(interaction):
        return None
    result = described if described is not None else await call(interaction, "describe", {})
    policy = result.get("officialPolicy")
    return policy if isinstance(policy, dict) and policy.get("version") == 1 and policy.get("canCreate") is True else None


def supports_attendance(interaction):
    registry = interaction.client.skill_runtime.registry
    return registry.contains(SKILL) and any(api.id == "event-manager.attendance-plan.v1"
        for api in registry.get(SKILL).manifest.management_apis.exposes)


# Host-only transport outcomes. The Skill's persisted notification state and
# boolean receipt remain unchanged; these counts describe the current attempt.
INVITE_DELIVERY_OUTCOMES = ("delivered", "blocked", "rejected", "skipped", "unconfirmed")


async def _send_member_notice(member, message, **kwargs):
    try:
        await member.send(message, allowed_mentions=discord.AllowedMentions.none(), **kwargs)
        return "delivered"
    except discord.HTTPException as error:
        # Only classify 50007 from the DM send itself, never a member/channel
        # lookup. Do not expose Discord's raw error, IDs or message content.
        if error.code == 50007:
            return "blocked"
        if error.status in (400, 401, 403, 404):
            return "rejected"
        return "unconfirmed"
    except (TimeoutError, OSError):
        # The platform may have accepted the send before the response was lost.
        return "unconfirmed"


async def _private_event_notice_outcome(guild, user, message, *, expires_at=None):
    tenants.require_guild(guild.id)
    try:
        # Application delivery requires a live same-guild member lookup;
        # existing invitation behavior remains unchanged.
        member = (guild.get_member(int(user)) if expires_at is None else None) or await guild.fetch_member(int(user))
        if member.id != int(user) or member.guild.id != guild.id or member.bot:
            return "skipped"
        if expires_at is not None and time.time() >= expires_at:
            return "skipped"
    except (discord.HTTPException, TimeoutError, OSError):
        return "skipped"  # No DM send was attempted.
    return await _send_member_notice(member, message)


async def send_private_event_notice(guild, user, message, *, expires_at=None):
    """Preserve the boolean best-effort API for application decision notices."""
    return await _private_event_notice_outcome(guild, user, message, expires_at=expires_at) == "delivered"


def _invitation_delivery_counts(users):
    counts = dict.fromkeys(INVITE_DELIVERY_OUTCOMES, 0)
    # Retain the existing per-action bound; surplus recipients are not attempted.
    counts["skipped"] = max(0, len(users) - 25)
    return counts


async def notify_invited(guild, users):
    """Best-effort private delivery; the Skill's inbox remains authoritative."""
    tenants.require_guild(guild.id)
    counts = _invitation_delivery_counts(users)
    for user in sorted(users)[:25]:
        outcome = (await _private_event_notice_outcome(guild, user,
            f"You have an event invitation in **{safe(guild.name, 100)}**. Open /lfg invitations there.")
            if discord_id(user) else "skipped")
        counts[outcome] += 1
    return counts


def supports_direct_invites(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if registry is None or not registry.contains(SKILL):
        return False
    exposed = {api.id for api in registry.get(SKILL).manifest.management_apis.exposes}
    return all(f"event-manager.{operation}.v1" in exposed for operation in INVITE_NOTIFICATION_OPERATIONS)


def supports_direct_members(client):
    """Event Manager 0.1.16+ lets an authorized host add members without an invitation (#551)."""
    try:
        version = client.skill_runtime.registry.get(SKILL).manifest.version
        return tuple(int(part) for part in version.split(".")[:3]) >= (0, 1, 16)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


async def notify_added_members(guild, event, users):
    """Best-effort private notice; the saved membership never depends on it."""
    counts = _invitation_delivery_counts(users)
    name = safe(event["config"]["name"], 100)
    for user in sorted(users)[:25]:
        counts[await _private_event_notice_outcome(guild, user,
            f"You were added to the event **{name}** in **{safe(guild.name, 100)}**.\n"
            "You can see it under **My Events** on the server. Not for you? Choose "
            "**Leave Event** or **Leave Event Permanently** there.")
            if discord_id(user) else "skipped"] += 1
    logging.getLogger(__name__).info("Event added-member DM outcomes %s",
        " ".join(f"{outcome}={counts[outcome]}" for outcome in INVITE_DELIVERY_OUTCOMES))
    return counts


def discord_id(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None and int(value) < 2**64


async def deliver_direct_invite(interaction, event_id, member_id, generation):
    """One durable attempt, no fallback send after an uncertain delivery."""
    payload = {"eventId": event_id, "memberId": member_id, "generation": generation}
    if not discord_id(member_id) or type(generation) is not int or generation < 1:
        return "skipped"
    claim = await call(interaction, "invite-notification-claim", payload, notification_transport=True)
    if claim.get("sendAuthorized") is not True:
        state = claim.get("notificationState")
        if state == "delivered":
            return "delivered"  # A previous durable receipt already confirmed delivery.
        # A non-authorizing claim never permits another send. Without a known
        # receipt, avoid claiming that a prior attempt did not occur.
        return "unconfirmed"
    channel_id, attempt, deadline = claim.get("channelId"), claim.get("attemptId"), claim.get("expiresAt")
    if (any(claim.get(key) != value for key, value in payload.items())
            or claim.get("resourceKey") != "event:" + event_id or not discord_id(channel_id)
            or not isinstance(attempt, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt)
            or type(deadline) is not int or not isinstance(claim.get("name"), str)):
        raise ValueError("Invitation notification authorization did not match the saved invitation.")
    outcome = "skipped"
    guild = interaction.guild
    try:
        member = await guild.fetch_member(int(member_id))
        channel = await guild.fetch_channel(int(channel_id))
        # Re-read domain state after Discord lookups. A revoked, expired or
        # resynchronized invitation must not be sent using an earlier claim.
        state = (await call(interaction, "get", {"eventId": event_id}))["state"]
        if (member.id == int(member_id) and getattr(channel, "id", None) == int(channel_id)
                and state.get("id") == event_id and state.get("status") == "active"
                and state.get("config", {}).get("chatEnabled") is True
                and member_id in state.get("invited", ()) and member_id not in state.get("revokedAccess", ())
                and state.get("directInviteGenerations", {}).get(member_id) == generation
                and state.get("directInviteSynced", {}).get(member_id) == generation
                and (state.get("chat") or {}).get("channelId") == channel_id
                and time.time() < deadline
                and event_invitation_identity(channel, member, guild_id=guild.id, event_id=event_id)):
            message = (f"You have been invited to **{safe(state['config']['name'], 100)}** in "
                       f"**{safe(guild.name, 100)}**.\n"
                       f"https://discord.com/channels/{guild.id}/{channel.id}\n"
                       "Open the event chat and choose **Review Invitation** to accept, apply or decline. "
                       "Chat access alone does not register you for the event.")
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label="Open Event Chat", url=f"https://discord.com/channels/{guild.id}/{channel.id}"))
            outcome = "unconfirmed"
            outcome = await _send_member_notice(member, message, view=view)
    except (discord.HTTPException, SkillManagementError, ManagementConflictError, ValueError, PermissionError, TimeoutError, OSError):
        # Before the send this is a skip; after entering the send it may be
        # uncertain. Neither outcome permits a fallback.
        pass
    receipt = await call(interaction, "invite-notification-result", {**payload, "attemptId": attempt,
        "delivered": outcome == "delivered"}, notification_transport=True)
    # A successful send with an unconfirmed receipt must not invite a second
    # attempt. Known rejections/skips are only Host-side diagnostics.
    if outcome == "delivered" and receipt.get("notificationState") != "delivered":
        return "unconfirmed"
    return outcome


async def notify_saved_invites(interaction, event, users, *, synchronized):
    """Only newly saved recipients; preserve generic notices for old contracts."""
    if not supports_direct_invites(interaction):
        counts = await notify_invited(interaction.guild, users)
    else:
        counts = _invitation_delivery_counts(users)
        generations = event.get("directInviteGenerations", {})
        for user in sorted(users)[:25]:
            generation = generations.get(user)
            try:
                if generation is None:
                    # Legacy/imported or consent-only invitations remain unchanged.
                    legacy = await notify_invited(interaction.guild, {user})
                    for outcome in INVITE_DELIVERY_OUTCOMES:
                        counts[outcome] += legacy[outcome]
                else:
                    outcome = (await deliver_direct_invite(interaction, event["id"], user, generation)
                               if synchronized else "skipped")
                    counts[outcome] += 1
            except (discord.HTTPException, SkillManagementError, ManagementConflictError, ValueError, PermissionError, TimeoutError, OSError):
                # Claim/result failure may hide a prior send. Do not retry.
                counts["unconfirmed"] += 1
    # Aggregate transport outcomes only, without recipient or event details.
    logging.getLogger(__name__).info(
        "Event invitation DM outcomes delivered=%d blocked=%d rejected=%d skipped=%d unconfirmed=%d",
        *(counts[outcome] for outcome in INVITE_DELIVERY_OUTCOMES))
    return counts


def invitation_delivery_message(counts):
    return (
        f"Invitations saved. DM delivery: {counts['delivered']} confirmed, "
        f"{counts['blocked']} blocked by Discord (50007), {counts['rejected']} other rejected, "
        f"{counts['skipped']} not attempted, {counts['unconfirmed']} unconfirmed. "
        "Invited players can use their event chat when access is ready, or /lfg invitations even without a DM. "
        "Do not resend an invitation just because DM delivery is unconfirmed."
    )


async def review_event_invitation(cog, interaction, event_id):
    """Open only the actor's current invitation, not the event manager view."""
    if not supports_direct_invites(interaction) or not isinstance(interaction.user, discord.Member):
        raise PermissionError("This invitation is unavailable.")
    guild = interaction.guild
    member = await guild.fetch_member(interaction.user.id)
    if member.id != interaction.user.id or member.guild.id != guild.id or member.bot:
        raise PermissionError("This invitation is unavailable.")
    channel = await guild.fetch_channel(interaction.channel.id)
    if not event_invitation_identity(channel, member, guild_id=guild.id, event_id=event_id):
        raise PermissionError("This invitation is unavailable.")
    rows = (await call(interaction, "invitations", {}))["invitations"]
    row = next((row for row in rows if row["eventId"] == event_id), None)
    if row is None:
        raise ValueError("You have no pending invitation for this event. Use Manage for event membership.")
    view = InvitationView(cog, interaction, [row])
    view.selected = row
    view.rebuild()
    await interaction.followup.send(view.content(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def deliver_application_notice(interaction, event_id, member_id, revision):
    """Trusted continuation of a saved decision; never retry an uncertain send."""
    payload = {"eventId": event_id, "memberId": member_id, "revision": revision}
    claim = await call(interaction, "application-notification-claim", payload, notification_transport=True)
    if claim.get("sendAuthorized") is not True:
        return claim["notificationState"]
    if (claim.get("eventId") != event_id or claim.get("memberId") != member_id
            or claim.get("revision") != revision or type(claim.get("expiresAt")) is not int
            or not isinstance(claim.get("attemptId"), str)):
        raise ValueError("Notification authorization does not match the saved decision.")
    guild = interaction.guild
    delivered = await send_private_event_notice(guild, member_id,
        f"Your event application in **{safe(guild.name, 100)}** has an update. Open My Events → Applications in the server.",
        expires_at=claim["expiresAt"])
    receipt = await call(interaction, "application-notification-result", {**payload,
        "attemptId": claim["attemptId"], "delivered": delivered}, notification_transport=True)
    return receipt["notificationState"]


_turns = {}


@asynccontextmanager
async def event_turn(guild_id, event_id):
    """One Discord update at a time per event: the Event Manager refuses a second one."""
    key = guild_id, event_id
    entry = _turns.setdefault(key, [asyncio.Lock(), 0])
    entry[1] += 1
    try:
        async with entry[0]:
            yield
    finally:
        entry[1] -= 1
        if not entry[1]:
            del _turns[key]


CONFLICTS = (ManagementConflictError, SkillManagementConflictError)
WRITE_RETRIES = 15  # seconds


async def member_write(guild_id, event_id, write):
    """Save a member's change even while this event's Discord update still runs.

    The Event Manager refuses writes during that update without saving anything
    (2026-12-24: Join two seconds after Leave). ``write`` checks everything again
    on each attempt, so real changes in the meantime still end in their own refusal.
    """
    for _ in range(WRITE_RETRIES):
        async with event_turn(guild_id, event_id):
            pass  # our own update of this event is through
        try:
            return await write()
        except CONFLICTS:
            await asyncio.sleep(1)  # an update by the Event Manager's own schedule
    return await write()


RESOURCE_UPDATE_RUNNING = "Interrupted resource synchronization requires Host recovery verification."
READY_RECHECKS = 5


async def require_event_ready(interaction, *, public=False, recovery=False, voice_join=False):
    """Guard member writes using the guild's actual lifecycle and Host policy."""
    runtime = interaction.client.skill_runtime
    status = await runtime.status(guild_id=interaction.guild.id, skill_id=SKILL)
    # A legitimate concurrent resource operation can briefly make Skill health
    # degraded. Recheck once, read-only, before a voice join; never admit a
    # non-PASS result or retry permission/configuration/unknown failures.
    if (voice_join and status.installed and status.enabled and status.running
            and str(status.health).upper() == "DEGRADED" and not status.missing_capabilities
            and status.health_detail in (
                "Host managed-resource synchronization requires attention.",
                "Interrupted resource synchronization requires Host recovery verification.")):
        await asyncio.sleep(0.5)
        status = await runtime.status(guild_id=interaction.guild.id, skill_id=SKILL)
    # Another event's chat update holds a short claim, and Join/Apply answered
    # "not ready" meanwhile (Staging 2026-12-28). Wait for it, read-only; a claim
    # that stays is still refused below.
    for _ in range(READY_RECHECKS if public and not voice_join and not recovery else 0):
        if not (status.installed and status.enabled and status.running
                and str(status.health).upper() == "DEGRADED" and not status.missing_capabilities
                and getattr(status, "health_detail", None) == RESOURCE_UPDATE_RUNNING):
            break
        await asyncio.sleep(1)
        status = await runtime.status(guild_id=interaction.guild.id, skill_id=SKILL)
    # A freshly installed Skill may become configured on its first event write.
    if not (status.installed and status.enabled and status.running):
        raise ValueError("Event Manager is not running for this server. Ask an admin to enable it under Server Management → Skills.")
    # One event area stuck in "synchronizationPending" makes the whole Skill
    # DEGRADED. That must not block Join/Leave/Share/Details on every other
    # public card (2026-12-23, Staging + Production). Event writes still run
    # their own Skill checks; only this exact resource-sync detail is admitted.
    pending_area = (public and not voice_join and str(status.health).upper() == "DEGRADED"
                    and not status.missing_capabilities
                    and getattr(status, "health_detail", None) == "Host managed-resource synchronization requires attention.")
    if status.health != "PASS" and not pending_area and not (
            recovery and str(status.health).upper() == "DEGRADED"
            and not status.missing_capabilities):
        if voice_join:
            if (str(status.health).upper() == "DEGRADED" and not status.missing_capabilities
                    and status.health_detail in (
                        "Host managed-resource synchronization requires attention.",
                        "Interrupted resource synchronization requires Host recovery verification.")):
                raise ValueError("Event voice synchronization is pending. Try again shortly. If it persists, ask an admin to review Event Manager Skill health.")
            raise ValueError("Event voice is unavailable. Ask an admin to review Event Manager Skill health.")
        raise ValueError("Event Manager is not ready. Ask an admin to review Skill health.")
    if public:
        import json
        try:
            raw = db.get_setting(f"skill_resources:{interaction.guild.id}:{SKILL}")
            policy = json.loads(raw) if raw else {}
            allowed = isinstance(policy, dict) and policy.get("allowPublic") is True
        except (TypeError, ValueError):
            allowed = False
        if not allowed:
            raise ValueError("Public events are not authorized. Ask the server owner to review Public Events in Skill settings.")


async def call(interaction, operation, payload, *, after_member_change=False, notification_transport=False):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        raise PermissionError("Use Event Manager as a member of this server.")
    runtime = interaction.client.skill_runtime
    if not runtime.registry.contains(SKILL):
        raise ValueError("The reviewed Event Manager package is unavailable in this Host.")
    if operation == "create" and not can_create_events(interaction.user):
        raise PermissionError("Events are set up by the event team. Use Create Event to send them a request.")
    if operation in {"cleanup-list", "cleanup-preview", "cleanup"}:
        rights = interaction.user.guild_permissions
        if not (rights.administrator or rights.manage_guild):
            raise PermissionError("Only server administrators can review deleted event cleanup.")
        if not any(api.id == f"event-manager.{operation}.v1"
                   for api in runtime.registry.get(SKILL).manifest.management_apis.exposes):
            raise ValueError("Deleted event cleanup requires a compatible Event Manager update.")
    async def dispatch(op, data):
        return await runtime.call_management(guild_id=interaction.guild.id, skill_id=SKILL,
            contract_id=f"event-manager.{op}.v1", payload=data, actor_id=interaction.user.id)

    if operation in {"reminders-due", "reminder-claim"}:
        raise PermissionError("Reminder dispatch is a trusted Host system operation.")
    if operation in INVITE_NOTIFICATION_OPERATIONS:
        if (not notification_transport or not supports_direct_invites(interaction)
                or interaction.user.bot or interaction.user.guild.id != interaction.guild.id):
            raise PermissionError("Invitation delivery is a trusted Host continuation.")
    if operation in APPLICATION_OPERATIONS:
        if not supports_applications(interaction):
            raise ValueError("Event applications require a compatible Event Manager update.")
        if interaction.user.bot or interaction.user.guild.id != interaction.guild.id:
            raise PermissionError("Use Event Manager as a member of this server.")
        if operation in NOTIFICATION_OPERATIONS and not notification_transport:
            raise PermissionError("Notification delivery is a trusted Host continuation.")
        if operation in {"application-preview", "application-submit", "application-review"}:
            try:
                state = (await dispatch("get", {"eventId": payload["eventId"]}))["state"]
            except (ValueError, SkillManagementError):
                raise PermissionError("This event is unavailable.") from None
            if operation == "application-review" and state.get("ownerId") != str(interaction.user.id):
                raise PermissionError("Only the current event host can manage applications.")
            if operation in {"application-preview", "application-submit"} and state["config"]["visibility"] == "private":
                if str(interaction.user.id) not in state.get("invited", ()):
                    # Historical status is still available through application-get;
                    # never reveal private policy or perform a new unguarded write.
                    raise PermissionError("This event is unavailable.")
            if operation != "application-preview" and (
                    type(payload.get("eventRevision")) is not int or payload["eventRevision"] != state["revision"]):
                raise ManagementConflictError("Event changed. Reopen applications.")
            if operation != "application-review" or payload.get("accept") is True:
                await require_event_ready(interaction, public=state["config"]["visibility"] == "public")
            if operation == "application-review" and payload.get("accept") is True:
                member_id = payload.get("memberId")
                if not isinstance(member_id, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", member_id) or int(member_id) >= 2**64:
                    raise ValueError("Choose a current server member.")
                try:
                    member = await interaction.guild.fetch_member(int(member_id))
                except (discord.NotFound, discord.Forbidden):
                    raise PermissionError("The applicant is no longer an eligible server member.") from None
                if member.id != int(member_id) or member.guild.id != interaction.guild.id or member.bot:
                    raise PermissionError("The applicant is no longer an eligible server member.")
    if operation in {"create", "validate", "update"} and (
            "participationMode" in payload or "applicationQuestions" in payload) and not supports_applications(interaction):
        raise ValueError("Event applications require a compatible Event Manager update.")
    if operation in {"update", "delete", "delete-preview", "delete-retire", "delete-retire-preview", "set-active", "transition", "occurrences-update", "reconcile"}:
        event_id = payload["occurrenceId"].rsplit(":", 1)[0] if operation == "occurrences-update" else payload["eventId"]
        try:
            current = (await dispatch("get", {"eventId": event_id}))["state"]
        except (PermissionError, ValueError, RuntimeError):
            if not (operation == "reconcile" and after_member_change and supports_official(interaction)):
                raise
            current = (await runtime.call_management(guild_id=interaction.guild.id, skill_id=SKILL,
                contract_id="event-manager.get.v1", payload={"eventId": event_id}))["state"]
            if current.get("official") is not True:
                raise
        if not can_manage(interaction.user, current) and not (operation == "reconcile" and after_member_change):
            raise PermissionError("You don't have permission to manage this event.")
    if operation in {"create", "validate", "update", "reconcile"}:
        # Validation and the final write both recheck readiness. A public
        # reconciliation uses the saved event visibility, never caller input.
        public = (current["config"]["visibility"] == "public" if operation == "reconcile"
                  else payload.get("visibility") == "public")
        await require_event_ready(interaction, public=public, recovery=operation == "reconcile")
    if operation == "attendance-plan":
        current = (await dispatch("get", {"eventId": payload["eventId"]}))["state"]
        payload = {**payload, "manager": can_manage(interaction.user, current)}
    if payload.get("convertLegacySchedule") is True and not interaction.user.guild_permissions.administrator:
        raise PermissionError("Only an administrator can replace an imported schedule.")
    if operation == "reconcile" and after_member_change and current.get("official") is True:
        result = await runtime.call_management(guild_id=interaction.guild.id, skill_id=SKILL,
            contract_id="event-manager.reconcile.v1", payload={"eventId": event_id})
    else:
        result = await dispatch(operation, payload)
    if (operation in {"attendance-plan", "attendance-save", "invitations", "invite-response", "leave-membership"}
            or operation in APPLICATION_OPERATIONS) and "error" in result:
        error = {"conflict": ManagementConflictError, "forbidden": PermissionError}.get(result["code"], ValueError)
        raise error(result["error"])
    if operation == "application-preview" and result["eventRevision"] != state["revision"]:
        raise ManagementConflictError("Event changed. Reopen applications.")
    if operation == "reconcile" and public:
        try:
            result = {**result, "publicCard": await public_event_cards.sync(
                runtime, interaction.guild, only_event_id=event_id)}
        except public_event_cards.PublicCardSyncBlocked:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Public LFG card reconciliation pending guild=%s error=%s",
                interaction.guild.id, type(exc).__name__)
            raise public_event_cards.PublicCardSyncBlocked(
                "Public event card could not be verified. Ask staff to check the LFG board and permissions.") from exc
    return result


# The reviewed Event Manager 0.1.4 attendance/leave-membership response
# exposes a message, not a structured transfer result. Only this committed
# transfer outcome triggers a notice; the destination and new host must still
# come from the authoritative reconciled event, never the caller or a name.
HOST_TRANSFER_MESSAGE = "You left the event. Hosting was transferred."


async def announce_host_transfer(interaction, event_id, result):
    event = result.get("event", {})
    owner = event.get("ownerId")
    if (event.get("id") != event_id or event.get("status") not in ("active", "paused")
            or str(interaction.user.id) not in event.get("revokedAccess", ())
            or not isinstance(owner, str) or not owner.isascii() or not owner.isdecimal()
            or not 0 < int(owner) < 2**64 or owner == str(interaction.user.id)
            or owner not in event.get("members", ())):
        return
    guild = interaction.guild
    tenants.require_guild(guild.id)
    member = await guild.fetch_member(int(owner))
    if member.id != int(owner) or member.guild.id != guild.id or member.bot:
        return
    area = event.get("chat")
    if not area:
        # Chat-disabled events still get a best-effort private notice.
        name = discord.utils.escape_markdown(discord.utils.escape_mentions(event["config"]["name"][:100]))
        await member.send(f"You are now the host of **{name}** in {discord.utils.escape_markdown(discord.utils.escape_mentions(guild.name))}. "
                          "The previous host left the event. Use /lfg manage on the server to manage it.",
                          allowed_mentions=discord.AllowedMentions.none())
        return
    channel_id = area.get("channelId")
    if not isinstance(channel_id, str) or not channel_id.isascii() or not channel_id.isdecimal():
        return
    channel = await guild.fetch_channel(int(channel_id))
    if (event_channel_identity(channel, guild_id=guild.id) != event_id
            or channel.overwrites_for(guild.default_role).view_channel is not False
            or channel.overwrites_for(member).view_channel is not True):
        return
    await channel.send(
        f"👑 **Host changed:** {member.mention} is now the event host. "
        "The previous host left the event. Use `/lfg manage` to manage the event.",
        allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[member], replied_user=False)
    )


CREATION_POLICY_KEY = "event_creation_policy:{}"
CREATION_POLICIES = ("team", "everyone")


def creation_policy(guild_id):
    value = db.get_setting(CREATION_POLICY_KEY.format(guild_id))
    return value if value in CREATION_POLICIES else "team"


def can_create_events(member):
    """Events V2 (owner 2026-12-17): admins and Event Managers create events.

    Members and streamers send a request; the event team confirms and creates it.
    The Event Manager role is the owner-reviewed recruitment mapping, by ID.
    """
    guild = getattr(member, "guild", None)
    if guild is None or getattr(member, "bot", False):
        return False
    if creation_policy(guild.id) == "everyone":
        return True
    perms = member.guild_permissions
    if member.id == guild.owner_id or perms.administrator or perms.manage_guild:
        return True
    return is_event_manager(member)


async def open_event_request(interaction):
    """The member's event form; also used by the #discussions welcome post."""
    from cogs.tickets import open_event_form
    from services import ticket_service as tickets
    if tickets.event_request_role(interaction.guild) is None:
        return await interaction.response.send_message(
            "Events open once the event team is set up. Until then, share your idea in suggestions.",
            ephemeral=True)
    await open_event_form(interaction)


class StreamerSlotRedirect(discord.ui.View):
    """Private answer to Create Event for streamers: straight to their slot form."""

    def __init__(self, actor_id):
        super().__init__(timeout=300)
        self.actor_id = actor_id

    @discord.ui.button(label="Request a Streamer Slot", emoji="📅", style=discord.ButtonStyle.primary)
    async def request(self, interaction, button):
        if interaction.user.id != self.actor_id:
            return await interaction.response.send_message("This button belongs to another member.", ephemeral=True)
        await open_event_request(interaction)


async def redirect_to_request(interaction):
    """Create Event for members outside the event team: the same form, as a request to the team."""
    from cogs.tickets import EventKindView
    from services import ticket_service as tickets
    if tickets.event_request_role(interaction.guild) is None:
        return await interaction.followup.send(
            "Events open once the event team is set up. Until then, share your idea in suggestions.", ephemeral=True)
    if tickets.streamer_member(interaction.guild, interaction.user):
        text, view = ("# 🎥 Your Streamer Slot\n"
                      "Stream events are set up by the event team. Fill in the short form with game, "
                      "day, time and how often you want to go live with the community. "
                      "After review you host the event yourself."), StreamerSlotRedirect(interaction.user.id)
    else:
        text, view = EventKindView.text(interaction.user), EventKindView(interaction)
    await interaction.followup.send(text, view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def open_editor(interaction, event_id=None, *, players=False, convert=False, prefill=None):
    if not event_id and not can_create_events(interaction.user):
        return await redirect_to_request(interaction)
    if event_id:
        result = await call(interaction, "get", {"eventId": event_id})
        if not can_manage(interaction.user, result["state"]):
            raise PermissionError("Only the event owner or a server administrator can edit this event.")
        draft, revision = dict(result["event"]), result["event"]["revision"]
        draft.pop("id", None)
        draft.pop("revision", None)
        if convert:
            draft["convertLegacySchedule"] = True
    else:
        result = await call(interaction, "describe", {})
        draft, revision = dict(result["defaultDraft"]), None
        from services.lfg_service import SERVER_TZ
        draft["timezone"] = str(SERVER_TZ)
        draft["members"] = str(interaction.user.id)
        title = db.get_setting(f"event_manager_default_title:{interaction.guild.id}")
        draft["name"] = title.strip() if isinstance(title, str) and 0 < len(title.strip()) <= 100 else "GamerHQ Event"
        if prefill:
            # Event request hand-off: start from the member's suggestion.
            # The Skill still validates every field before Create Event.
            if isinstance(prefill.get("name"), str) and 0 < len(prefill["name"].strip()) <= 100:
                draft["name"] = prefill["name"].strip()
            for key in ("description", "game"):
                if key in draft and isinstance(prefill.get(key), str) and prefill[key].strip():
                    draft[key] = prefill[key].strip()
            extra = [str(int(user)) for user in prefill.get("members", ()) if str(user).isdecimal()]
            if extra:
                draft["members"] = ",".join(dict.fromkeys([str(interaction.user.id), *extra]))
            if prefill.get("visibility") == "public" and "visibility" in draft:
                draft["visibility"] = "public"
            if prefill.get("weekdays"):
                days, first = list(prefill["weekdays"]), date.fromisoformat(draft["startDate"])
                # The Skill always runs a session on the first date, even off the repeat weekdays.
                while first.weekday() not in days:
                    first += timedelta(days=1)
                draft.update(kind="recurring", weekdays=days, startDate=first.isoformat())
        if "remindersEnabled" in draft:
            reminder = db.get_setting(f"event_manager_default_reminder:{interaction.guild.id}")
            if reminder not in ("off", "5", "15", "30", "45"):
                reminder = "15"
            draft["remindersEnabled"] = reminder != "off"
            if reminder != "off":
                draft["voiceLeadMinutes"] = int(reminder)
    policy = None
    if supports_applications(interaction):
        policy = editor_policy(await call(interaction, "describe", {}) if event_id else result)
    official = await official_policy(interaction, result) if not event_id else None
    if official and prefill and prefill.get("official") is True:
        draft["official"] = True
    request = {key: prefill[key] for key in ("request_id", "host") if prefill and prefill.get(key)}
    schema = interaction.client.skill_runtime.management_ui_schema(SKILL)
    collection = next(field.collection for section in schema.sections for field in section.fields if field.collection)
    view = SkillEventEditor(interaction.user.id, collection.item_fields, draft, event_id=event_id, revision=revision,
        guild_id=interaction.guild.id, legacy_schedule=bool(event_id and result["state"].get("legacyRecurrence")),
        owner_id=result["state"].get("ownerId") if event_id else None, participation_policy=policy,
        application_native=not event_id or not any(key in result["state"] for key in ("legacy", "legacyEventIds", "legacyRecurrence")),
        official_policy=official,
        # Imported events keep invitations: the Skill cannot prove a deciding host there.
        direct_members=supports_direct_members(interaction.client) and not (event_id and any(
            key in result["state"] for key in ("legacy", "legacyEventIds", "legacyRecurrence"))))
    view.request = request
    if players:
        from cogs.event_editor import ParticipantsView
        view = ParticipantsView(view)
    await interaction.followup.send(content=view.content(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class EventSkillHubView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.button(label="Create Event", style=discord.ButtonStyle.primary, custom_id="gamerhq:lfg:create")
    async def create(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            await open_editor(interaction)
        except (ValueError, PermissionError, RuntimeError) as error:
            await interaction.followup.send(str(error)[:1500], ephemeral=True)


class EventBrowseEntry(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Browse Public Events", style=discord.ButtonStyle.primary,
                       custom_id="gamerhq:events:browse-public")
    async def browse(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("EventManager")
        if cog is None:
            return await interaction.followup.send("Public event discovery is unavailable on this server.", ephemeral=True)
        try:
            await cog.navigate(interaction, "browse-public", ignore_channel=True)
        except (ValueError, PermissionError, RuntimeError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True)


class EventCreateEntry(EventSkillHubView):
    @discord.ui.button(label="My Events", style=discord.ButtonStyle.secondary,
                       custom_id="gamerhq:events:my-events")
    async def my_events(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("EventManager")
        if cog is None:
            return await interaction.followup.send("Event Manager is unavailable on this server.", ephemeral=True)
        try:
            await cog.navigate(interaction, "manage", ignore_channel=True)
        except (ValueError, PermissionError, RuntimeError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True)


    @discord.ui.button(label="Invitations", style=discord.ButtonStyle.secondary,
                       custom_id="gamerhq:events:invitations")
    async def invitations(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("EventManager")
        if cog is None:
            return await interaction.followup.send("Event Manager is unavailable on this server.", ephemeral=True)
        try:
            await cog.show_invitations(interaction)
        except (ValueError, PermissionError, RuntimeError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True)


class EventManager(commands.Cog):
    lfg = app_commands.Group(name="lfg", description="Manage events through the installed Event Manager Skill.")
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.public_cards.start()

    def cog_unload(self):
        self.public_cards.cancel()
        self._reset_voice_observations()

    def _reset_voice_observations(self, guild_id=None):
        observer = getattr(getattr(self.bot, "skill_runtime", None), "event_voice_observations", None)
        if observer is not None:
            observer.invalidate(guild_id)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        runtime = getattr(self.bot, "skill_runtime", None)
        observer = getattr(runtime, "event_voice_observations", None)
        if observer is None or not observer.transition(member.guild, member.id, before.channel, after.channel):
            return
        # Existing tenant-routed gateway task, not a detached task with
        # inherited tenant authority. Reconnect invalidates the observation.
        try:
            if event_voice_departure_identity(before.channel, guild_id=member.guild.id) is None:
                return
            await asyncio.sleep(DEPARTURE_GRACE_SECONDS)
            await runtime.retire_departed_event_voice(member.guild, before.channel)
        except Exception as error:
            # Busy/uncertain resource effects remain for scheduled recovery.
            logging.getLogger(__name__).debug("Event voice departure deferred guild=%s error=%s",
                member.guild.id, type(error).__name__)

    @commands.Cog.listener()
    async def on_disconnect(self):
        self._reset_voice_observations()

    @commands.Cog.listener()
    async def on_ready(self):
        self._reset_voice_observations()

    @commands.Cog.listener()
    async def on_resumed(self):
        self._reset_voice_observations()

    @commands.Cog.listener()
    async def on_shard_disconnect(self, _shard_id):
        self._reset_voice_observations()

    @commands.Cog.listener()
    async def on_guild_unavailable(self, guild):
        self._reset_voice_observations(guild.id)

    @tasks.loop(seconds=30)
    @tenant_cycle
    async def public_cards(self):
        binding = tenants.current()
        for guild in self.bot.guilds:
            if binding is not None and binding.guild_id != guild.id:
                continue
            try:
                # The native startup does not load the legacy LobbyAdmin cog.
                # Repair only its existing private managed board, in this tenant.
                from hosts.gamerhq.event_cutover import owns_events
                from cogs.lobby_admin import refresh_board
                if not guild.unavailable and owns_events(guild.id):
                    await refresh_board(guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Native lobby administration board refresh pending guild=%s error=%s",
                    guild.id, type(error).__name__)
            try:
                # A claim from a process that no longer runs (restart, server move)
                # blocks that event's synchronization forever (2026-12-23).
                for event_id in event_claim_recovery.clear_stale(guild.id):
                    # Its chat stayed half updated; do not leave that to the next schedule.
                    async with event_turn(guild.id, event_id):
                        await self.bot.skill_runtime.call_management(guild_id=guild.id, skill_id=SKILL,
                            contract_id="event-manager.reconcile.v1", payload={"eventId": event_id})
            except Exception as error:
                logging.getLogger(__name__).warning("Event claim recovery pending guild=%s error=%s",
                    guild.id, type(error).__name__)
            try:
                # Before the cards, so they show the corrected player count.
                from services import event_departures
                await event_departures.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Event departure check pending guild=%s error=%s",
                    guild.id, type(error).__name__)
            try:
                await public_event_cards.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Public LFG synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)
            try:
                await my_event_channels.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("My Events synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)

            try:
                from services import streamer_schedule
                await streamer_schedule.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Stream schedule synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)

            try:
                from services import event_calendar
                await event_calendar.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Event calendar synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)

            try:
                from services import discord_scheduled_events
                await discord_scheduled_events.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Discord scheduled event synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)

            try:
                from services import event_reminders
                await event_reminders.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Event reminder synchronization pending guild=%s error=%s",
                    guild.id, type(error).__name__)

            try:
                from services import member_follows
                await member_follows.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                logging.getLogger(__name__).warning("Follow messages pending guild=%s error=%s",
                    guild.id, type(error).__name__)

    @public_cards.before_loop
    async def before_public_cards(self):
        await self.bot.wait_until_ready()

    @lfg.command(name="create", description="Create a one-time or recurring event.")
    async def create(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await open_editor(interaction)

    async def navigate(self, interaction, action, event_id=None, *, ignore_channel=False, server=False):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            raise PermissionError("Open Event Manager in your server.")
        if not ignore_channel:
            event_id = event_id or event_channel_identity(interaction.channel, guild_id=interaction.guild.id)
        if event_id:
            return await self.action(interaction, event_id, action)
        result = await call(interaction, "list", {})
        manageable = action not in ("join", "leave", "attendance-plan", "manage")
        admin = interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_guild
        if server and not admin:
            raise PermissionError("You don't have permission to list server events.")
        actor = str(interaction.user.id)
        participant_ids = {row["eventId"] for row in result.get("occurrences", ())
                           if row["status"] in ("scheduled", "active") and str(interaction.user.id) in row["participants"]}
        events = [event for event in result["events"]
                  if (can_manage(interaction.user, event) if manageable else
                      can_view(interaction.user, event) or (event["id"] in participant_ids and
                      actor not in event.get("revokedAccess", ()) and action != "attendance-plan"))]
        if action == "manage" and not server and (ignore_channel or not admin):
            events = [event for event in events if event.get("ownerId") == actor or actor in event["members"]
                      or event["id"] in participant_ids]
        if action == "browse-public":
            # Do not include private events even for owners, invitees or admins.
            events = [event for event in result["events"] if event["status"] == "active"
                      and event["config"]["visibility"] == "public"
                      and any(row["eventId"] == event["id"] and session_open(row, event)
                              for row in result.get("occurrences", ()))]
        if action == "convert":
            events = [event for event in events if event.get("legacyRecurrence")]
        application_menu = action == "manage" and not server and (ignore_channel or not admin) and supports_applications(interaction)
        team = bool(action == "manage" and not server and await official_policy(interaction))
        if not events:
            if application_menu:
                view = MyApplicationsEntry(self, interaction)
                if team:
                    from cogs.event_official import add_team_button
                    add_team_button(view, row=1)
                return await interaction.followup.send("# My Events\nNo events available.", view=view, ephemeral=True)
            if team:
                from cogs.event_official import OfficialTeamEntry
                return await interaction.followup.send("No personal events available.", view=OfficialTeamEntry(self, interaction),
                                                       ephemeral=True)
            return await interaction.followup.send("No upcoming public events." if action == "browse-public" else "No events available.", ephemeral=True)
        counts = {}
        for row in sorted(result.get("occurrences", ()), key=lambda item: item["startAt"]):
            if row["status"] in ("scheduled", "active"):
                counts.setdefault(row["eventId"], len(row["participants"]))
        title = ("All Events" if admin and (server or not ignore_channel) else "My Events") if action == "manage" or manageable else "Choose Event"
        if action == "browse-public":
            title = "Public Events"
        picker = EventPicker(self, interaction, events, counts, action, title, applications=application_menu, official_team=team)
        await interaction.followup.send(content=picker.content(), view=picker, ephemeral=True)

    async def cleanup_picker(self, interaction):
        result = await call(interaction, "cleanup-list", {})
        if not result["events"]:
            return await interaction.followup.send("No retained native event chats require cleanup.", ephemeral=True)
        picker = EventPicker(self, interaction, result["events"], {}, "cleanup", "Deleted Events – Cleanup")
        await interaction.followup.send(content=picker.content(), view=picker, ephemeral=True)

    async def action(self, interaction, event_id, action):
        menu = None
        if action.startswith("menu:"):
            menu = action.removeprefix("menu:")
            if menu != "main" and menu not in EVENT_MENU_NAMES:
                raise ValueError("Choose an event menu.")
            action = "manage"
        if action == "cleanup-list":
            return await self.cleanup_picker(interaction)
        if action == "cleanup":
            proof = await call(interaction, "cleanup-preview", {"eventId": event_id})
            view = ConfirmEventChange(self, interaction, event_id, "cleanup", proof["revision"])
            return await interaction.followup.send("Clean up this deleted event? " + proof["retention"], view=view, ephemeral=True)
        if action in ("join", "leave"):
            return await self.member_action(interaction, event_id, action)
        if action == "apply":
            return await open_application(self, interaction, event_id)
        if action == "manage-applications":
            return await show_review(self, interaction, event_id)
        if action in ("switch-event", "server-events"):
            return await self.navigate(interaction, "manage", ignore_channel=True, server=action == "server-events")
        if action == "dm-reminders":
            from services.event_reminders import dm_enabled, set_dm_enabled
            enabled = not dm_enabled(interaction.guild.id, str(interaction.user.id))
            set_dm_enabled(interaction.guild.id, str(interaction.user.id), enabled)
            return await interaction.followup.send(
                "🔔 You get a personal DM before your events start." if enabled else
                "🔕 Personal reminder DMs are off. The event chat still gets its reminder.", ephemeral=True)
        if action == "attendance-plan":
            plan = await call(interaction, "attendance-plan", {"eventId": event_id, "days": 28})
            view = AttendanceView(self, interaction, event_id, plan)
            return await interaction.followup.send(view.content(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        result = await call(interaction, "get", {"eventId": event_id})
        state = result["state"]
        if action == "browse-public":
            if state["status"] != "active" or state["config"]["visibility"] != "public":
                raise ValueError("This event is no longer publicly available. Refresh the event list.")
            action = "manage"
        if action == "leave-series":
            actor = str(interaction.user.id)
            participating = any(row["status"] in ("scheduled", "active")
                and actor in row["participants"] for row in result.get("history", {}).get("occurrences", ()))
            if actor != state.get("ownerId") and actor not in state["members"] and not (
                    participating and actor not in state.get("revokedAccess", ())):
                raise PermissionError("Only a current event member or participant can leave.")
            view = LeaveMembershipView(self, interaction, event_id, state)
            return await interaction.followup.send(view.content(), view=view, ephemeral=True)
        if action == "manage":
            viewable = can_view(interaction.user, state) or any(
                row["status"] in ("active", "scheduled") and str(interaction.user.id) in row["participants"]
                and str(interaction.user.id) not in state.get("revokedAccess", ())
                for row in result.get("history", {}).get("occurrences", ()))
            if not viewable:
                raise PermissionError("You don't have access to this event.")
            manages = can_manage(interaction.user, state)
            available = hasattr(interaction, "client") and supports_attendance(interaction)
            view = EventActions(self, interaction, state, result.get("history", {}).get("occurrences", ()), manages,
                                attendance=available, applications=supports_applications(interaction),
                                menu=menu or "main")
            if menu is not None:
                # The deferred component update replaces the actor-bound view
                # using freshly fetched state and authority.
                return await interaction.edit_original_response(content=view.content(), view=view,
                    allowed_mentions=discord.AllowedMentions.none())
            return await interaction.followup.send(content=view.content(), view=view, ephemeral=True)
        if not can_manage(interaction.user, state):
            raise PermissionError("You don't have permission to manage this event.")
        if state["status"] == "deleted":
            raise ValueError("This event has ended.")
        if action == "confirm-attendance":
            from cogs.event_completion import open_completion
            return await open_completion(self, interaction, state, result.get("history", {}).get("occurrences", ()))
        if action == "announce":
            if not can_create_events(interaction.user):
                raise PermissionError("Only the event team can announce events.")
            from services import event_announcements
            return await event_announcements.announce(interaction, state)
        if action == "assign-organizer":
            if state.get("official") is not True or state.get("canReassignOfficial") is not True:
                raise PermissionError("Only an administrator or Event Manager may assign an official organizer.")
            from cogs.event_official import OrganizerPicker
            view = OrganizerPicker(self, interaction, state)
            return await interaction.followup.send(view.content(), view=view, ephemeral=True,
                                                   allowed_mentions=discord.AllowedMentions.none())
        if action == "sync":
            try:
                result = await call(interaction, "reconcile", {"eventId": event_id})
            except public_event_cards.PublicCardSyncBlocked as error:
                return await interaction.followup.send(
                    "Existing event retained. " + str(error), ephemeral=True)
            except Exception as error:
                logging.getLogger(__name__).warning("Manual event synchronization pending guild=%s event=%s error=%s detail=%s",
                    interaction.guild.id, event_id, type(error).__name__, str(error)[:200])
                return await interaction.followup.send(
                    "Existing event retained. Resource synchronization is pending; ask staff to review Skill health and its managed category. Do not create another event.", ephemeral=True)
            note = (" Public LFG card synchronized." if result.get("publicCard") == "PUBLISHED" else
                    " No upcoming public occurrence to publish." if result.get("publicCard") == "NO_OPEN_OCCURRENCE" else "")
            return await interaction.followup.send(
                "Event Discord synchronization completed for the existing event." + note, ephemeral=True)
        if action in ("edit", "players", "convert"):
            if action == "convert" and (not interaction.user.guild_permissions.administrator or not state.get("legacyRecurrence")):
                raise PermissionError("This imported schedule requires administrator access.")
            return await open_editor(interaction, event_id, players=action == "players", convert=action == "convert")
        if action in ("delete", "cancel-session"):
            if action == "delete":
                runtime = interaction.client.skill_runtime
                contracts = {api.id for api in runtime.registry.get(SKILL).manifest.management_apis.exposes}
                operation = ("delete-retire" if {"event-manager.delete-retire.v1", "event-manager.delete-retire-preview.v1"} <= contracts else "delete")
                proof = await call(interaction, operation + "-preview", {"eventId": event_id})
                view = ConfirmEventChange(self, interaction, event_id, operation, proof["revision"])
                message = ("Delete this event? Future sessions will stop. Players will no longer be able to join. "
                           + proof["retention"])
            else:
                rows = [row for row in result.get("history", {}).get("occurrences", ()) if session_open(row, state)]
                if not rows:
                    raise ValueError("There is no session to cancel.")
                row = min(rows, key=lambda item: item["startAt"])
                view = ConfirmEventChange(self, interaction, event_id, "transition", row["revision"], row["startAt"])
                message = f"Cancel the session on <t:{row['startAt']}:F>? The event, future sessions and attendance history will be kept."
            return await interaction.followup.send(message, view=view, ephemeral=True)
        if action in ("pause", "resume"):
            await call(interaction, "set-active", {"eventId": event_id, "revision": state["revision"], "active": action == "resume"})
            return await self.finish(interaction, event_id, "Event resumed." if action == "resume" else "Event paused. Its chat and history are kept.")
        raise ValueError("Choose an event action.")

    async def finish(self, interaction, event_id, message, *, after_member_change=False):
        """Bring chat, access and card up to date and tell the member the result.

        A member's own change is saved already, so they hear that first: the update
        takes several Discord requests per player (14 seconds on 2026-12-24).
        """
        if not after_member_change:
            return await self._notice(interaction, f"{message} {await self._follow(interaction, event_id)}".rstrip())
        try:
            await self._notice(interaction, message)
        finally:  # a lost answer must not keep chat and card from following the change
            pending = await self._follow(interaction, event_id, message, after_member_change=True)
        if pending:
            await self._notice(interaction, "Your change is saved. " + pending)

    async def _follow(self, interaction, event_id, message="", *, after_member_change=False):
        """Update chat, access and card in Discord; returns a notice if that is still pending."""
        async with event_turn(interaction.guild.id, event_id):
            try:
                # Trusted continuation only after the Skill accepted the member mutation.
                result = await call(interaction, "reconcile", {"eventId": event_id}, after_member_change=after_member_change)
            except Exception:
                logging.getLogger(__name__).warning("Event Discord reconciliation is pending", exc_info=True)
                return "Discord access and resource synchronization are pending. Ask staff to review Event Manager health."
        if after_member_change and message == HOST_TRANSFER_MESSAGE:
            try:
                await announce_host_transfer(interaction, event_id, result)
            except Exception as error:
                # Notification is not part of the membership transaction.
                # Never retry an uncertain send or roll back a valid transfer.
                logging.getLogger(__name__).warning("Event host transfer notice unavailable guild=%s error=%s",
                    interaction.guild.id, type(error).__name__)
        return ""

    async def _notice(self, interaction, message):
        try:
            await interaction.followup.send(message, ephemeral=True)
        except discord.NotFound as error:
            if error.code != UNKNOWN_CHANNEL:
                raise
            # Deleting an event retires its chat; an action invoked there has no
            # channel left for the final notice. The change itself is complete.
            logging.getLogger(__name__).info("Event result notice skipped; invoking channel was retired guild=%s",
                interaction.guild.id)

    @lfg.command(name="edit", description="Edit the current event or pick one from My Events.")
    async def edit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "edit")

    @lfg.command(name="manage", description="Open the current event or your event list.")
    async def manage(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "manage")

    @lfg.command(name="attendance", description="Plan attendance for upcoming sessions.")
    async def attendance(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not supports_attendance(interaction):
            return await interaction.followup.send("Attendance planning is unavailable on this server.", ephemeral=True)
        await self.navigate(interaction, "attendance-plan")

    @lfg.command(name="invitations", description="Review your pending event invitations in this server.")
    async def invitations(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.show_invitations(interaction)

    async def show_invitations(self, interaction):
        if not supports_attendance(interaction):
            return await interaction.followup.send("Event invitations are unavailable on this server.", ephemeral=True)
        rows = (await call(interaction, "invitations", {}))["invitations"]
        if not rows:
            return await interaction.followup.send("You have no pending invitations.", ephemeral=True)
        view = InvitationView(self, interaction, rows)
        await interaction.followup.send(view.content(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @lfg.command(name="default-reminder", description="Set the default reminder for new events.")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def default_reminder(self, interaction: discord.Interaction, minutes: str):
        if not interaction.guild or minutes not in ("off", "5", "15", "30", "45"):
            raise ValueError("Choose off, 5, 15, 30, or 45 minutes.")
        db.set_setting(f"event_manager_default_reminder:{interaction.guild.id}", minutes)
        await interaction.response.send_message("Default event reminder saved.", ephemeral=True)

    async def member_action(self, interaction, event_id, action, *, start_at=None, defer_finish=False):
        if action == "join" and supports_applications(interaction):
            state = (await call(interaction, "get", {"eventId": event_id}))["state"]
            if state["config"].get("participationMode") == "application_required" and str(interaction.user.id) not in state["members"]:
                await open_application(self, interaction, event_id)
                return None
        manifest = interaction.client.skill_runtime.registry.get(SKILL).manifest
        if any(contract.id == "event-manager.attendance.v1" for contract in manifest.management_apis.exposes):
            result = await call(interaction, "attendance", {"eventId": event_id, "action": action, "startAt": start_at})
            if defer_finish:
                return result["message"]
            return await self.finish(interaction, event_id, result["message"], after_member_change=True)
        # Existing 0.1.0 hosts can stage the adapter ahead of the Skill update.
        if action == "leave-series":
            raise ValueError("Permanent membership can be changed in Manage Players.")
        detail = await call(interaction, "get", {"eventId": event_id})
        state = detail["state"]
        rows = (await call(interaction, "history", {"eventId": event_id}))["occurrences"]
        available = [row for row in rows if row["status"] in ("scheduled", "active") and
                     (start_at is None or row["startAt"] == start_at)]
        row = min(available, key=lambda item: item["startAt"], default=None)
        actor = str(interaction.user.id)
        members = set(row["participants"]) if row else set()
        if state["config"]["visibility"] != "public" and actor not in members | set(state["members"] + state["invited"]) | {state.get("ownerId")}:
            raise PermissionError("You don't have access to this event.")
        if state["status"] != "active":
            raise ValueError("This event is currently paused. Ask the host to resume it." if state["status"] == "paused" else "This event has ended.")
        if not row:
            raise ValueError("There is no upcoming session for this event.")
        if action == "join" and actor in members:
            return await interaction.followup.send("You're already registered for this session.", ephemeral=True)
        if action == "leave" and actor not in members:
            return await interaction.followup.send("You're not registered for this session.", ephemeral=True)
        if action == "join" and len(members) >= state["config"]["maxPlayers"]:
            raise ValueError("This session is full.")
        members = members | {actor} if action == "join" else members - {actor}
        await call(interaction, "participate", {"eventId": event_id, "startAt": row["startAt"],
            "members": sorted(members), "revision": row["revision"]})
        message = "You joined the next session." if action == "join" else "You left the next session."
        if defer_finish:
            return message
        await self.finish(interaction, event_id, message, after_member_change=True)

    @lfg.command(name="join", description="Join the next session of the current or selected event.")
    async def join(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "join")

    @lfg.command(name="leave", description="Leave a one-time event or skip the next session of a recurring event.")
    async def leave(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "leave")

    @lfg.command(name="participants", description="Manage permanent players and invitations.")
    async def participants(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "players")

    @lfg.command(name="join-code", description="Join a migrated private occurrence using its existing invitation code.")
    async def join_code(self, interaction: discord.Interaction, code: str):
        await interaction.response.defer(ephemeral=True)
        await call(interaction, "join-code", {"code": code.strip()})
        await interaction.followup.send("Participation saved. Discord access will be reconciled.", ephemeral=True)

    @lfg.command(name="cleanup", description="Administrator review of retained deleted event chats.")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def cleanup(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.cleanup_picker(interaction)

    @lfg.command(name="active", description="Open event controls including Pause and Resume.")
    async def active(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "manage")

    @lfg.command(name="convert-schedule", description="Administrator review of an imported recurring schedule.")
    @app_commands.checks.has_permissions(administrator=True)
    async def convert_schedule(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.navigate(interaction, "convert")

    @lfg.command(name="streamer-hub-setup", description="Create or repair the Streamer area (role, guide, calendar, events, cards).")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def streamer_hub_setup(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        from services import streamer_area, streamer_schedule
        changed, failed = [], []
        ok = await streamer_area.ensure(interaction.guild, changed, failed)
        if ok:
            try:
                await streamer_schedule.sync(self.bot.skill_runtime, interaction.guild)
            except Exception as error:
                failed.append(f"[STREAMERS] Calendar refresh pending: {type(error).__name__}")
        lines = changed + failed or ["[STREAMERS] Everything is already set up."]
        await interaction.followup.send("\n".join(lines)[:1900], ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    @lfg.command(name="creation-policy", description="Choose who can create events: the event team or everyone.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(policy=[app_commands.Choice(name="Event team only (members suggest)", value="team"),
                                  app_commands.Choice(name="Everyone", value="everyone")])
    async def creation_policy_command(self, interaction: discord.Interaction, policy: app_commands.Choice[str]):
        if not interaction.guild or policy.value not in CREATION_POLICIES:
            raise ValueError("Choose a policy in your server.")
        db.set_setting(CREATION_POLICY_KEY.format(interaction.guild.id), policy.value)
        await interaction.response.send_message(
            "Event creation: event team only. Members and streamers send a request with Create Event."
            if policy.value == "team" else "Event creation: everyone can create events.", ephemeral=True)

    @lfg.command(name="default-title", description="Set the default title for new events on this server.")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def default_title(self, interaction: discord.Interaction, title: str):
        title = title.strip()
        if not interaction.guild or not 1 <= len(title) <= 100:
            raise ValueError("Enter a title from 1 to 100 characters in your server.")
        db.set_setting(f"event_manager_default_title:{interaction.guild.id}", title)
        await interaction.response.send_message("Default event title saved.", ephemeral=True)

    @commands.Cog.listener()
    async def on_interaction(self, interaction):
        data = interaction.data or {}
        custom_id = str(data.get("custom_id", ""))
        public = re.fullmatch(r"gamerhq:lfg-card:(join|apply|leave|details|share|voice):([0-9a-f]{32}):([0-9]{1,12})", custom_id)
        if public and not interaction.response.is_done() and interaction.guild and interaction.message:
            await interaction.response.defer(ephemeral=True)
            try:
                def resolve():
                    return public_event_cards.resolve_control(interaction.guild, interaction.channel,
                        interaction.message, public[2], int(public[3]))

                async def current_card():
                    identity = resolve()
                    if not identity:
                        raise ValueError("This public card is no longer available.")
                    await require_event_ready(interaction, public=True)
                    event_id, start_at = identity
                    cards = public_event_cards.project(await call(interaction, "list", {}))
                    if event_id not in cards or cards[event_id].start_at != start_at:
                        raise ValueError("This session has changed. Use the updated public event card.")
                    return event_id, start_at, cards

                if public[1] in ("join", "leave"):
                    async def write():
                        # Keep identity/visibility and the attendance write serialized.
                        # finish() reconciles the public projection and takes this same
                        # non-reentrant lock, so it must run after we release it.
                        async with public_event_cards.guild_lock(interaction.guild.id):
                            event_id, start_at, _ = await current_card()
                            return event_id, await self.member_action(
                                interaction, event_id, public[1], start_at=start_at, defer_finish=True)
                    event_id, member_message = await member_write(
                        interaction.guild.id, (resolve() or ("",))[0], write)
                    if member_message is not None:
                        await self.finish(interaction, event_id, member_message, after_member_change=True)
                    return
                async with public_event_cards.guild_lock(interaction.guild.id):
                    event_id, start_at, cards = await current_card()
                    if public[1] == "apply":
                        if not cards[event_id].application_required:
                            raise ValueError("This event changed. Use the updated public card.")
                        await open_application(self, interaction, event_id)
                    elif public[1] == "details":
                        await send_event_details(self, interaction, event_id, start_at)
                    elif public[1] == "voice":
                        await public_card_voice(interaction, event_id, start_at)
                    else:
                        url = public_share_link(interaction.guild, interaction.channel, interaction.message)
                        view = discord.ui.View()
                        view.add_item(discord.ui.Button(label="Open Event", url=url))
                        # Discord has no copy-to-clipboard component; the bare link in a
                        # code box is one tap/double-click to select (owner wish 2026-12-20).
                        await interaction.followup.send(
                            "# Share Event\nCopy the link and send it to other server members:\n"
                            f"```\n{url}\n```"
                            "-# The link opens the event card; it does not join the event.",
                            view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
                # Log why, so a failing card action can be diagnosed (2026-12-22:
                # Join/Share failed in Production without any trace).
                logging.getLogger(__name__).warning(
                    "Public event card action failed action=%s guild=%s error=%s detail=%s",
                    public[1], interaction.guild.id, type(error).__name__, str(error)[:200])
                text = "This public event is no longer available or the action could not be completed."
                if isinstance(error, (ValueError, PermissionError)) and str(error):
                    # These messages are written for members (e.g. "This session has
                    # changed…", "Event Manager is not ready…").
                    text = str(error)[:1500]
                await interaction.followup.send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            return
        card = re.fullmatch(r"gamerhq:event:(manage|voice|invitation):[0-9a-f]{32}", custom_id)
        if card and not interaction.response.is_done() and interaction.guild and interaction.message:
            event_id = event_channel_identity(interaction.channel, guild_id=interaction.guild.id,
                                              message_id=interaction.message.id, control_id=custom_id)
            if not event_id or interaction.message.author.id != interaction.guild.me.id:
                return
            await interaction.response.defer(ephemeral=True)
            try:
                if card[1] == "voice":
                    await join_event_voice(interaction, event_id)
                elif card[1] == "invitation":
                    await review_event_invitation(self, interaction, event_id)
                else:
                    await self.action(interaction, event_id, "manage")
            except (ValueError, PermissionError, ManagementConflictError) as error:
                await interaction.followup.send(str(error)[:300], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            except (discord.HTTPException, SkillManagementError, TimeoutError, OSError):
                await interaction.followup.send("The event action could not be completed. Try again or contact staff.",
                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            return
        match = re.fullmatch(r"gamerhq:lfg:(join|leave):([0-9]+)", str(data.get("custom_id", "")))
        if not match or interaction.response.is_done():
            return
        await interaction.response.defer(ephemeral=True)
        try:
            alias = await call(interaction, "resolve-legacy", {"legacyEventId": int(match[2])})
            if not alias:
                raise ValueError("Legacy reference is unavailable; use /lfg manage.")
            await self.member_action(interaction, alias["eventId"], match[1], start_at=alias["startAt"])
        except (ValueError, PermissionError, RuntimeError) as error:
            await interaction.followup.send(str(error)[:1500], ephemeral=True)

    async def cog_app_command_error(self, interaction, error):
        error = getattr(error, "original", error)
        if isinstance(error, (ValueError, PermissionError, ManagementConflictError, app_commands.CheckFailure)):
            message = str(error)[:300]
        else:
            logging.getLogger(__name__).error("Event interaction failed", exc_info=error)
            message = "Event Manager could not complete this action. Try again or contact a server administrator."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


async def setup(bot):
    from cogs.lobby_moderation import ModeratorEntry
    from cogs.lobby_admin import AdminEntry

    add_shared_entry_view(bot, EventCreateEntry())
    add_shared_entry_view(bot, EventBrowseEntry())
    from services.streamer_area import StreamerGuideView
    add_shared_entry_view(bot, StreamerGuideView())
    from services.streamer_collab import CollabCardView
    add_shared_entry_view(bot, CollabCardView())
    # Native startup does not load the legacy LobbyAdmin cog. Restore the
    # existing managed moderator board without republishing it.
    add_shared_entry_view(bot, ModeratorEntry())
    add_shared_entry_view(bot, AdminEntry())
    await bot.add_cog(EventManager(bot))
