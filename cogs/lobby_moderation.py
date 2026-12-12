"""Narrow native Event Manager moderation; no legacy tables or role changes."""
import logging
import time

import discord

from database import db, tenants
from services.response_service import SafeView
from services.server_service import ServerMessageError, upsert_fixed_message
from services import team_recruitment_roles as roles
from hosts.gamerhq.event_cutover import owns_events
from skill_runtime import ManagementConflictError
from skill_runtime.runtime.management_router import SkillManagementError
from cogs.event_editor import safe

log = logging.getLogger(__name__)
SKILL = "event-manager"
OPERATIONS = frozenset(("lobby-list", "lobby-close-preview", "lobby-close-confirm"))
ENTRY_ID = "gamerhq:lobby_moderation:open"
CONTENT = "# Lobby Admin · Moderators\nReview public community lobbies and close an eligible session with a reason. Only authorized moderators and administrators can open the private overview."
PAGE_SIZE = 6
EXPECTED_FAILURES = (ValueError, PermissionError, ManagementConflictError, SkillManagementError,
                     ServerMessageError, discord.HTTPException, TimeoutError, OSError)


def board_key(guild):
    return f"lobby_moderation_board:{guild.id}"


def mapping_id(guild, kind, name):
    raw = db.get_setting(f"managed_{kind}:{guild.id}:{name}")
    if not isinstance(raw, (str, int)) or not str(raw).isascii() or not str(raw).isdecimal():
        return None
    value = int(raw)
    return value if 0 < value < 2**64 else None


