"""Per-change STAFF notices with owner-only details and confirmed Undo."""
from __future__ import annotations

import asyncio
import copy
import logging
import time

import discord
from discord.ext import commands, tasks

from database import db
from services.tenant_routing import add_shared_entry_view, tenant_cycle
from services.onboarding_service import alias
from services.response_service import SafeView
from services.server_service import ServerMessageError
from services import structure_adoption_service as structure
from services import owner_change_feed as feed

NAME = "owner-changelog"
LABEL = "🕘・owner-changelog"
HEADER = "# 🕘 Owner Change Log"
_locks = {}
_setup_locks = {}
log = logging.getLogger(__name__)


def key(guild):
    return f"managed_channel:{guild.id}:{NAME}"


def board_key(guild):
    return f"owner_changelog_board:{guild.id}"


def owner_rights(guild, resource=None):
    """At most three explicit child overwrites; never enumerate all server roles.

    Administrator bypasses Discord ACLs. The channel may therefore expose the
    short resource/action summary to Administrators; detailed before/after
    context and all actions remain protected by owner-only application checks.
    """
    if guild.me is None:
        raise ValueError("Bot membership is unavailable; retry after startup.")
    result = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=False, read_message_history=False, send_messages=False,
            create_public_threads=False, create_private_threads=False,
            send_messages_in_threads=False,
        ),
    }
    owner = guild.get_member(guild.owner_id)
    if owner:
        result[owner] = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False,
            use_application_commands=True,
        )
    result[guild.me] = discord.PermissionOverwrite(
        view_channel=True, read_message_history=True, send_messages=True,
        manage_messages=True, embed_links=True,
    )
    return result


def staff_category(guild):
    raw = db.get_setting(f"managed_category:{guild.id}:staff")
    category = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if not isinstance(category, discord.CategoryChannel):
        matches = [c for c in guild.categories if alias(c.name) == "staff"]
        category = matches[0] if len(matches) == 1 else None
    if not isinstance(category, discord.CategoryChannel):
        raise ValueError("Review the STAFF category first.")
    if category.overwrites_for(guild.default_role).view_channel is not False:
        raise ValueError("STAFF must remain private.")
    return category


def destination(guild):
    raw = db.get_setting(key(guild))
    channel = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if not isinstance(channel, discord.TextChannel) or guild.me is None:
        return None
    try:
        parent = staff_category(guild)
    except ValueError:
        return None
    if channel.category_id != parent.id:
        return None
    owner = guild.get_member(guild.owner_id)
    if channel.overwrites_for(guild.default_role).view_channel is not False:
        return None
    allowed_ids = {guild.owner_id, guild.me.id}
    if any(value.view_channel is True and target.id not in allowed_ids
           for target, value in channel.overwrites.items()):
        return None
    if owner and not channel.permissions_for(owner).view_channel:
        return None
    permissions = channel.permissions_for(guild.me)
    if not (permissions.view_channel and permissions.send_messages and permissions.read_message_history):
        return None
    return channel


def label(change):
    action = {
        "channel_update": "Channel changed", "channel_delete": "Channel deleted",
        "category_update": "Category changed", "category_delete": "Category deleted",
        "message_delete": "Managed message deleted", "layout_update": "Channel layout updated",
        "channels_archive": "Merged channels archived",
        "security_review": "Security review",
    }.get(change["action"], change["action"].replace("_", " ").title())
    return f"#{change['id']} · {action}"


def render(guild):
    # Administrator can read channel messages. Never put detailed history here.
    return (
        HEADER + "\n\nThis launcher stays pinned above new tracked server changes. Changes appear as **individual messages** with "
        "**Undo** and **Details** buttons. Undo opens a private review before confirmation.\n\n"
        "Discord Administrators can see the short resource/action summaries because Administrator bypasses channel ACLs. "
        "Detailed before/after context and actions are available only to the current owner.\n\n"
        "Use **Review / Undo** for earlier history. Deleted channel history cannot be recovered; "
        "some deleted resources offer a replacement instead."
    )


