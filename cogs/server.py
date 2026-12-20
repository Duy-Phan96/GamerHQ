from services.response_service import SafeView, command_error, check_admin
from services.tenant_routing import add_shared_entry_view
import re

import discord
from discord import app_commands
from discord.ext import commands

from config import INTRODUCTIONS_CHANNEL_ID
from cogs.report_views import ReportErrors
from services.server_service import ServerMessageError, upsert_fixed_message




def setting_key_for(channel: discord.TextChannel) -> str:
    # Keep the already-tested introductions key so the existing managed message is reused.
    if channel.id == INTRODUCTIONS_CHANNEL_ID:
        return "server_introductions_message_id"
    return f"server_pinned_message_{channel.id}"


def default_copy_for(channel: discord.TextChannel) -> str:
    if _channel_alias(channel.name) in {'introductions', 'newbies'}:
        return ''
    if _channel_alias(channel.name) == 'welcome':
        from services.onboarding_service import WELCOME_COPY
        return WELCOME_COPY
    if _channel_alias(channel.name) == "choose-your-roles":
        from services.role_panel_service import INTRO
        return INTRO
    if _channel_alias(channel.name) == "create-event":
        # Owner decision 2026-12-20: Event Managers run events, members suggest them.
        return ("# 📅 Create Event\n\n"
                "Events on GamerHQ are run by our Event Managers.\n"
                "**Have an idea?** Press **Create Event** and fill in game, day, time and how often. "
                "A private chat with an Event Manager opens and you plan it together. Weekly slots work best.\n"
                "**Event team:** Create Event sets the event up directly.\n"
                "**My Events** shows the events you are in, **Invitations** your private invites.\n"
                "Upcoming events: {public-events}.")
    if _channel_alias(channel.name) == "looking-for-group":
        return ("# 🎯 Looking for Group\n\n"
                "**Find people to play with.**\n"
                "• **Right now:** write in {gaming-chat} and ping your game role.\n"
                "• **Planned:** join an event in {public-events}. Press **Browse Public Events** below for a quick list.\n"
                "• **Your idea:** our Event Managers run the events. Suggest one in {create-event} and plan it with them.\n"
                "Private events are never listed here.")
    title = channel.name.replace("-", " ").title()
    return f"# 📌 {title}\n\nAdd the official GamerHQ channel information here."


CHANNEL_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_-]+)\}")
CHANNEL_MENTION_RE = re.compile(r"<#(\d+)>")


def _channel_alias(name: str) -> str:
    """Normalize decorated Discord channel names to a stable admin placeholder."""
    name = name.lower().strip()
    # GamerHQ channels can be decorated, e.g. "🎮・choose-your-games".
    # Keep only ASCII letters/numbers/hyphens so {choose-your-games} stays stable.
    name = re.sub(r"[^a-z0-9_-]+", "", name)
    return name.strip("-_")


def resolve_channel_placeholders(guild: discord.Guild, text: str) -> str:
    """Turn {channel-name} placeholders into real Discord channel mentions."""
    by_alias: dict[str, list[discord.abc.GuildChannel]] = {}
    for channel in guild.channels:
        if isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel)):
            alias = _channel_alias(channel.name)
            if alias:
                by_alias.setdefault(alias, []).append(channel)

    def replace(match: re.Match) -> str:
        alias = _channel_alias(match.group(1))
        matches = by_alias.get(alias, [])
        if len(matches) != 1:
            return match.group(0)
        return matches[0].mention

    return CHANNEL_PLACEHOLDER_RE.sub(replace, text)


def restore_channel_placeholders(guild: discord.Guild, text: str) -> str:
    """Show stored channel mentions as readable {channel-name} placeholders in the editor."""
    def replace(match: re.Match) -> str:
        channel = guild.get_channel(int(match.group(1)))
        if channel is None:
            return match.group(0)
        alias = _channel_alias(channel.name)
        return "{" + (alias or channel.name) + "}"

    return CHANNEL_MENTION_RE.sub(replace, text)


def managed_channel_view(channel: discord.TextChannel):
    """Attach channel-specific persistent controls without coupling server logic to role internals."""
    if _channel_alias(channel.name) == "choose-your-roles":
        from cogs.roles import build_choose_roles_view
        return build_choose_roles_view()
    if _channel_alias(channel.name) == "looking-for-group":
        from cogs.event_manager import EventBrowseEntry
        return EventBrowseEntry()
    if _channel_alias(channel.name) == "create-event":
        from cogs.event_manager import EventCreateEntry
        return EventCreateEntry()
    return None


async def refresh_lfg_guide_message(guild: discord.Guild):
    """Refresh the official LFG help message without touching member event posts."""
    from services.lfg_service import find_lfg_channel
    channel = find_lfg_channel(guild)
    if not isinstance(channel, discord.TextChannel):
        return None
    return await upsert_fixed_message(
        channel,
        setting_key=setting_key_for(channel),
        content=resolve_channel_placeholders(guild, default_copy_for(channel)),
        pin=True,
        view=managed_channel_view(channel),
    )


class RoleCleanupSelect(discord.ui.Select):
    def __init__(self, *, candidates, selected_ids: set[int]):
        options = []
        for role, reason in candidates[:25]:
            count = len(role.members)
            description = f"{count} member{'s' if count != 1 else ''} • {reason}"[:100]
            options.append(
                discord.SelectOption(
                    label=role.name[:100],
                    value=str(role.id),
                    description=description,
                    default=role.id in selected_ids,
                )
            )
        super().__init__(
            placeholder="Select roles to remove",
            min_values=0,
            max_values=len(options),
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        view.selected_ids = {int(value) for value in self.values}
        await interaction.response.edit_message(
            content=view.render_content(),
            view=RoleCleanupSelectView(
                guild=view.guild,
                admin_id=view.admin_id,
                candidates=view.candidates,
                selected_ids=view.selected_ids,
            ),
        )


class RoleAdminSession(SafeView):
    """Actor-bound role controls recheck current membership and admin rights."""
    session_name = 'menu'

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.admin_id:
            text = f"❌ This {self.session_name} belongs to another admin session."
        else:
            return await check_admin(interaction, self.guild)
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
        return False


class RoleCleanupSelectView(RoleAdminSession):
    session_name = 'cleanup'
    def __init__(self, *, guild: discord.Guild, admin_id: int, candidates, selected_ids: set[int] | None = None):
        super().__init__(timeout=180)
        self.guild = guild
        self.admin_id = admin_id
        self.candidates = candidates[:25]
        self.selected_ids = set(selected_ids or set())
        self.add_item(RoleCleanupSelect(candidates=self.candidates, selected_ids=self.selected_ids))


    def render_content(self) -> str:
        selected = [role for role, _ in self.candidates if role.id in self.selected_ids]
        affected = len({member.id for role in selected for member in role.members})
        lines = [
            "**🧹 Role Cleanup**",
            "Select exactly which roles you want to remove.",
            "Nothing is deleted until the final confirmation.",
            "",
            f"Selected: **{len(selected)}** role(s) • **{affected}** unique member(s) affected",
        ]
        if len(self.candidates) >= 25:
            lines.append("ℹ️ Discord shows up to 25 cleanup candidates at once.")
        return "\n".join(lines)

    @discord.ui.button(label="Continue", emoji="➡️", style=discord.ButtonStyle.primary, row=1)
    async def continue_cleanup(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.selected_ids:
            await interaction.response.send_message("ℹ️ Select at least one role first.", ephemeral=True)
            return
        selected = [(role, reason) for role, reason in self.candidates if role.id in self.selected_ids]
        await interaction.response.edit_message(
            content=render_cleanup_preview(selected),
            view=ConfirmRoleCleanupView(
                guild=self.guild,
                admin_id=self.admin_id,
                candidates=self.candidates,
                selected_ids=self.selected_ids,
            ),
        )

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="**⚙️ Manage GamerHQ Roles**\nSync required base roles, review the current setup or safely clean up old GamerHQ role duplicates.",
            view=RoleAdminView(guild=self.guild, admin_id=self.admin_id),
        )

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.danger, row=1)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Cleanup cancelled. Nothing was deleted.", view=None)
        self.stop()