def supported(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if registry is None or not registry.contains(SKILL):
        return False
    exposed = {api.id for api in registry.get(SKILL).manifest.management_apis.exposes}
    return all(f"event-manager.{operation}.v1" in exposed for operation in OPERATIONS)


def require_native(interaction):
    if (interaction.guild is None or not isinstance(interaction.user, discord.Member)
            or interaction.user.guild.id != interaction.guild.id or interaction.user.bot):
        raise PermissionError("Use Lobby Admin as a current server member.")
    tenants.require_guild(interaction.guild.id)
    if not supported(interaction) or not owns_events(interaction.guild.id):
        raise ValueError("Lobby moderation requires a compatible active Event Manager.")


def bound_channel(interaction):
    guild = interaction.guild
    channel = interaction.channel
    if guild is None or not isinstance(channel, discord.TextChannel):
        return False
    channel_id = mapping_id(guild, "channel", "mod-commands")
    parent_id = mapping_id(guild, "category", "staff")
    return (channel_id is not None and parent_id is not None and channel.guild.id == guild.id
            and channel.id == channel_id and channel.category_id == parent_id)


async def moderator_call(interaction, operation, payload):
    require_native(interaction)
    if operation not in OPERATIONS or not bound_channel(interaction):
        raise PermissionError("Open Lobby Admin in the reviewed moderator channel.")
    from cogs.event_manager import call, require_event_ready
    if operation != "lobby-list":
        # Closing is a safety/recovery action, not authorization to publish
        # new public events. Revoked publication policy must not prevent a
        # moderator closing an already existing eligible public lobby.
        await require_event_ready(interaction, recovery=True)
    # Skill resolves the current trusted role on every call, including list
    # navigation and confirm. No raw Discord permission substitutes for MODERATE.
    return await call(interaction, operation, payload)


async def setup_snapshot(interaction):
    """Review only already configured resources; never add a permission grant."""
    from cogs.lobby_admin import current_admin
    from services.server_operations import wire
    require_native(interaction)
    guild = interaction.guild
    await current_admin(guild, interaction.user.id)
    channel_id = mapping_id(guild, "channel", "mod-commands")
    parent_id = mapping_id(guild, "category", "staff")
    if not channel_id or not parent_id:
        raise ValueError("Review the existing STAFF and mod-commands mappings in Server Structure.")
    channel, parent = await guild.fetch_channel(channel_id), await guild.fetch_channel(parent_id)
    if (not isinstance(channel, discord.TextChannel) or not isinstance(parent, discord.CategoryChannel)
            or channel.guild.id != guild.id or parent.guild.id != guild.id
            or channel.category_id != parent.id
            or channel.overwrites_for(guild.default_role).view_channel is not False
            or parent.overwrites_for(guild.default_role).view_channel is not False):
        raise ValueError("The reviewed moderator channel must remain private.")
    mapping = roles.mapping(guild, roles.MOD)
    if not mapping:
        raise ValueError("Configure the reviewed Community Moderator role first.")
    role, signature = await roles.inspect_role(guild, roles.MOD, mapping["role_id"])
    if signature != mapping or roles.mapping(guild, roles.MOD) != mapping:
        raise ValueError("Moderator role mapping changed; review it first.")
    if not channel.permissions_for(role).view_channel or not channel.permissions_for(role).read_message_history:
        raise ValueError("The moderator role needs its existing reviewed channel access. No permissions were changed.")
    if guild.me is None:
        raise ValueError("Host membership unavailable.")
    bot = await guild.fetch_member(guild.me.id)
    if bot.id != guild.me.id or bot.guild.id != guild.id or not bot.bot:
        raise ValueError("Host membership unavailable.")
    rights = channel.permissions_for(bot)
    if not (rights.view_channel and rights.send_messages and rights.read_message_history and rights.manage_messages):
        raise ValueError("Host cannot publish and pin the moderator panel with its current permissions.")
    await current_admin(guild, interaction.user.id)
    return channel, (guild.id, interaction.user.id, wire(channel), wire(parent), signature,
                     db.get_setting(board_key(guild)))


def known_message(message):
    return (message.content == CONTENT and not message.embeds and not message.attachments
            and any(getattr(component, "custom_id", None) == ENTRY_ID
                    for row in message.components for component in row.children))


async def open_setup(interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        channel, proof = await setup_snapshot(interaction)
    except EXPECTED_FAILURES:
        return await interaction.followup.send("Moderator panel setup is unavailable. Review the current role, channel and Event Manager settings.",
                                              ephemeral=True)
    await interaction.followup.send(f"Publish the Lobby Admin button in {channel.mention}? "
        "No channel or role permissions change. The existing private admin board stays unchanged.",
        view=PublishConfirm(proof), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class PublishConfirm(SafeView):
    def __init__(self, proof):
        super().__init__(timeout=120)
        self.proof = proof
        self.expires = time.monotonic() + 120
        self.used = False

    async def interaction_check(self, interaction):
        if (getattr(interaction.guild, "id", None), interaction.user.id) == self.proof[:2]:
            return True
        await interaction.response.send_message("Open your own administrator review.", ephemeral=True)
        return False

    @discord.ui.button(label="Publish Moderator Panel", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.used or time.monotonic() >= self.expires:
            return await interaction.response.send_message("This review expired or was used.", ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            channel, fresh = await setup_snapshot(interaction)
            if fresh != self.proof:
                raise ValueError("Panel setup changed.")
            await upsert_fixed_message(channel, setting_key=board_key(interaction.guild),
                content=CONTENT, pin=True, view=ModeratorEntry(), recover_match=known_message,
                allowed_mentions=discord.AllowedMentions.none())
        except EXPECTED_FAILURES:
            return await interaction.edit_original_response(content="Panel publication needs review. No permissions were changed.", view=None)
        self.stop()
        await interaction.edit_original_response(content="Moderator Lobby Admin panel published. Existing admin access is unchanged.", view=None)

    @discord.ui.button(label="Cancel")
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.used = True
        self.stop()
        await interaction.response.edit_message(content="Cancelled. No changes.", view=None)


def entry_matches(interaction):
    guild, message = interaction.guild, interaction.message
    return (bound_channel(interaction) and message is not None and guild.me is not None
            and message.author.id == guild.me.id
            and str(message.id) == str(db.get_setting(board_key(guild)) or "")
            and getattr(getattr(message, "channel", None), "id", None) == interaction.channel.id
            and getattr(getattr(message, "guild", None), "id", None) == guild.id
            and known_message(message))


def render(rows, page):
    total = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(0, page), total - 1)
    shown = rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    lines = ["# Lobby Admin", f"Public community lobbies · Page {page + 1}/{total}"]
    for row in shown:
        lines.append(f"**{safe(row['name'].replace(chr(10), ' '), 90)}** · <t:{row['startAt']}:f>\n"
                     f"{row['status'].title()} · {row['registered']}/{row['capacity']} registered")
    if not shown:
        lines.append("No eligible lobbies.")
    lines.append("Only the selected session is closed. Private and official events are not included.")
    return "\n\n".join(lines), shown, page, total


async def open_list(interaction, page=0, *, replace=False):
    rows = (await moderator_call(interaction, "lobby-list", {}))["lobbies"]
    text, shown, page, total = render(rows, page)
    view = ModeratorList(interaction, shown, page, total)
    if replace:
        await interaction.edit_original_response(content=text, view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        await interaction.followup.send(text, view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def private_failure(interaction):
    await interaction.followup.send("Lobby Admin is unavailable or the review changed. Open a new overview; no new closure was requested.",
                                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class ModeratorEntry(SafeView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Lobby Admin", style=discord.ButtonStyle.primary, custom_id=ENTRY_ID)
    async def open(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            if not entry_matches(interaction):
                raise PermissionError("Unknown moderation panel.")
            await open_list(interaction)
        except EXPECTED_FAILURES:
            await private_failure(interaction)


class ModeratorSession(SafeView):
    def __init__(self, interaction, *, timeout=240):
        super().__init__(timeout=timeout)
        self.guild_id, self.actor_id = interaction.guild.id, interaction.user.id

    async def interaction_check(self, interaction):
        if ((getattr(interaction.guild, "id", None), interaction.user.id) == (self.guild_id, self.actor_id)
                and bound_channel(interaction)):
            return True
        await interaction.response.send_message("Open your own Lobby Admin controls.", ephemeral=True)
        return False


class ModeratorList(ModeratorSession):
    def __init__(self, interaction, rows, page, total):
        super().__init__(interaction)
        from cogs.lobby_admin import admin, open_native_overview
        if admin(interaction.guild, interaction.user):
            admin_button = discord.ui.Button(label="Admin Event Management", style=discord.ButtonStyle.secondary, row=2)

            async def open_admin(interaction):
                if await self.interaction_check(interaction):
                    await open_native_overview(interaction)

            admin_button.callback = open_admin
            self.add_item(admin_button)
        if rows:
            picker = discord.ui.Select(placeholder="Choose a lobby to close", options=[
                discord.SelectOption(label=row["name"][:100], value=str(i),
                    description=f"{row['registered']}/{row['capacity']} registered")
                for i, row in enumerate(rows)])
            async def choose(interaction):
                if not await self.interaction_check(interaction):
                    return
                # The modal contains no event data; respond within Discord's
                # interaction deadline. Fresh Skill authority is checked on
                # submit before any preview is returned or mutation attempted.
                try:
                    index = int(picker.values[0])
                    if not 0 <= index < len(rows):
                        raise ValueError("Invalid selection.")
                    await interaction.response.send_modal(CloseReason(interaction, rows[index]))
                except (ValueError, IndexError, TypeError):
                    await interaction.response.send_message("Choose a current lobby.", ephemeral=True)
            picker.callback = choose
            self.add_item(picker)
        for label, delta in (("Previous", -1), ("Refresh", 0), ("Next", 1)):
            button = discord.ui.Button(label=label, disabled=not 0 <= page + delta < total)
            async def navigate(interaction, delta=delta):
                if not await self.interaction_check(interaction):
                    return
                await interaction.response.defer()
                try:
                    await open_list(interaction, page + delta, replace=True)
                except EXPECTED_FAILURES:
                    await interaction.edit_original_response(content="Lobby moderation is no longer available.", view=None)
            button.callback = navigate
            self.add_item(button)


class CloseReason(discord.ui.Modal):
    def __init__(self, interaction, row):
        super().__init__(title="Review Lobby Closure", timeout=120)
        self.guild_id, self.actor_id = interaction.guild.id, interaction.user.id
        self.request = {key: row[key] for key in ("eventId", "startAt", "eventRevision", "occurrenceRevision")}
        self.reason = discord.ui.TextInput(label="Reason", style=discord.TextStyle.paragraph, min_length=1, max_length=300)
        self.add_item(self.reason)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            if (getattr(interaction.guild, "id", None), interaction.user.id) != (self.guild_id, self.actor_id):
                raise PermissionError("Review belongs to another actor.")
            proof = await moderator_call(interaction, "lobby-close-preview", {**self.request, "reason": self.reason.value})
            text = (f"Close **{safe(proof['name'], 100)}** · <t:{proof['startAt']}:F>?\n"
                    f"Reason: {safe(proof['reason'], 300)}\n\n"
                    "Only this session will be cancelled. Other sessions, chat and history remain. "
                    "Occupied voice rooms are retained.")
            await interaction.followup.send(text, view=ModeratorClose(interaction, proof), ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())
        except EXPECTED_FAILURES:
            await private_failure(interaction)


async def synchronize_closed_lobby(interaction, result, proof):
    """Internal exact-event continuation after a committed closure only."""
    if (result.get("state") != "cancelled" or result.get("synchronizationPending") is not True
            or result.get("eventId") != proof["eventId"] or result.get("startAt") != proof["startAt"]):
        raise ValueError("Closure result did not match the reviewed session.")
    from services import public_event_cards
    from cogs.event_manager import require_event_ready
    await require_event_ready(interaction, recovery=True)
    runtime = interaction.client.skill_runtime
    await runtime.call_management(guild_id=interaction.guild.id, skill_id=SKILL,
        contract_id="event-manager.reconcile.v1", payload={"eventId": result["eventId"]})
    await public_event_cards.sync(runtime, interaction.guild, only_event_id=result["eventId"])


class ModeratorClose(ModeratorSession):
    def __init__(self, interaction, proof):
        super().__init__(interaction, timeout=120)
        self.proof = proof
        self.expires = time.monotonic() + 120
        self.used = False

    @discord.ui.button(label="Confirm Close Session", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.used or time.monotonic() >= self.expires:
            return await interaction.response.send_message("This review expired or was used.", ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            result = await moderator_call(interaction, "lobby-close-confirm",
                                          {"preview": self.proof, "confirmed": True})
        except EXPECTED_FAILURES:
            return await interaction.edit_original_response(content="Closure could not be confirmed. Refresh Lobby Admin before retrying.", view=None)
        try:
            await synchronize_closed_lobby(interaction, result, self.proof)
        except Exception as error:
            log.warning("Lobby closure synchronization pending guild=%s error=%s", self.guild_id, type(error).__name__)
            text = "Closure response received. Refresh Lobby Admin to verify status; Discord synchronization may be pending."
        else:
            text = "Session closed. Event chat and history remain; occupied voice is retained."
        self.stop()
        await interaction.edit_original_response(content=text, view=None, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Cancel")
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.used = True
        self.stop()
        await interaction.response.edit_message(content="Cancelled. No closure requested.", view=None)