async def refresh_board(guild, *, publish=False):
    channel = destination(guild)
    if channel is None:
        return False
    if publish:
        feed.enable(guild)  # Setup enables future notices, not a historical message dump.
    else:
        # Existing structure._announce calls this immediately after recording a change.
        await feed.flush(guild, include_latest=True)
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        channel = destination(guild)
        if channel is None:
            return False
        content = render(guild)
        from services.server_service import upsert_fixed_message
        if publish:
            await upsert_fixed_message(
                channel, setting_key=board_key(guild), content=content, pin=True,
                view=Entry(), allowed_mentions=discord.AllowedMentions.none(),
                recover_match=lambda m: (m.content or "").startswith(HEADER),
            )
            return True
        raw = db.get_setting(board_key(guild))
        if not raw or not str(raw).isdigit():
            return False
        try:
            message = await channel.fetch_message(int(raw))
        except (discord.NotFound, discord.HTTPException):
            return False
        if not guild.me or message.author.id != guild.me.id:
            return False
        if message.content != content:
            await message.edit(content=content, view=Entry(), allowed_mentions=discord.AllowedMentions.none())
        return True


def details(change):
    def safe(value, limit=100):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]

    grouped = tuple(change.get("grouped_changes") or ())
    if change.get("action", "").startswith("observed_"):
        from services.server_change_observer import detail_text
        text = detail_text(change)
        if grouped:
            lines = [text, "", f"**Related channel moves:** {len(grouped)}"]
            for item in grouped[:12]:
                before, after = item.get("before") or {}, item.get("after") or {}
                name = after.get("name") or before.get("name") or "Unknown channel"
                lines.append(f"- #{safe(name, 80)}")
            if len(grouped) > 12:
                lines.append(f"- …and {len(grouped) - 12} more")
            return "\n".join(lines)[:1950]
        return text

    before, after = change["before"], change["after"]
    resource_type = change.get("resource_type", "resource")
    name = after.get("name") or before.get("name") or "Unknown resource"
    if resource_type == "channel":
        resource = f"#{safe(name, 80)}"
    elif resource_type == "category":
        resource = f"Category **{safe(name, 80)}**"
    elif resource_type == "message":
        resource = "**Managed bot message**"
    else:
        resource = f"{resource_type.title()} **{safe(name, 80)}**"

    status = {
        "APPLIED": "Recorded", "UNDOING": "Undo in progress", "UNDONE": "Undone",
        "RESTORED": "Replacement restored", "REVIEW_REQUIRED": "Needs review",
    }.get(change.get("status"), safe(change.get("status", "Recorded"), 40))

    action = change.get("action")
    lines = [f"# {safe(label(change))}", resource, f"Status: **{status}**", ""]

    if action in {"channel_delete", "category_delete"}:
        lines.append("**What happened:** This resource was deleted from Discord.")
        lines.append("Its old message/channel history cannot be recreated automatically.")
        if action == "channel_delete":
            lines.append("A replacement channel may be available through the recovery action, but it would be a new channel.")
    elif action == "message_delete":
        lines.append("**What happened:** A managed GamerHQ message was deleted.")
        lines.append("The bot can recreate a replacement only after review.")
    elif action == "channels_archive":
        names = ", ".join(f"#{safe(old['name'], 60)}" for old in before.get("resources", {}).values())
        lines.append(f"**What happened:** You archived merged channels: {names}.")
        lines.append("History and pins are kept. Undo restores names, places and permissions.")
    elif action == "layout_update":
        before, after = before.get("resources", {}), after.get("resources", {})
        lines.append("**What happened:** Apply Template brought the server to the new channel layout.")
        renamed = [f"- {safe(old['name'], 60)} → {safe(after[ident]['name'], 60)}"
                   for ident, old in before.items() if old["name"] != after[ident]["name"]]
        moved = [f"#{safe(after[ident]['name'], 60)}" for ident, old in before.items()
                 if old["category_id"] != after[ident]["category_id"]]
        if renamed:
            lines += ["**Renamed:**", *renamed[:12]]
        if moved:
            lines.append("**Moved to another category:** " + ", ".join(moved[:15]))
        lines.append("Undo restores the old names, places and order. The new categories stay, but empty.")
    elif action == "channel_restore":
        lines.append("**What happened:** A replacement channel was created.")
        lines.append("The original deleted history is not part of the replacement.")
    else:
        changes = []
        if before.get("name") != after.get("name"):
            changes.append(f"Renamed **{safe(before.get('name'))}** → **{safe(after.get('name'))}**")
        if before.get("category_id") != after.get("category_id"):
            changes.append("moved to a different category")
        if action == "security_review":
            changes.append("The change needs a security review before GamerHQ adopts it")
        if action == "offline_reconcile":
            changes.append("This difference was detected after GamerHQ came back online")
        if not changes:
            changes.append("The managed Discord resource changed")
        lines.append("**What happened:** " + ". ".join(changes) + ".")

    if change.get("actor_id"):
        lines.append("\nDiscord audit evidence identified an actor for this change.")
    else:
        lines.append("\nDiscord did not provide enough reliable audit evidence to identify who made it.")

    if grouped:
        lines.append(f"\n**Related channel moves:** {len(grouped)}")
        for item in grouped[:12]:
            child_before, child_after = item.get("before") or {}, item.get("after") or {}
            child_name = child_after.get("name") or child_before.get("name") or "Unknown channel"
            lines.append(f"- #{safe(child_name, 80)}")
        if len(grouped) > 12:
            lines.append(f"- …and {len(grouped) - 12} more")

    if feed.can_undo(change):
        lines.append("\n**Undo available:** restores the previous editable state after checking that the resource has not changed again.")
    else:
        lines.append("\n**Undo unavailable:** this change needs manual review or an explicit replacement flow.")

    return "\n".join(lines)[:1950]