def render_cleanup_preview(selected) -> str:
    unique_members = {member.id for role, _ in selected for member in role.members}
    lines = [
        "**⚠️ Cleanup Preview**",
        "The following roles will be permanently deleted:",
        "",
    ]
    footer = [
        "",
        f"**{len(selected)} role(s)** selected • **{len(unique_members)} unique member(s)** affected",
        "Members using these roles will lose them.",
    ]
    # Discord rejects messages over 2000 characters (RC40: Continue failed with
    # many hidden-game roles). Keep one line per role and shorten the list.
    budget = 1900 - len("\n".join(lines + footer))
    for index, (role, reason) in enumerate(selected):
        count = len(role.members)
        line = f"• **{role.name}** — 👥 {count} · {reason}"[:180]
        rest = len(selected) - index - 1
        if len(line) + 1 + (len(f"… and {rest} more") + 1 if rest else 0) > budget:
            lines.append(f"… and {len(selected) - index} more")
            break
        lines.append(line)
        budget -= len(line) + 1
    lines.extend(footer)
    return "\n".join(lines)


class ConfirmRoleCleanupView(RoleAdminSession):
    session_name = 'cleanup'
    def __init__(self, *, guild: discord.Guild, admin_id: int, candidates, selected_ids: set[int]):
        super().__init__(timeout=180)
        self.guild = guild
        self.admin_id = admin_id
        self.candidates = candidates
        self.selected_ids = set(selected_ids)


    @discord.ui.button(label="Delete Selected Roles", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.interaction_check(interaction):
            return
        from services.role_service import delete_cleanup_candidates
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await self.interaction_check(interaction):
            return
        deleted, failed = await delete_cleanup_candidates(self.guild, self.selected_ids)
        parts = []
        if deleted:
            parts.append("✅ **Deleted:**\n" + "\n".join(f"• {name}" for name in deleted))
        if failed:
            parts.append("⚠️ **Could not delete:**\n" + "\n".join(f"• {name}" for name in failed))
        if not parts:
            parts.append("ℹ️ Nothing needed to be deleted anymore.")
        await interaction.edit_original_response(content="\n\n".join(parts), view=None)
        self.stop()

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content=RoleCleanupSelectView(
                guild=self.guild,
                admin_id=self.admin_id,
                candidates=self.candidates,
                selected_ids=self.selected_ids,
            ).render_content(),
            view=RoleCleanupSelectView(
                guild=self.guild,
                admin_id=self.admin_id,
                candidates=self.candidates,
                selected_ids=self.selected_ids,
            ),
        )

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Cleanup cancelled. Nothing was deleted.", view=None)
        self.stop()


class ConfirmRoleSyncView(RoleAdminSession):
    session_name = 'sync'
    def __init__(self, *, guild: discord.Guild, admin_id: int):
        super().__init__(timeout=180)
        self.guild = guild
        self.admin_id = admin_id


    @discord.ui.button(label="Confirm Sync", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.interaction_check(interaction):
            return
        from services.role_service import ensure_base_roles
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await self.interaction_check(interaction):
            return
        try:
            resolved, created = await ensure_base_roles(self.guild)
            from services.role_service import ensure_lfg_roles
            from services.role_panel_service import refresh
            await ensure_lfg_roles(self.guild)
            await refresh(self.guild)
        except (discord.HTTPException, ServerMessageError, ValueError) as exc:
            await interaction.edit_original_response(content=f"❌ Role sync failed.\n`{exc}`", view=None)
            return
        created_text = ", ".join(role.name for role in created) if created else "None"
        await interaction.edit_original_response(
            content=(
                f"✅ **Role sync complete.**\n"
                f"Managed base roles: **{len(resolved)}**\n"
                f"Created: {created_text}"
            ),
            view=None,
        )
        self.stop()

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Sync cancelled. Nothing was changed.", view=None)
        self.stop()


class RoleAdminView(RoleAdminSession):
    session_name = 'menu'
    def __init__(self, *, guild: discord.Guild, admin_id: int):
        super().__init__(timeout=180)
        self.guild = guild
        self.admin_id = admin_id


    @discord.ui.button(label="Sync Roles", emoji="🔄", style=discord.ButtonStyle.primary)
    async def sync_roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.role_service import base_role_status, ROLE_GROUPS
        present, missing = base_role_status(self.guild)
        lines = ["**🔄 Role Sync Preview**", ""]
        lines.append(f"✅ Existing/reusable: **{len(present)}**")
        if missing:
            lines.append(f"➕ Missing roles to create: **{len(missing)}**")
            lines.extend(f"• {option.emoji} {option.label}" for _, option in missing)
        else:
            lines.append("➕ Missing roles to create: **0**")
        lines.append("\nNothing changes until you confirm.")
        await interaction.response.edit_message(
            content="\n".join(lines),
            view=ConfirmRoleSyncView(guild=self.guild, admin_id=self.admin_id),
        )

    @discord.ui.button(label="Cleanup Roles", emoji="🧹", style=discord.ButtonStyle.secondary)
    async def cleanup_roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.role_service import cleanup_candidates
        candidates = cleanup_candidates(self.guild)
        if not candidates:
            await interaction.response.edit_message(
                content="✅ **Role Cleanup**\nNo safe GamerHQ role leftovers or duplicates were found.",
                view=RoleAdminView(guild=self.guild, admin_id=self.admin_id),
            )
            return
        view = RoleCleanupSelectView(
            guild=self.guild,
            admin_id=self.admin_id,
            candidates=candidates,
        )
        await interaction.response.edit_message(
            content=view.render_content(),
            view=view,
        )

    @discord.ui.button(label="View Roles", emoji="📋", style=discord.ButtonStyle.secondary)
    async def view_roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.role_service import base_role_status, ROLE_GROUPS
        from database import db
        present, missing = base_role_status(self.guild)
        active_games = [g for g in db.get_selectable_games() if g.get("role_id")]
        lines = ["**📋 GamerHQ Managed Roles**", "", f"**Base roles:** {len(present)} configured / {len(missing)} missing"]
        for group in ROLE_GROUPS:
            names = [role.mention for g, option, role in present if g == group]
            if names:
                lines.append(f"**{group}:** " + " • ".join(names))
        lines.append(f"\n**Active game roles:** {len(active_games)}")
        await interaction.response.edit_message(
            content="\n".join(lines),
            view=RoleAdminView(guild=self.guild, admin_id=self.admin_id),
        )

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.danger, row=1)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Role manager closed.", view=None)
        self.stop()