class OwnerSession(SafeView):
    def __init__(self, guild_id, owner_id, **kwargs):
        super().__init__(**kwargs)
        self.guild_id, self.owner_id = int(guild_id), int(owner_id)

    async def interaction_check(self, interaction):
        ok = bool(interaction.guild and interaction.guild.id == self.guild_id
                  and interaction.user.id == self.owner_id
                  and interaction.guild.owner_id == interaction.user.id)
        if not ok:
            await interaction.response.send_message("Only the server owner can use this panel.", ephemeral=True)
        return ok


class ChangeNotice(SafeView):
    """Shared persistent handlers; message identity is resolved in SQLite, not RAM."""
    def __init__(self, change=None):
        super().__init__(timeout=None)
        if change is not None:
            self.undo.disabled = not feed.can_undo(change)
            if change.get("status") in {"UNDONE", "RESTORED"}:
                self.undo.label = "Handled"

    async def open_change(self, interaction):
        guild = interaction.guild
        if guild is None or interaction.user.id != guild.owner_id:
            return await interaction.response.send_message("Only the server owner can review or undo this change.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        channel = destination(guild)
        message = interaction.message
        if (interaction.user.id != guild.owner_id or channel is None or message is None
                or interaction.channel_id != channel.id or message.author.id != guild.me.id):
            return await interaction.edit_original_response(content="This notice is not available in the configured Owner Change Log.", view=None)
        change = feed.change_for_message(guild, channel.id, message.id)
        if change is None:
            return await interaction.edit_original_response(content="This notice is no longer linked. Open Review / Undo for the saved history.", view=None)
        await interaction.edit_original_response(content=details(change),
            view=Undo(guild.id, interaction.user.id, change), allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Undo", emoji="↩️", custom_id="gamerhq:owner_changelog:notice:undo",
                       style=discord.ButtonStyle.primary)
    async def undo(self, interaction, button):
        await self.open_change(interaction)

    @discord.ui.button(label="Details", custom_id="gamerhq:owner_changelog:notice:details",
                       style=discord.ButtonStyle.secondary)
    async def review(self, interaction, button):
        await self.open_change(interaction)


class Entry(SafeView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Review / Undo", emoji="↩️", custom_id="gamerhq:owner_changelog:open",
                       style=discord.ButtonStyle.primary)
    async def open(self, interaction, button):
        if not interaction.guild or interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message("Only the server owner can use this panel.", ephemeral=True)
        rows = structure.recent_changes(interaction.guild, 25)
        text = ("Select a tracked change to review." if rows else
                "No tracked changes yet. Supported server configuration changes will appear automatically in this channel.")
        await interaction.response.send_message("# Owner Change History\n" + text,
            view=ChangeList(interaction.guild.id, interaction.user.id, rows), ephemeral=True)


class ChangeList(OwnerSession):
    def __init__(self, guild_id, owner_id, rows):
        super().__init__(guild_id, owner_id, timeout=240)
        if rows:
            select = discord.ui.Select(placeholder="Select a change", options=[
                discord.SelectOption(label=label(row)[:100], value=str(row["id"]),
                    description=(row["logical_key"] + " · " + row["status"])[:100]) for row in rows[:25]])

            async def choose(interaction):
                if not await self.interaction_check(interaction):
                    return
                change = structure.get_change(interaction.guild, int(select.values[0]))
                if not change:
                    return await interaction.response.send_message("Change no longer available.", ephemeral=True)
                await interaction.response.send_message(details(change),
                    view=Undo(interaction.guild.id, interaction.user.id, change),
                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            select.callback = choose
            self.add_item(select)


class Undo(OwnerSession):
    def __init__(self, guild_id, owner_id, change):
        super().__init__(guild_id, owner_id, timeout=120)
        self.change_id, self.snapshot = change["id"], copy.deepcopy(change)
        self.used, self.expires = False, time.monotonic() + 120
        button = discord.ui.Button(label="Confirm Undo", emoji="↩️", style=discord.ButtonStyle.danger,
                                   disabled=not feed.can_undo(change))

        async def callback(interaction):
            if not await self.claim(interaction):
                return
            await interaction.response.defer(ephemeral=True)
            try:
                self.check_current(interaction.guild)
                from services import server_change_observer as observer
                if observer.is_observation(self.snapshot):
                    await observer.undo(interaction.guild, interaction.user, self.change_id, interaction.client)
                else:
                    await observer.undo_legacy(interaction.guild, interaction.user, self.change_id)
                await refresh_board(interaction.guild)
                await interaction.edit_original_response(content=f"✅ Change #{self.change_id} was undone.", view=None)
            except (ValueError, discord.HTTPException, ServerMessageError) as exc:
                await interaction.edit_original_response(content=str(exc), view=None)
            finally:
                self.stop()
        button.callback = callback
        self.add_item(button)

        if change["action"] == "channel_delete" and change["status"] == "APPLIED":
            restore_button = discord.ui.Button(label="Confirm Replacement", emoji="♻️", style=discord.ButtonStyle.secondary)

            async def restore_callback(interaction):
                if not await self.claim(interaction):
                    return
                await interaction.response.defer(ephemeral=True)
                try:
                    self.check_current(interaction.guild)
                    from services import resource_restore_service as restore_service
                    draft = restore_service.preview(interaction.guild, interaction.user, change["logical_key"])
                    resource = await restore_service.restore(interaction.guild, interaction.user, draft)
                    with db.connect() as conn:
                        conn.execute("UPDATE structure_change_log SET status='RESTORED',undone_at=?,undone_by=? "
                                     "WHERE guild_id=? AND id=? AND status='APPLIED'",
                                     (int(time.time()), interaction.user.id, interaction.guild.id, self.change_id))
                    await refresh_board(interaction.guild)
                    await interaction.edit_original_response(content=f"✅ Replacement restored: {resource.mention}\n"
                        "The deleted Discord channel's old message history cannot be recovered.", view=None)
                except (ValueError, discord.HTTPException, ServerMessageError) as exc:
                    await interaction.edit_original_response(content=str(exc), view=None)
                finally:
                    self.stop()
            restore_button.callback = restore_callback
            self.add_item(restore_button)
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)

        async def cancel_callback(interaction):
            if not await self.interaction_check(interaction):
                return
            self.used = True
            await interaction.response.edit_message(content="Cancelled. No changes made.", view=None)
            self.stop()
        cancel.callback = cancel_callback
        self.add_item(cancel)

    async def claim(self, interaction):
        if not await self.interaction_check(interaction):
            return False
        if self.used or time.monotonic() > self.expires:
            await interaction.response.send_message("This confirmation expired or was used. Open the notice again.", ephemeral=True)
            return False
        self.used = True
        return True

    def check_current(self, guild):
        if guild.owner_id != self.owner_id:
            raise ValueError("Server ownership changed. Reopen the review.")
        current = structure.get_change(guild, self.change_id)
        if not current or current != self.snapshot:
            raise ValueError("This change was already handled or changed. Open a fresh review.")


async def open_management(interaction):
    if not interaction.guild or interaction.user.id != interaction.guild.owner_id:
        return await interaction.response.send_message("Only the server owner can configure the Owner Change Log.", ephemeral=True)
    try:
        parent = staff_category(interaction.guild)
        if interaction.guild.me is None:
            raise ValueError("Bot membership is unavailable; retry after startup.")
        raw = db.get_setting(key(interaction.guild))
        current = interaction.guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
        if raw and not isinstance(current, discord.TextChannel):
            raise ValueError("The saved Owner Change Log channel is unavailable. Review its mapping; no duplicate was created.")
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    await interaction.response.send_message(
        f"{HEADER}\nCreate or repair **{LABEL}** under **{parent.name}**? "
        "New tracked changes get individual notices with Undo/Details buttons. "
        "Administrators can see generic notices; details and actions are private to you. "
        "This replaces only this channel's access entries with a compact owner/bot allowlist.",
        view=Setup(interaction.guild.id, interaction.user.id, parent.id, current.id if current else None), ephemeral=True)


class Setup(OwnerSession):
    def __init__(self, guild_id, owner_id, parent_id, current_id):
        super().__init__(guild_id, owner_id, timeout=120)
        self.parent_id, self.current_id = parent_id, current_id
        self.used, self.expires = False, time.monotonic() + 120

    @discord.ui.button(label="Confirm Owner Log", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.used or time.monotonic() > self.expires:
            return await interaction.response.send_message("This setup review expired or was used. Open a new review.", ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        try:
            async with _setup_locks.setdefault(guild.id, asyncio.Lock()):
                if interaction.user.id != guild.owner_id:
                    raise ValueError("Server ownership changed. Reopen setup as the current owner.")
                raw = db.get_setting(key(guild))
                if str(raw or "") != str(self.current_id or ""):
                    raise ValueError("The saved channel changed. Reopen setup; no duplicate was created.")
                parent = staff_category(guild)
                if parent.id != self.parent_id:
                    raise ValueError("STAFF changed. Reopen this setup.")
                current = guild.get_channel(self.current_id) if self.current_id else None
                if self.current_id and not isinstance(current, discord.TextChannel):
                    raise ValueError("The saved channel disappeared. Review its mapping; no replacement was created.")
                if current is None:
                    matches = [c for c in guild.text_channels if alias(c.name) == NAME]
                    if matches:
                        raise ValueError("An unmapped owner-changelog channel already exists. Review it before creating another.")
                    rights = owner_rights(guild)
                    reservation = f"owner_changelog_creation:{guild.id}"
                    with db.connect() as conn:
                        if not conn.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (reservation, 'reserved')).rowcount:
                            raise ValueError("A previous creation needs review. No duplicate was created.")
                    try:
                        current = await guild.create_text_channel(
                            LABEL, category=parent, overwrites=rights,
                            topic="Automatic change notices. Details and confirmed Undo are owner-only private responses.",
                            reason="Confirmed GamerHQ owner change log setup")
                    except discord.HTTPException as exc:
                        if exc.status in (400, 403):
                            with db.connect() as conn:
                                conn.execute('DELETE FROM settings WHERE key=?', (reservation,))
                        raise
                    db.set_setting(key(guild), current.id)
                    with db.connect() as conn:
                        conn.execute('DELETE FROM settings WHERE key=?', (reservation,))
                else:
                    updated = await current.edit(category=parent, sync_permissions=False,
                        overwrites=owner_rights(guild, current), reason="Confirmed GamerHQ owner change log repair")
                    if updated is not None:
                        current = updated
                from services.server_operations import GuildSnapshot
                snapshot = GuildSnapshot(guild, [c for c in guild.channels if c.id != current.id] + [current], guild.roles)
                if not await refresh_board(snapshot, publish=True):
                    raise ValueError("The channel was saved, but its private launcher needs review. Reopen Owner Change Log to retry the same channel.")
            await interaction.edit_original_response(content=f"✅ Owner Change Log ready: {current.mention}", view=None)
        except (ValueError, discord.HTTPException, ServerMessageError) as exc:
            text = str(exc) if isinstance(exc, (ValueError, ServerMessageError)) else "Discord could not finish the Owner Change Log setup. Reopen the panel to review the saved state."
            await interaction.edit_original_response(content=text, view=None)
        finally:
            self.stop()


class OwnerChangeLog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        add_shared_entry_view(self.bot, Entry())
        add_shared_entry_view(self.bot, ChangeNotice())
        self.feed_updates.start()

    def cog_unload(self):
        self.feed_updates.cancel()

    @tasks.loop(seconds=60)
    @tenant_cycle
    async def feed_updates(self):
        for guild in self.bot.guilds:
            try:
                await feed.flush(guild)
            except Exception:
                log.warning("Owner change feed recovery deferred guild=%s", guild.id)

    @feed_updates.before_loop
    async def before_feed_updates(self):
        await self.bot.wait_until_ready()
        if getattr(self.bot, 'guild_routes', None) is not None:
            return  # Pilot startup performs no automatic board refresh.
        for guild in self.bot.guilds:
            try:
                if destination(guild) is not None:
                    feed.enable(guild)
                    await refresh_board(guild)
            except Exception:
                log.warning("Owner change feed initialization deferred guild=%s", guild.id)


async def setup(bot):
    await bot.add_cog(OwnerChangeLog(bot))