class ServerSetupView(SafeView):
    def __init__(self, *, guild: discord.Guild, owner_id: int):
        super().__init__(timeout=240)
        self.guild = guild
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id or interaction.user.id != self.guild.owner_id:
            await interaction.response.send_message(
                "❌ Only the Discord server owner can use GamerHQ Server Setup.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Preview Repairs", emoji="🔍", style=discord.ButtonStyle.secondary)
    async def details(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.health_service import scan, summary
        await interaction.response.defer(ephemeral=True)
        findings = await scan(self.guild, interaction.client)
        await interaction.edit_original_response(
            content=summary(findings).replace('# GamerHQ Health', '# REPAIR PREVIEW'),
            view=ServerSetupDetailsView(guild=self.guild, owner_id=self.owner_id),
        )

    @discord.ui.button(label="Repair / Setup", emoji="🔧", style=discord.ButtonStyle.primary)
    async def repair(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.server_setup_service import analyze_server
        report = analyze_server(self.guild)
        await interaction.response.edit_message(
            content=(
                "# 🔧 Repair GamerHQ Server\n\n"
                "Apply the focused onboarding update?\n\n"
                "Migrate old welcome to COMMUNITY/newbies; create the clean START HERE/welcome; move LFG to START HERE, tournaments/giveaways to EVENTS; add guide, private staff suggestions and the read-only Support / MARKETPLACE channels.\n"
                "Custom areas and game categories are left untouched.\n\n"
                "Confirm to continue."
            ),
            view=ConfirmServerRepairView(guild=self.guild, owner_id=self.owner_id),
        )

    @discord.ui.button(label="Close", emoji="✖️", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Server setup closed. Nothing was changed.", view=None)
        self.stop()


class ServerSetupDetailsView(SafeView):
    def __init__(self, *, guild: discord.Guild, owner_id: int):
        super().__init__(timeout=240)
        self.guild = guild
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id or interaction.user.id != self.guild.owner_id:
            await interaction.response.send_message("❌ Only the server owner can use this setup session.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.server_setup_service import analyze_server, render_summary
        report = analyze_server(self.guild)
        await interaction.response.edit_message(
            content=render_summary(self.guild, report),
            view=ServerSetupView(guild=self.guild, owner_id=self.owner_id),
        )

    @discord.ui.button(label="Repair / Setup", emoji="🔧", style=discord.ButtonStyle.primary)
    async def repair(self, interaction: discord.Interaction, button: discord.ui.Button):
        from services.server_setup_service import analyze_server
        report = analyze_server(self.guild)
        await interaction.response.edit_message(
            content=(
                "# 🔧 Repair GamerHQ Server\n\n"
                "Apply the focused onboarding update?\n\n"
                "Updates onboarding channels, posting permissions and canonical guides. Only identifiable obsolete bot pins are removed."
            ),
            view=ConfirmServerRepairView(guild=self.guild, owner_id=self.owner_id),
        )

    @discord.ui.button(label="Close", emoji="✖️", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Server setup closed. Nothing was changed.", view=None)
        self.stop()


class ConfirmServerRepairView(SafeView):
    def __init__(self, *, guild: discord.Guild, owner_id: int):
        super().__init__(timeout=180)
        self.guild = guild
        self.owner_id = owner_id
        self.running = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.guild or interaction.guild.id != self.guild.id or interaction.user.id != self.owner_id or interaction.user.id != self.guild.owner_id:
            await interaction.response.send_message("❌ Only the server owner can confirm server changes.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm Repair", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.interaction_check(interaction):
            return
        if self.running:
            await interaction.response.send_message("⏳ Setup is already running.", ephemeral=True)
            return
        self.running = True
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="⏳ Updating GamerHQ core channels, guides and suggestions…", view=self)

        if interaction.user.id != self.guild.owner_id:
            await interaction.followup.send('Only the current server owner can confirm changes.', ephemeral=True)
            return
        from services.server_setup_service import analyze_server, render_summary, repair_server
        created, failed = await repair_server(self.guild, interaction.client, owner_id=self.owner_id)
        from services.music_bot_service import sync_music_access, render_music_result
        from services.game_area_cleanup import scan_areas
        music_result = await sync_music_access(self.guild)
        areas, _ = scan_areas(self.guild)
        report = analyze_server(self.guild)

        role_notes = [entry.removeprefix('[BOT ROLES] ') for entry in created if entry.startswith('[BOT ROLES] ')]
        created = [entry for entry in created if not entry.startswith('[BOT ROLES] ')]
        lines = ["# GamerHQ Server Repair Finished", "", "**BOT ROLE ASSIGNMENT**", *role_notes, "", render_music_result(music_result), "",
                 f"**GAME AREA CLEANUP**\nCandidates available: {sum(row['safe'] for row in areas)}\nUse `/server cleanup-game-areas` to review them. Nothing was deleted.", ""]
        if created:
            lines.append(f"**Updated ({len(created)}):**")
            lines.extend(f"• {entry}" for entry in created[:8])
            if len(created) > 8:
                lines.append(f"• …and {len(created) - 8} more")
        else:
            lines.append("**Updated:** No structural changes needed.")
        if failed:
            lines.extend(["", f"**⚠️ Failed ({len(failed)}):**"])
            lines.extend(f"• {entry}" for entry in failed[:15])
        lines.extend(["", render_summary(self.guild, report)])
        await interaction.edit_original_response(
            content="\n".join(lines)[:2000],
            view=ServerSetupView(guild=self.guild, owner_id=self.owner_id),
        )
        import logging, time
        logging.getLogger(__name__).warning("repair timestamp=%s actor=%s guild=%s updated=%s failures=%s", int(time.time()), interaction.user.id, self.guild.id, len(created), len(failed) + len(music_result["failures"]))
        self.stop()

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="✖️ Repair cancelled. Nothing was changed.", view=None)
        self.stop()

class AdoptChannelView(SafeView):
    def __init__(self, guild, draft):
        super().__init__(timeout=180)
        self.guild, self.draft = guild, draft
        self.finished = False

    async def interaction_check(self, interaction):
        from services.channel_adoption_service import authorize
        try:
            authorize(self.guild, interaction.user)
            if self.finished or interaction.user.id != self.draft['actor_id']:
                raise ServerMessageError('Only the preview author can use this active adoption session.')
        except ServerMessageError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return False
        return True

    @discord.ui.button(label='Confirm Adoption', emoji='✅', style=discord.ButtonStyle.success)
    async def confirm_adoption(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        from services.channel_adoption_service import confirm
        self.finished = True
        await interaction.response.defer()
        try:
            changed = await confirm(self.guild, interaction.user, self.draft, confirmed=True)
            text = 'Desired state saved. Discord was not changed.' if changed else 'No differences to adopt. Nothing changed.'
        except (ServerMessageError, discord.HTTPException) as exc:
            text = str(exc)
        await interaction.edit_original_response(content=text, view=None)
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel_adoption(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.edit_message(content='Adoption cancelled. Nothing changed.', view=None)
        self.stop()


class ServerAdmin(commands.Cog):
    cog_app_command_error = command_error
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def refresh_default_managed_messages(self, guild: discord.Guild):
        from services.onboarding_service import refresh_onboarding
        await refresh_onboarding(guild)

    server = app_commands.Group(
        name="server",
        description="GamerHQ server administration",
        default_permissions=discord.Permissions(administrator=True),
    )

    community = app_commands.Group(name="community", description="GamerHQ community moderation")

    @community.command(name="post", description="Moderator: preview and publish as GamerHQ in the current chat.")
    @app_commands.guild_only()
    async def community_post(self, interaction: discord.Interaction):
        from cogs.community_publishing import open_post
        await open_post(interaction)

    @community.command(name="poll", description="Moderator: create a native Discord poll in the current chat.")
    @app_commands.guild_only()
    @app_commands.describe(multiple="Allow voters to choose multiple answers")
    async def community_poll(self, interaction: discord.Interaction, multiple: bool = False):
        from cogs.community_publishing import open_post
        await open_post(interaction, poll=True, multiple=multiple)

    @community.command(name="forum-post", description="Moderator: create a new topic in a linked Community forum.")
    @app_commands.guild_only()
    async def community_forum_post(self, interaction: discord.Interaction, forum: discord.ForumChannel):
        from cogs.community_publishing import open_post
        await open_post(interaction, forum)

    @server.command(name='health', description='Owner/admin: open the read-only GamerHQ Server Check.')
    async def health(self, interaction: discord.Interaction):
        from cogs.health import open_server_check
        await open_server_check(interaction)

    @server.command(name='adopt', description='Owner/admin: preview and adopt selected public managed channel properties.')
    @app_commands.guild_only()
    @app_commands.choices(aspect=[app_commands.Choice(name=label, value=value) for label, value in
        [('Name / emoji', 'name'), ('Category', 'category'), ('Position', 'position'), ('All supported properties', 'all')]])
    async def adopt(self, interaction: discord.Interaction, channel: discord.TextChannel, aspect: str = 'all'):
        from services.channel_adoption_service import preview, render
        await interaction.response.defer(ephemeral=True)
        try:
            draft = await preview(interaction.guild, interaction.user, channel.id, aspect)
            await interaction.followup.send(render(interaction.guild, draft),
                view=AdoptChannelView(interaction.guild, draft), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())
        except (ServerMessageError, discord.HTTPException) as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @server.command(name='instant-gaming', description='Admin: sync four Instant Gaming feeds, permissions and managed pins.')
    @app_commands.checks.has_permissions(administrator=True)
    async def instant_gaming(self, interaction: discord.Interaction):
        from services.instant_gaming_service import sync
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message('Administrator access required.', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            text = await sync(interaction.guild)
        except (discord.HTTPException, ServerMessageError) as exc:
            text = str(exc)
        await interaction.followup.send(text, ephemeral=True)

    @server.command(name='music-bots-role', description='Admin: configure the existing dedicated Music Bots role.')
    @app_commands.checks.has_permissions(administrator=True)
    async def music_bots_role(self, interaction: discord.Interaction, role: discord.Role):
        from database import db
        from services.music_bot_service import role_key, DENIED_RIGHTS
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message('Administrator access required.', ephemeral=True)
        if role.is_default() or role.managed or any(getattr(role.permissions, name) for name in DENIED_RIGHTS):
            return await interaction.response.send_message('Select a dedicated non-managed role without administrator/moderation permissions.', ephemeral=True)
        db.set_setting(role_key(interaction.guild), role.id)
        await interaction.response.send_message(f'Music Bots role configured: {role.mention}. Run `/server setup` to sync access.', ephemeral=True)

    @server.command(name='cleanup-game-areas', description='Owner/admin: preview unused managed game areas before confirming cleanup.')
    @app_commands.checks.has_permissions(administrator=True)
    async def cleanup_game_areas(self, interaction: discord.Interaction):
        from services.game_area_cleanup import authorized, scan_areas
        from cogs.game_area_cleanup import CleanupPreview
        if not interaction.guild or not authorized(interaction.guild, interaction.user):
            return await interaction.response.send_message('Owner or administrator access required.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        rows, unknown = scan_areas(interaction.guild)
        rows.sort(key=lambda row: (not row['safe'], row['game']['name'].casefold()))
        view = CleanupPreview(interaction.guild, interaction.user.id, rows, unknown)
        await interaction.edit_original_response(content=view.content(), view=view)


    @server.command(name="manage", description="Manage GamerHQ structure, integrations, messages and features.")
    async def server_manage(self, interaction: discord.Interaction):
        from cogs.server_management import open_manage
        await open_manage(interaction)

    @server.command(name="dev", description="Owner: advanced diagnostics and reviewed maintenance tools.")
    async def server_dev(self, interaction: discord.Interaction):
        if not await check_admin(interaction, interaction.guild): return
        if interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can open developer tools.', ephemeral=True)
        from cogs.server_management import DeveloperView
        await interaction.response.send_message('# 🧪 GamerHQ Developer Tools',
            view=DeveloperView(interaction.guild, interaction.user.id), ephemeral=True)

    @server.command(name="setup", description="Owner: first-time GamerHQ setup wizard.")
    async def server_setup(self, interaction: discord.Interaction):
        from cogs.server_management import open_setup
        await open_setup(interaction)

    @server.command(name="repair", description="Owner/admin: preview fixes to already linked managed resources.")
    async def server_repair(self, interaction: discord.Interaction):
        await open_operation(interaction, 'repair')

    @server.command(name="reconcile", description="Owner/admin: link existing Discord resources without creating or deleting them.")
    async def server_reconcile(self, interaction: discord.Interaction):
        await open_operation(interaction, 'reconcile')

    @server.command(name="roles", description="Admin: sync, review and safely clean up GamerHQ-managed roles.")
    @app_commands.checks.has_permissions(administrator=True)
    async def roles(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("❌ This command can only be used inside the GamerHQ server.", ephemeral=True)
            return
        await interaction.response.send_message(
            "**⚙️ Manage GamerHQ Roles**\nSync required base roles, review the current setup or safely clean up old GamerHQ role duplicates.",
            view=RoleAdminView(guild=interaction.guild, admin_id=interaction.user.id),
            ephemeral=True,
        )

    @server.command(name="sync-support", description="Admin: sync and pin Support and partner messages.")
    @app_commands.checks.has_permissions(administrator=True)
    async def sync_support(self, interaction: discord.Interaction):
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message('Administrator access required.', ephemeral=True)
        from services.support_service import sync_support_messages
        await interaction.response.defer(ephemeral=True)
        result = await sync_support_messages(interaction.guild, order=True)
        if result is None:
            text = 'Support channel is not configured. Ask the owner to run `/server setup` first.'
        else:
            text = f'Synchronized {len(result["messages"])} support/partner messages.'
            if result.get('manual_review_channels'):
                text += ' MANUAL_REVIEW: legacy partner channels/custom content retained; inspect before removing.'
            if result.get('retained_messages'):
                text += ' Unrelated legacy message mappings retained for manual review.'
            if result.get('retained_categories'):
                text += ' Nonempty legacy Support category retained; move/review its channels first.'
            if result['pin_failures']:
                text += ' Could not pin: ' + ', '.join(result['pin_failures']) + '. Check permissions and retry.'
        await interaction.followup.send(text, ephemeral=True)

    @server.command(name="pinned-messages", description="Owner/admin: edit GamerHQ-managed pinned messages and buttons.")
    @app_commands.describe(content_update="Optional export JSON or portable content pack; preview before applying.")
    async def pinned_messages(self, interaction: discord.Interaction, content_update: discord.Attachment | None = None):
        from cogs.managed_messages import open_editor, open_batch
        if content_update is None:
            await open_editor(interaction)
        else:
            await open_batch(interaction, content_update)

    @server.command(name='message-duplicates', description='Owner/admin: scan managed messages and review duplicate cleanup.')
    @app_commands.guild_only()
    async def message_duplicates(self, interaction: discord.Interaction, managed_key: str | None = None):
        from services.message_reconciliation import audit
        if not await check_admin(interaction, interaction.guild):
            return
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content='🔄 Reviewing managed messages…\nChecking recent messages and pins in their expected channels.')
        try:
            rows = await audit(interaction.guild, interaction.user, bot=self.bot, managed_key=managed_key)
            view = DuplicateAuditView(interaction.guild, interaction.user.id, rows, self.bot)
            await interaction.edit_original_response(content=view.text(), view=view,
                                            allowed_mentions=discord.AllowedMentions.none())
        except (ServerMessageError, discord.HTTPException) as exc:
            await interaction.edit_original_response(content=str(exc), view=None)


async def open_operation(interaction, mode, *, replace=False, friendly=False, scope=None):
    from services.server_operations import preview
    if not await check_admin(interaction, interaction.guild): return
    await interaction.response.defer(ephemeral=True)
    titles = {'reconcile': 'Reviewing existing resources', 'repair': 'Checking common issues', 'setup': 'Checking missing resources'}
    await interaction.edit_original_response(content=f'🔄 {titles[mode]}…\nChecking the selected resources.', view=None)
    try:
        draft = await preview(interaction.guild, interaction.user, mode, interaction.client, scope=scope)
        view = OperationsView(interaction.guild, draft, interaction.client, friendly=friendly)
        await interaction.edit_original_response(**view.preview_message(include_report=True))
    except TimeoutError:
        await interaction.edit_original_response(content='Checks could not finish while Discord was busy. Nothing was changed; open a fresh preview later.', view=None)
    except (ServerMessageError, discord.HTTPException) as exc:
        await interaction.edit_original_response(content='Checks could not finish. Reopen `/server manage` and review again.' if friendly else str(exc), view=None)


class ResourceChoice(discord.ui.Select):
    def __init__(self, rows, friendly=False):
        self.rows = rows
        super().__init__(placeholder='Review an existing resource', options=[discord.SelectOption(
            label=row['label'][:100], value=str(i), description='Choose the intended resource' if friendly else row['status']) for i, row in enumerate(rows)])

    async def callback(self, interaction):
        row = self.rows[int(self.values[0])]
        parent = self.view
        view = MappingChoiceView(parent, row)
        lines = [f"# Review {discord.utils.escape_markdown(row['label'])}",
                 'Choose which existing resource GamerHQ should manage. Selection only links its ID; nothing is moved or deleted.']
        for resource in row['candidates'][:20]:
            category = getattr(resource, 'category', None)
            if parent.friendly:
                lines.append(f"• {getattr(resource, 'name', 'Managed message')} in {getattr(category, 'name', 'this server')} · {'available' if resource.id in row['safe'] else 'protected; cannot link'}")
            else:
                lines.append(f"ID {resource.id} · {getattr(category, 'name', 'No category')} · Created {discord.utils.snowflake_time(resource.id).date()} · {'eligible' if resource.id in row['safe'] else 'protected; cannot link'}")
            if row['kind'] in ('text', 'voice') and row['name'] in ('general', 'chill-lounge'):
                history = ' · existing message recorded' if getattr(resource, 'last_message_id', None) else ''
                lines.append(f"  ID {resource.id} · {len(resource.overwrites)} permission overwrites retained{history}")
        await interaction.response.edit_message(content='\n'.join(lines)[:1900], view=view, allowed_mentions=discord.AllowedMentions.none())


class CandidateChoice(discord.ui.Select):
    def __init__(self, row, friendly=False):
        super().__init__(placeholder='Choose the intended existing resource', options=[discord.SelectOption(
            label=(getattr(resource, 'name', 'Managed message') if friendly else str(resource.id))[:100], description=getattr(getattr(resource, 'category', None), 'name', 'Existing managed message or role')[:100],
            value=str(resource.id)) for resource in row['candidates'] if resource.id in row['safe']][:25])

    async def callback(self, interaction):
        self.view.parent.choices[self.view.row['key']] = int(self.values[0])
        await interaction.response.edit_message(**self.view.parent.preview_message(include_report=True))
        self.view.stop()


class MappingChoiceView(RoleAdminSession):
    def __init__(self, parent, row):
        super().__init__(timeout=180)
        self.parent, self.row = parent, row
        self.guild, self.admin_id = parent.guild, parent.admin_id
        if row['safe']: self.add_item(CandidateChoice(row, parent.friendly))

    async def interaction_check(self, interaction):
        return await self.parent.interaction_check(interaction)

    @discord.ui.button(label='Ignore for now')
    async def ignore(self, interaction, button):
        self.parent.choices[self.row['key']] = 0
        await interaction.response.edit_message(**self.parent.preview_message(include_report=True))
        self.stop()

    @discord.ui.button(label='Cancel')
    async def cancel(self, interaction, button):
        self.parent.finished = True
        await interaction.response.edit_message(content='Cancelled. No changes applied.', view=None)
        self.stop()


class OperationsView(ReportErrors, RoleAdminSession):
    def __init__(self, guild, draft, bot, *, friendly=False):
        super().__init__(timeout=240)
        self.guild, self.admin_id, self.draft, self.bot = guild, draft['actor_id'], draft, bot
        self.bulk = draft.get('scope') == 'bulk'
        self.page, self.choices, self.finished = (None if self.bulk else 0), {}, False
        self.friendly = friendly
        from cogs.report_views import repair_preview_report
        self.repair_report_text = (repair_preview_report(guild, draft)
                                   if draft['mode'] == 'repair' and self.admin_id == guild.owner_id else None)
        if self.repair_report_text is None:
            self.remove_item(self.download_report)
        self.page_size = 6 if self.bulk else 8
        if self.bulk:
            self.confirm_preview.label = 'Confirm Setup'
        self.refresh_choices()

    @property
    def page_count(self):
        return max(1, (len(self.draft['rows']) + self.page_size - 1) // self.page_size)

    def page_rows(self):
        start = self.page * self.page_size
        return self.draft['rows'][start:start + self.page_size]

    def preview_message(self, *, include_report=False):
        from services.server_operations import bulk_decision, bulk_preview_report
        payload = {'content': self.text(), 'view': self, 'allowed_mentions': discord.AllowedMentions.none()}
        if self.bulk:
            self.confirm_preview.disabled = not any(
                bulk_decision(row, self.choices) in ('create', 'reuse') for row in self.draft['rows'])
            if include_report:
                from io import BytesIO
                report = bulk_preview_report(self.draft, self.choices)
                payload['attachments'] = [discord.File(BytesIO(report.encode('utf-8')), filename='bulk-setup-preview.txt')]
        return payload

    async def interaction_check(self, interaction):
        if self.finished:
            await interaction.response.send_message('This preview is closed. Open a fresh command.', ephemeral=True)
            return False
        return await super().interaction_check(interaction)

    @discord.ui.button(label='Copy Report', row=3, custom_id='gamerhq:report:copy')
    async def copy_report(self, interaction, button):
        if self.draft['mode'] == 'repair':
            from cogs.report_views import send_repair_report
            return await send_repair_report(self, interaction)
        from cogs.report_views import copy_report
        from services.server_operations import bulk_preview_report
        if interaction.user.id != self.guild.owner_id:
            await interaction.response.send_message('Only the server owner can copy this report.', ephemeral=True)
            return
        if self.bulk:
            report = bulk_preview_report(self.draft, self.choices)
        else:
            lines = [f"GamerHQ {self.draft['mode'].title()} Preview", 'Review the listed actions before confirming.']
            lines.extend(f"{row['label']} — {row['status']}. {row.get('reason') or ''}".rstrip()
                         for row in self.draft['rows'])
            report = '\n'.join(lines)
        await copy_report(interaction, report)

    @discord.ui.button(label='Download Report', row=3, custom_id='gamerhq:report:full')
    async def download_report(self, interaction, button):
        from cogs.report_views import send_repair_report
        await send_repair_report(self, interaction, download=True)

    def refresh_choices(self):
        for child in list(self.children):
            if isinstance(child, ResourceChoice): self.remove_item(child)
        if self.bulk:
            rows = [row for row in self.draft['rows'] if row['bulk_action'] == 'choose']
            if self.page is None:
                self.next_page.label = 'Browse details'
            else:
                self.next_page.label = 'Back to summary' if self.page + 1 == self.page_count else 'Next Page'
        elif self.draft['mode'] == 'reconcile':
            rows = [row for row in self.page_rows() if row['candidates'] and row['status'] != 'EXACT_MATCH']
        else:
            return
        if rows:
            self.add_item(ResourceChoice(rows, self.friendly))

    def text(self):
        mode = self.draft['mode']
        if self.bulk:
            return self.bulk_text()
        if self.friendly:
            from cogs.server_management import friendly_plan
            return friendly_plan(self)
        explanations = {'setup': 'Create only missing resources. Existing or uncertain matches must be linked with /server reconcile first.',
                        'repair': 'Fix placement, permissions and pins only for linked resources. Nothing will be created or deleted.',
                        'reconcile': 'Link existing categories, channels, roles and messages. Nothing in Discord will be created, edited or deleted.'}
        from services.server_operations import needs_repair
        lines = [f'# GamerHQ {mode.title()} Preview', explanations[mode]]
        labels = {'EXACT_MATCH': 'Already linked', 'SAFE_ADOPTION': 'Existing match ready to link',
                  'AMBIGUOUS': 'Needs your review', 'MISSING': 'Not found', 'STALE': 'Stored resource no longer found'}
        counts = {status: sum(r['status'] == status for r in self.draft['rows']) for status in ('EXACT_MATCH', 'SAFE_ADOPTION', 'AMBIGUOUS', 'MISSING', 'STALE')}
        lines.append(' · '.join(f'{labels[k]}: {v}' for k, v in counts.items()))
        for row in self.page_rows():
            state = labels[row['status']]
            if mode == 'repair' and needs_repair(self.guild, row): state = 'Repair name/placement/order/permissions/pin/content'
            selected = f" → {self.choices[row['key']] or 'ignored'}" if row['key'] in self.choices else ''
            lines.append(f"• {discord.utils.escape_markdown(row['label'])[:75]}: {state}{selected}")
        lines.append(f"Page {self.page+1}/{self.page_count}. Review pages/matches, then Preview Changes. Safe single matches are linked only on confirmation.")
        return '\n'.join(lines)[:1950]

    def bulk_text(self):
        from services.server_operations import BULK_DECISIONS, bulk_decision
        rows = self.draft['rows']
        decisions = [bulk_decision(row, self.choices) for row in rows]
        kinds = {'category': 'categories', 'text': 'text channels', 'voice': 'voice channels', 'forum': 'forum channels',
                 'role': 'profile roles', 'bot-role': 'bot grouping roles'}
        creates = [row for row, decision in zip(rows, decisions) if decision == 'create']
        lines = ['# Setup All Missing',
                 'Download **bulk-setup-preview.txt** for every resource, reason, dependency, and verified ID.',
                 ' · '.join(f'{label} {decisions.count(state)}' for state, label in BULK_DECISIONS.items()),
                 'Create by type · ' + ', '.join(f"{sum(r['kind'] == kind for r in creates)} {label}"
                                                  for kind, label in kinds.items())]
        if self.page is None:
            lines.append('Review the complete preview before confirming. Use the selector for any offered existing channels.')
            return '\n'.join(lines)
        for row in self.page_rows():
            state = bulk_decision(row, self.choices)
            name = discord.utils.escape_mentions(discord.utils.escape_markdown(row['label']))[:75]
            detail = BULK_DECISIONS[state]
            if state == 'create' and row.get('private'):
                allowed = [discord.utils.escape_mentions(discord.utils.escape_markdown(str(principal.name)))[:20]
                           for principal, overwrite in row['create_overwrites'].items() if overwrite.view_channel is True]
                detail += ' · private' + (' · access ' + ', '.join(sorted(allowed)[:3]) if allowed else '')
            if state in ('skip', 'blocked', 'review') and row.get('reason'):
                detail += ' · ' + row['reason']
            if state in ('reuse', 'choose', 'configured') and row.get('bulk_id'):
                candidate = next(item for item in row['candidates'] if item.id == row['bulk_id'])
                detail += ' · ' + discord.utils.escape_mentions(discord.utils.escape_markdown(candidate.name))[:40]
                detail += f' · ID `{candidate.id}`'
            lines.append(f'• {name} · {detail}')
        lines.append(f'Page {self.page + 1}/{self.page_count}')
        return '\n'.join(lines)[:1950]

    @discord.ui.button(label='Next Page')
    async def next_page(self, interaction, button):
        if self.page is None:
            self.page = 0
        else:
            self.page = (self.page + 1) % self.page_count
            if self.bulk and self.page == 0:
                self.page = None
        self.refresh_choices()
        await interaction.response.edit_message(**self.preview_message())

    @discord.ui.button(label='Preview Changes', style=discord.ButtonStyle.primary)
    async def confirm_preview(self, interaction, button):
        view = ConfirmOperationsView(self)
        if self.draft.get('scope') == 'bulk':
            await view.apply_confirmed(interaction)
            return
        await interaction.response.edit_message(content=self.text()[:1800] + '\n**Confirm to apply this reviewed plan. Changed resources will be skipped.**', view=view)

    @discord.ui.button(label='Cancel')
    async def cancel(self, interaction, button):
        self.finished = True
        await interaction.response.edit_message(content='Cancelled. Nothing changed.', view=None)
        self.stop()


class ConfirmOperationsView(ReportErrors, RoleAdminSession):
    def __init__(self, parent):
        super().__init__(timeout=180)
        self.parent, self.guild, self.admin_id = parent, parent.guild, parent.admin_id
        self.choices = dict(parent.choices)
        if parent.repair_report_text is None:
            self.remove_item(self.copy_report)
            self.remove_item(self.download_report)

    @discord.ui.button(label='Copy Report', row=1, custom_id='gamerhq:report:copy')
    async def copy_report(self, interaction, button):
        from cogs.report_views import send_repair_report
        await send_repair_report(self, interaction)

    @discord.ui.button(label='Download Report', row=1, custom_id='gamerhq:report:full')
    async def download_report(self, interaction, button):
        from cogs.report_views import send_repair_report
        await send_repair_report(self, interaction, download=True)

    @discord.ui.button(label='Confirm Changes', style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        await self.apply_confirmed(interaction)

    async def apply_confirmed(self, interaction):
        from services.server_operations import apply
        if self.parent.finished or not await self.interaction_check(interaction): return
        self.parent.finished = True
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content='🔄 Applying your reviewed changes…\nChecking the affected resources before making changes.', view=None)
        try:
            result = await apply(self.guild, interaction.user, self.parent.draft, self.parent.bot,
                                 confirmed=True, choices=self.choices)
            if self.parent.draft.get('scope') == 'bulk':
                from io import BytesIO
                sections = [(label.replace('_', ' ').title(), items) for label, items in result.items()]
                counts = ' · '.join(f'{label} {len(items)}' for label, items in sections)
                details = '\n\n'.join(label + '\n' + '\n'.join(items) for label, items in sections if items)
                report = discord.File(BytesIO(details.encode()), filename='bulk-setup-results.txt')
                await interaction.edit_original_response(content=counts, attachments=[report], view=None,
                                                         allowed_mentions=discord.AllowedMentions.none())
                self.stop()
                return
            done, skipped = result
            text = f'Applied {len(done)} changes; {len(skipped)} need another review.\n' + '\n'.join(skipped[:8])
            text += '\nRun /server health. After linking channels, rescan reconciliation for their messages. Use /server setup only for missing resources.'
            if self.parent.friendly:
                text = f'Applied {len(done)} changes; {len(skipped)} items need another review.\nOpen `/server manage` to continue. After linking channels, review their messages before adding missing resources.'
            if done and self.parent.draft.get('scope') not in ('structure', 'foundations', 'channels', 'placement'):
                from services.server_log_service import emit
                await emit(self.guild, f"fixes:{self.parent.draft['created']}:{self.admin_id}", '🔧 Server Management Updated',
                    f'{len(done)} reviewed changes applied; {len(skipped)} items need review. Open `/server manage`.')
        except (ServerMessageError, discord.HTTPException, ValueError, TimeoutError) as exc:
            text = 'Stopped safely. Some confirmed changes may already be applied. Run health and open a fresh preview.\n' + str(exc)
            if self.parent.friendly:
                text = 'The operation stopped safely. Some confirmed changes may already have applied. Open `/server manage` for a fresh review.'
        await interaction.edit_original_response(content=text[:1900], view=None)
        self.stop()

    @discord.ui.button(label='Back')
    async def back(self, interaction, button):
        await interaction.response.edit_message(content=self.parent.text(), view=self.parent)
        self.stop()


class DuplicateAuditView(RoleAdminSession):
    def __init__(self, guild, actor_id, rows, bot, *, friendly=False):
        super().__init__(timeout=180)
        self.guild, self.admin_id, self.rows, self.bot = guild, actor_id, rows, bot
        self.page = 0
        self.finished = False
        self.friendly = friendly
        if friendly: self.reconcile.label = 'Review Structure'
        self.review.disabled = not any(row['status'] == 'DUPLICATE' for row in rows)

    async def interaction_check(self, interaction):
        if self.finished:
            await interaction.response.send_message('This scan is already processing or closed.', ephemeral=True)
            return False
        return await super().interaction_check(interaction)

    def text(self):
        count = sum(row['status'] == 'DUPLICATE' for row in self.rows)
        incomplete = sum(row['status'] == 'MANUAL_REVIEW' for row in self.rows)
        lines = ['# Managed Message Duplicate Scan',
                 f'{count} duplicate groups require review. Other reconciliation issues: {incomplete}.']
        for row in self.rows[self.page * 8:(self.page + 1) * 8]:
            icon = '✅' if row['status'] == 'UNIQUE' else '⚠️'
            label = discord.utils.escape_markdown(row['label'])[:90]
            candidates = '?' if row['status'] == 'MANUAL_REVIEW' else len(row['matches'])
            if self.friendly:
                lines.append(f"{icon} **Managed messages** — Candidates: {candidates}. {'Needs review' if row['status'] != 'UNIQUE' else 'Looks good'}")
            else:
                lines.append(f"{icon} **{label}** — {str(row['channel_id'] or 'structure')} — Candidates: {candidates} ({row['status']})")
        lines.append(f'Page {self.page + 1}/{max(1, (len(self.rows) + 7) // 8)}. Nothing has been changed.')
        return '\n'.join(lines)

    @discord.ui.button(label='Review Duplicates', style=discord.ButtonStyle.primary)
    async def review(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.defer(ephemeral=True)
        keys = [r['key'] for r in self.rows if r['status'] == 'DUPLICATE']
        await show_duplicate_review(interaction, self.guild, keys, self.bot)
        self.stop()

    @discord.ui.button(label='Open Reconciliation', style=discord.ButtonStyle.secondary)
    async def reconcile(self, interaction, button):
        if not await self.interaction_check(interaction): return
        self.finished = True
        await open_operation(interaction, 'reconcile', replace=True, friendly=self.friendly)
        self.stop()

    @discord.ui.button(label='Next Page', style=discord.ButtonStyle.secondary)
    async def next_page(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.page = (self.page + 1) % max(1, (len(self.rows) + 7) // 8)
        await interaction.response.edit_message(content=self.text(), view=self, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Close', style=discord.ButtonStyle.secondary)
    async def close(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.edit_message(content='Scan closed. No messages changed.', view=None)
        self.stop()


def duplicate_review_text(draft):
    lines = [f"# {discord.utils.escape_markdown(draft['label'])[:100]}",
             f"Channel: <#{draft['channel_id']}>",
             f"Group candidates: {len(draft['group_ids'])}"]
    for letter, info in zip('AB', draft['metadata']):
        preview = discord.utils.escape_markdown(info['preview']).replace('\n', ' ')[:200]
        lines.append(f"**Candidate {letter}**: https://discord.com/channels/{draft['guild_id']}/{draft['channel_id']}/{info['id']}\n"
                     f"Created: {info['created']} · Edited: {info['edited']}\n"
                     f"Currently managed: {'yes' if info['mapped'] else 'no'}\n{preview}")
    letter = 'AB'[draft['ids'].index(draft['recommended'])]
    lines.append(f"**Recommended: Keep {letter}** — {draft['reason']}\n"
                 'Choosing Keep confirms deletion of only the other displayed message. The kept message and pin are preserved.')
    return '\n\n'.join(lines)


async def show_duplicate_review(interaction, guild, keys, bot, notice=''):
    from services.message_reconciliation import preview
    if not keys:
        await interaction.edit_original_response(content=(notice + '\nReview complete. Open /server manage to continue.').strip(), view=None)
        return
    try:
        draft = await preview(guild, interaction.user, keys[0], bot=bot)
        text = duplicate_review_text(draft)
    except (ServerMessageError, discord.HTTPException) as exc:
        draft = dict(actor_id=interaction.user.id, key=keys[0])
        text = 'This message group needs further review. Nothing removed. Skip or cancel; technical diagnostics are available under /server dev.'
    view = DuplicateMessageView(guild, draft, remaining=keys[1:], bot=bot)
    await interaction.edit_original_response(content=(notice + '\n' + text).strip(), view=view,
                                             allowed_mentions=discord.AllowedMentions.none())


class DuplicateMessageView(RoleAdminSession):
    def __init__(self, guild, draft, *, remaining=(), bot=None):
        super().__init__(timeout=180)
        self.guild, self.admin_id, self.draft = guild, draft['actor_id'], draft
        self.remaining, self.bot = list(remaining), bot
        self.keep_a.disabled = self.keep_b.disabled = 'ids' not in draft
        self.finished = False

    async def interaction_check(self, interaction):
        if self.finished:
            await interaction.response.send_message('This review is already processing or closed.', ephemeral=True)
            return False
        return await super().interaction_check(interaction)

    async def choose(self, interaction, index):
        from services.message_reconciliation import confirm
        if self.finished or not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.defer(ephemeral=True)
        try:
            kept = await confirm(self.guild, interaction.user, self.draft, self.draft['ids'][index], confirmed=True, bot=self.bot)
            text = f'Kept message {kept}; removed only the confirmed duplicate.'
            if len(self.draft.get('group_ids', ())) > 2:
                self.remaining.insert(0, self.draft['key'])
        except (ServerMessageError, discord.HTTPException) as exc:
            text = 'This message group needs a fresh review. No further removals were attempted. Open /server manage; technical diagnostics are available under /server dev.'
        await show_duplicate_review(interaction, self.guild, self.remaining, self.bot, text)
        self.stop()

    @discord.ui.button(label='Keep A / Remove B', style=discord.ButtonStyle.danger)
    async def keep_a(self, interaction, button):
        await self.choose(interaction, 0)

    @discord.ui.button(label='Keep B / Remove A', style=discord.ButtonStyle.danger)
    async def keep_b(self, interaction, button):
        await self.choose(interaction, 1)

    @discord.ui.button(label='Skip', style=discord.ButtonStyle.secondary)
    async def skip(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.defer(ephemeral=True)
        await show_duplicate_review(interaction, self.guild, self.remaining, self.bot, 'Skipped this group; nothing removed from it.')
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        await interaction.response.edit_message(content='Review cancelled. No further messages changed.', view=None)
        self.stop()


async def setup(bot: commands.Bot):
    await bot.add_cog(ServerAdmin(bot))
    from cogs.server_management import OpenManagementView
    add_shared_entry_view(bot, OpenManagementView())
    from services.bot_posts import PostReviewView, SentPostView
    add_shared_entry_view(bot, PostReviewView())
    add_shared_entry_view(bot, SentPostView())


def future_community_copies():
    """Canonical event board text shared by refresh and read-only reconciliation."""
    return {
        "tournaments": (
            "# 🏆 GamerHQ Tournaments\n\n"
            "Community tournaments are coming to GamerHQ!\n\n"
            "As the community grows, we'll start hosting tournaments across different games — "
            "compete, team up and play for the win. 🏆\n\n"
            "**More details coming as GamerHQ grows. 🚀**"
        ),
        "giveaways": (
            "# 🎁 GamerHQ Giveaways\n\n"
            "Giveaways are coming to GamerHQ!\n\n"
            "As our community grows, we'll introduce community giveaways, special events and rewards "
            "for GamerHQ members. 🎉\n\n"
            "**Stay tuned — more is coming. 🚀**"
        ),
    }
async def refresh_future_community_messages(guild: discord.Guild):
    """Keep the tournament/giveaway pins current without guessing identity."""
    from services.community_structure_service import core_channel
    results = []
    for alias, content in future_community_copies().items():
        channel = core_channel(guild, alias)
        if not isinstance(channel, discord.TextChannel):
            continue
        message = await upsert_fixed_message(
            channel,
            setting_key=f"server_future_{alias}_message_id",
            content=content,
            pin=True,
            view=None,
        )
        results.append(message)
    return results
