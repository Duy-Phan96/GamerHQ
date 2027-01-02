"""Friendly entry points over the existing reviewed server operations."""
import logging
import uuid
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import discord
from database import db
from services.response_service import SafeView, acknowledge, check_admin
from services.server_service import ServerMessageError
from cogs.server import RoleAdminSession
from cogs.report_views import ReportErrors
from skill_runtime.contracts.schedule import DailySchedule, IntervalSchedule, WeeklySchedule, schedule_from_dict

TITLE = '# ⚙️ GamerHQ Server Management\nChoose an area. Every change shows a preview first.\n'
AREA_HINTS = (
    ('Server & Structure', 'check, set up or repair channels, roles and permissions'),
    ('Members', 'onboarding, welcome post, boosters and support'),
    ('Community Features', 'games, Skills (XP, events), pinned messages, lobbies, bots'),
    ('Logs', 'private server log, weekly report and owner change log'),
)

# (area, intro, [(button label, ManagementView method, owner only)])
MANAGE_AREAS = (
    ('Server & Structure', 'Check the server, set up or repair channels and roles, review permissions.', (
        ('Server Check', 'server_check', False), ('Server Structure', 'structure', False),
        ('Roles & Permissions', 'roles', False), ('Host Permission Check', 'host_permissions', True))),
    ('Members', 'Member onboarding, welcome post, member cards, booster perks and the Support entry.', (
        ('Member Onboarding', 'member_onboarding', False), ('Welcome Post', 'welcome_post', False),
        ('Follow Streamers', 'member_cards', False), ('Private Messages', 'member_messages', False),
        ('Friend Links', 'friend_links', False), ('Server Boosters', 'server_boosters', False),
        ('Support & Requests', 'support_entries', True),
        ('Delete Member Data', 'member_erasure', True)),
        ),
    ('Community Features', 'Games, Skills such as XP & Progression and Events, pinned messages, lobbies and external bots.', (
        ('Games', 'games', False), ('Skills', 'skills', False), ('Managed Messages', 'messages', False),
        ('Lobby Admin', 'lobby_admin', False), ('Integrations', 'integrations', False),
        ('Electricity Offer', 'electricity_offer', False), ('Partner Pictures', 'partner_pictures', False))),
    ('Logs', 'Private operational log, weekly team report and owner change log.', (
        ('Server Log', 'server_log', False), ('Weekly Report', 'weekly_report', False),
        ('Owner Change Log', 'owner_changelog', True))),
)


def manage_text(guild):
    """Start screen with one status per area from the last Server Check (no scan here)."""
    from services import area_status
    checked = area_status.latest(guild.id)
    areas = checked[1] if checked else {}
    lines = ['• **Update Server** (owner) — one preview of everything the template sets up, then **Apply Template**']
    for name, hint in AREA_HINTS:
        status = areas.get(name)
        count = len(status.open_points) if status else 0
        lines.append(f'{status.icon if status else "•"} **{name}** — {hint}'
                     + (f' · **{count} to review**' if count else ''))
    lines.append('• **Help** — where to find what')
    if checked:
        lines.append(f'-# Status from the Server Check <t:{int(checked[0])}:R>. ✅ nothing to do · '
                     '💡 recommendation · ⚠️ needs a look · ❌ critical')
    return TITLE + '\n'.join(lines)


SECTIONS = ('Core Server', 'Integrations', 'Roles & Permissions', 'Features', 'Review', 'Finish')

_RECURRING_LIST_API = "recurring-posts.list.v1"
_RECURRING_GET_API = "recurring-posts.get.v1"
_RECURRING_CREATE_API = "recurring-posts.create.v1"
_RECURRING_DESCRIBE_API = "recurring-posts.describe.v1"
_RECURRING_VALIDATE_API = "recurring-posts.validate.v1"
_RECURRING_UPDATE_API = "recurring-posts.update.v1"
_RECURRING_SET_ACTIVE_API = "recurring-posts.set-active.v1"
_RECURRING_DELETE_PREVIEW_API = "recurring-posts.delete-preview.v1"
_RECURRING_DELETE_API = "recurring-posts.delete.v1"

_PROGRESSION_GET_CONFIG_API = "progression.get-config.v1"
_PROGRESSION_UPDATE_CONFIG_API = "progression.update-config.v1"


def friendly_plan(view):
    from services.server_operations import PHASE_TITLES, needs_repair
    mode = view.draft['mode']
    scope = view.draft.get('scope')
    title = PHASE_TITLES.get(scope) or {'setup': 'Add Missing Resources', 'repair': 'Preview Fixes', 'reconcile': 'Review Structure'}[mode]
    if scope == 'messages' and mode == 'reconcile':
        title = 'Review Existing Managed Messages'
    lines = ['# ' + title, 'Review every page. Changes require confirmation; resources that change during review are skipped.']
    for row in view.draft['rows'][view.page * 8:(view.page + 1) * 8]:
        label = 'Channel settings need review' if row['kind'] == 'warning' else row['label']
        status = {'EXACT_MATCH': 'Already linked', 'SAFE_ADOPTION': 'Link existing resource',
                  'AMBIGUOUS': 'Choose the intended resource', 'MISSING': 'Not found', 'STALE': 'Previously linked resource is unavailable'}[row['status']]
        if row.get('optional'):
            status = 'Optional channel retained outside setup'
        elif scope == 'structure' and row['status'] == 'SAFE_ADOPTION':
            status = 'Select existing resource to link'
        elif scope in ('channels', 'placement') and row['kind'] in ('text', 'voice', 'forum') and not row.get('destination'):
            status = 'Link or create the intended category first'
        elif scope == 'placement' and row['status'] == 'EXACT_MATCH' and not row.get('placement_name'):
            status = 'Verify existing ownership and access'
        elif mode == 'setup' and (row['status'] == 'MISSING' or not scope and row['status'] == 'STALE') and not row['candidates'] and not row.get('existing_only'):
            status = 'Create missing resource'
            if (policy := row.get('create_overwrites')) is not None:
                allowed = [discord.utils.escape_markdown(str(p.name))[:20] for p, rights in policy.items() if rights.view_channel is True]
                suffix = f' +{len(allowed)-3}' if len(allowed) > 3 else ''
                status += ' · private · allowed: ' + (', '.join(allowed[:3]) + suffix if allowed else 'owner/admin only')
        elif mode == 'repair':
            try:
                if needs_repair(view.guild, row, placement=scope == 'placement'):
                    if scope == 'placement':
                        source = row['resource']
                        current = discord.utils.escape_markdown(source.name)[:40]
                        desired = discord.utils.escape_markdown(row['placement_name'])[:40]
                        parent = discord.utils.escape_markdown(getattr(source.category, 'name', 'No category'))[:40]
                        status = f'{current} in {parent} (ID {source.id}) → {desired} · keep permissions'
                    else:
                        status = 'Update managed placement, permissions or message'
            except ServerMessageError:
                status = 'Needs review before changing'
        if not row.get('optional') and row['status'] == 'AMBIGUOUS' and row.get('reason'):
            status = row['reason']
        if scope in ('channels', 'placement') and (destination := row.get('destination')):
            status += f' → {discord.utils.escape_markdown(destination.name)[:40]}'
        if row['key'] in view.choices:
            choice = view.choices[row['key']]
            status = f'Selected for linking (ID {choice})' if choice else 'Skipped'
        lines.append(f'• {discord.utils.escape_markdown(label)[:80]}: {status}')
    lines.append(f'Page {view.page + 1}/{max(1, (len(view.draft["rows"]) + 7) // 8)}. Preview Changes → Confirm Changes.')
    return '\n'.join(lines)[:1950]


def setup_key(guild):
    return f'server_setup_complete:{guild.id}'


def structure_issues(guild):
    """Cached channels/roles and SQLite only; no message scans on landing pages."""
    from services.server_operations import definitions, mapped, needs_repair
    issues = []
    with db.read_only():
        for row in definitions(guild):
            raw = mapped(row)
            resource = (guild.get_role(int(raw)) if row['kind'] in ('role', 'bot-role') else guild.get_channel(int(raw))) if raw and raw.isdigit() else None
            try:
                issue = resource is None or needs_repair(guild, dict(row, resource=resource, status='EXACT_MATCH'))
            except (ServerMessageError, ValueError):
                issue = True
            if issue:
                issues.append(row['label'])
    return issues


async def open_manage(interaction):
    if not await acknowledge(interaction, '`/server manage`'):
        return
    if await check_admin(interaction, interaction.guild):
        view = ManagementView(interaction.guild, interaction.user.id)
        await interaction.edit_original_response(content=manage_text(interaction.guild), view=view)
        await refresh_area_status(interaction, view)


async def refresh_area_status(interaction, view):
    """Add the area status once the read-only check is done; the menu works meanwhile."""
    from services import area_status, health_service
    guild = interaction.guild
    if area_status.is_fresh(guild.id):
        return
    try:
        area_status.remember(guild.id, await health_service.scan(guild, interaction.client, messages=False))
        if not view.used:   # never overwrite a screen the admin already opened
            await interaction.edit_original_response(content=manage_text(guild))
    except Exception:
        # The status is a hint only: a failed check must not break the menu.
        logging.getLogger(__name__).warning('Area status check failed guild=%s', guild.id, exc_info=True)


async def open_setup(interaction):
    if not await check_admin(interaction, interaction.guild):
        return
    if interaction.user.id != interaction.guild.owner_id:
        return await interaction.response.send_message('Only the server owner can run setup. Use `/server manage` for administration.', ephemeral=True)
    view = ServerTemplatesView(interaction.guild, interaction.user.id)
    await interaction.response.send_message(view.text(), view=view, ephemeral=True)


class OpenManagementView(SafeView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Open Server Management', custom_id='gamerhq:server:manage', style=discord.ButtonStyle.primary)
    async def open(self, interaction, button):
        await open_manage(interaction)


class Menu(RoleAdminSession):
    def __init__(self, guild, actor_id):
        super().__init__(timeout=240)
        self.guild, self.admin_id = guild, actor_id

    def action(self, label, callback, *, row=None, style=discord.ButtonStyle.secondary):
        button = discord.ui.Button(label=label, row=row, style=style)
        button.callback = callback
        self.add_item(button)


async def open_host_permission_check(interaction, *, setup=False):
    from services.discord_permissions import core_permission_report
    guild = interaction.guild
    if not guild or interaction.user.id != guild.owner_id:
        return await interaction.response.send_message('Only the server owner can review Host authorization.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    report = await core_permission_report(guild)
    if interaction.user.id != guild.owner_id:
        return await interaction.edit_original_response(content='Server ownership changed. Reopen the check.', view=None)
    view = HostPermissionView(guild, interaction.user.id, report, setup=setup)
    await interaction.edit_original_response(content=view.text(), view=view,
                                             allowed_mentions=discord.AllowedMentions.none())


class HostPermissionView(Menu):
    def __init__(self, guild, actor_id, report, *, setup=False):
        super().__init__(guild, actor_id)
        self.report, self.setup = report, setup
        optional_missing = any(absent for _, absent in report.get('recommended', ()))
        if (report['state'] == 'MISSING' or optional_missing) and guild.me:
            from services.discord_permissions import core_install_url
            self.add_item(discord.ui.Button(label='Review Discord Authorization',
                url=core_install_url(guild.me.id, guild_id=guild.id)))
        self.action('Refresh Permissions', self.refresh)
        self.action('Back', self.back)

    def text(self):
        from services.discord_permissions import permission_names
        report = self.report
        lines = ['# Host Permission Check', 'Server-level grants checked using the current Discord role inventory.',
                 '**' + report['state'] + '** — ' + report['reason']]
        for name, absent in report['features']:
            lines.append(f"• {name}: " + ('Missing ' + permission_names(absent) if absent else 'Granted'))
        for name, absent in report.get('recommended', ()):
            lines.append(f"• {name} (optional): " + ('Missing ' + permission_names(absent) if absent else 'Granted'))
        if report['state'] == 'MISSING' or any(absent for _, absent in report.get('recommended', ())):
            lines.append('Review the authorization request in Discord, or grant the listed permissions to a role assigned to this bot. Then refresh. No Administrator grant is requested.')
        lines.append('This does not verify channel overrides, role hierarchy, Community setup or Skill-specific capabilities. No permissions were changed.')
        return '\n'.join(lines)

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    async def refresh(self, interaction):
        if await self.interaction_check(interaction):
            await open_host_permission_check(interaction, setup=self.setup)

    async def back(self, interaction):
        if not await self.interaction_check(interaction):
            return
        view = ServerTemplatesView(self.guild, self.admin_id) if self.setup else ManagementView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text() if self.setup else manage_text(self.guild), view=view)


class ManagementView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.used = False
        if actor_id == guild.owner_id:
            self.action('Update Server', self.update_server, style=discord.ButtonStyle.success)
        for area in MANAGE_AREAS:
            async def open_area(interaction, selected=area):
                view = ManageAreaView(self.guild, self.admin_id, selected)
                await interaction.response.edit_message(content=view.text(), view=view)
            self.action(area[0], open_area, style=discord.ButtonStyle.primary)
        self.action('Help', self.features)

    async def interaction_check(self, interaction):
        self.used = True
        return await super().interaction_check(interaction)

    async def update_server(self, interaction):
        """Owner shortcut: the full template preview; nothing changes before Apply Template."""
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message(
                'Only the server owner can update the server structure.', ephemeral=True)
        from services.server_templates import GAMERHQ
        await ServerTemplatesView(self.guild, self.admin_id).preview(interaction, GAMERHQ)

    async def server_check(self, interaction):
        from cogs.health import open_server_check
        await open_server_check(interaction)

    async def host_permissions(self, interaction):
        await open_host_permission_check(interaction)

    async def support_entries(self, interaction):
        from cogs.ticket_entry_repair import open_management
        await open_management(interaction)

    async def lobby_admin(self, interaction):
        from cogs.lobby_admin import open_management
        await open_management(interaction)

    async def owner_changelog(self, interaction):
        from cogs.owner_changelog import open_management
        await open_management(interaction)

    async def games(self, interaction):
        from cogs.game_channels import GamesMenu
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)

    async def structure(self, interaction, *, advanced=False):
        if interaction.user.id == self.guild.owner_id and not advanced:
            view = ServerTemplatesView(self.guild, self.admin_id)
            return await interaction.response.edit_message(content=view.text(), view=view)
        issues = structure_issues(self.guild)
        text = '# 🧱 Server Structure\n' + (f'⚠️ {len(issues)} items need attention.' if issues else '✅ Core structure looks good.')
        text += '\nReview existing resources before applying changes. Message checks run only when requested.'
        await interaction.response.edit_message(content=text, view=StructureView(self.guild, self.admin_id))

    async def roles(self, interaction):
        from cogs.server import RoleAdminView
        await interaction.response.edit_message(content='# Roles & Permissions\nReview and manage GamerHQ roles.',
            view=RoleAdminView(guild=self.guild, admin_id=self.admin_id))

    async def integrations(self, interaction):
        await interaction.response.edit_message(content=integration_text(self.guild), view=IntegrationsView(self.guild, self.admin_id))

    async def messages(self, interaction):
        from cogs.managed_messages import open_editor
        await open_editor(interaction)

    async def member_onboarding(self, interaction):
        await open_member_onboarding(interaction, self.guild, self.admin_id)

    async def server_boosters(self, interaction):
        await open_server_boosters(interaction, self.guild, self.admin_id)

    async def electricity_offer(self, interaction):
        from cogs.electricity_offer import open_settings
        await open_settings(interaction, self.guild, self.admin_id)

    async def partner_pictures(self, interaction):
        from cogs.partner_pictures import open_settings
        await open_settings(interaction, self.guild, self.admin_id)

    async def weekly_report(self, interaction):
        from cogs.weekly_report import open_settings
        await open_settings(interaction, self.guild, self.admin_id)

    async def welcome_post(self, interaction):
        await open_welcome_post(interaction, self.guild, self.admin_id)

    async def member_cards(self, interaction):
        await open_member_cards(interaction, self.guild, self.admin_id)

    async def friend_links(self, interaction):
        from cogs.friend_links import open_settings
        await open_settings(interaction, self.guild, self.admin_id)

    async def member_erasure(self, interaction):
        from cogs.member_erasure import open_erasure
        await open_erasure(interaction, self.guild, self.admin_id)

    async def member_messages(self, interaction):
        from cogs.member_messages import open_settings
        await open_settings(interaction, self.guild, self.admin_id)

    async def skills(self, interaction):
        await open_skills(interaction, self.guild, self.admin_id)

    async def features(self, interaction):
        import config
        await interaction.response.edit_message(content='# ❓ Help\n'
            '• Create or repair channels, roles, `#xp-progression` (owner): **Update Server** → **Apply Template**\n'
            '• Partial previews and repairs: **Server & Structure → Server Structure → Advanced Settings**\n'
            '• Something looks wrong: **Server & Structure → Server Check**\n'
            '• XP, ranks, Say Thanks, Public Board: **Community Features → Skills → XP & Progression → Configure**\n'
            '• Games and game channels: **Community Features → Games**, or `/game-admin set-visible`\n'
            '• Events: `/lfg manage` · Voice rooms: `/voice manage`\n'
            '• Technical tools and Self-Test (owner): `/server dev`\n'
            f'• Streamer Hub beta: {"Enabled" if config.STREAMER_HUB_ENABLED else "Disabled"}\n'
            'Full button list: `docs/ADMIN_MENUS.md` in the GamerHQ repository.',
            view=ManagementView(self.guild, self.admin_id))

    async def server_log(self, interaction):
        from services.server_log_service import channel
        destination = channel(self.guild)
        text = f'Private operational updates: {destination.mention}' if destination else 'The private STAFF log needs attention. Review existing channels, then preview fixes; the owner can add missing resources.'
        await interaction.response.edit_message(content='# 📜 Server Log\n' + text, view=StructureView(self.guild, self.admin_id))



class ManageAreaView(Menu):
    """One area of `/server manage`; buttons reuse the existing ManagementView actions."""

    def __init__(self, guild, actor_id, area):
        super().__init__(guild, actor_id)
        self.area = area
        manager = ManagementView(guild, actor_id)
        name, _intro, entries = area
        for label, method, owner_only in entries:
            if owner_only and actor_id != guild.owner_id:
                continue
            self.action(label, getattr(manager, method))
        self.action('Back to Management', self.back, row=4)

    def text(self):
        from services import area_status
        lines = [f'# ⚙️ {self.area[0]}', self.area[1]]
        checked = area_status.latest(self.guild.id)
        status = checked[1].get(self.area[0]) if checked else None
        if status:
            lines.append('')
            if status.open_points:
                lines.append(f'{status.icon} **{len(status.open_points)} to review**')
                # Unknown findings share one text; show it once with its number.
                grouped = Counter(status.open_points)
                shown = list(grouped.items())[:3]
                lines.extend(f'• **{title}**{f" ({count}×)" if count > 1 else ""}: {step}'
                             for (title, step), count in shown)
                rest = len(status.open_points) - sum(count for _, count in shown)
                if rest:
                    lines.append(f'• … and {rest} more')
                lines.append('All details: **Server & Structure** → **Server Check**.')
            else:
                lines.append('✅ The Server Check found nothing to do here.')
            lines.append(f'-# Checked <t:{int(checked[0])}:R>')
        return '\n'.join(lines)

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


def _member_onboarding_text(guild):
    from services.member_onboarding_service import profile_status

    status = profile_status(guild)
    missing = status["missing"]
    legacy = status["legacy"]
    questions = status["questions"]

    lines = [
        "# 👤 Member Profile & Onboarding",
        "Manage the profile roles and onboarding design members use to personalize GamerHQ.",
        "",
        f"**Profile roles:** {len(status['present'])} ready · {len(missing)} missing",
        f"**Legacy mappings:** {len(legacy)}",
        f"**Default questions:** {len(questions)}",
        "",
        "**Age groups:** Under 18 · 18–20 · 21–22 · 23–24 · 25+",
        "Gender and age remain optional profile choices.",
        "Games onboarding uses a small popular subset; the full library stays in Choose Your Games.",
        "",
        "Use Preview Native Setup to review and publish native onboarding as the server owner.",
    ]
    if legacy:
        lines.append(
            "\n⚠️ Legacy age/language mappings are retained until explicit Repair. "
            "Existing member role assignments are never guessed or silently migrated."
        )
    return "\n".join(lines)[:1950]


def _member_questions_text(guild):
    from services.member_onboarding_service import questions_for_guild

    lines = [
        "# 👋 Onboarding Questions Preview",
        "This is GamerHQ's desired onboarding design. Nothing changes in Discord from this preview.",
        "",
    ]
    for index, question in enumerate(questions_for_guild(guild), start=1):
        flags = []
        flags.append("Required" if question.required else "Optional")
        flags.append("Multiple answers" if question.multiple else "Single answer")
        flags.append("Before join" if question.before_join else "Channels & Roles")
        lines.append(f"**{index}. {question.prompt}**")
        lines.append(" · ".join(flags))
        if question.answers:
            labels = [answer.label for answer in question.answers[:10]]
            lines.append("Answers: " + " · ".join(labels))
            if len(question.answers) > 10:
                lines.append(f"+ {len(question.answers) - 10} more")
        else:
            lines.append("Answers: no selectable games are currently available.")
        lines.append("")
    return "\n".join(lines)[:1950]


async def open_member_onboarding(interaction, guild, actor_id):
    await interaction.response.edit_message(
        content=_member_onboarding_text(guild),
        view=MemberOnboardingView(guild, actor_id),
    )


class MemberOnboardingView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action("Manage Questions", self.manage_questions)
        self.action("Preview Questions", self.preview_questions)
        self.action("Preview Profile Repair", self.review_repair)
        self.action("Discord Setup Guide", self.discord_guide)
        if actor_id == guild.owner_id:
            self.action("Preview Native Setup", self.native_setup)
        self.action("Back to Management", self.back)

    async def manage_questions(self, interaction):
        await open_onboarding_questions(interaction, self.guild, self.admin_id)

    async def preview_questions(self, interaction):
        await interaction.response.edit_message(
            content=_member_questions_text(self.guild),
            view=MemberOnboardingPreviewView(self.guild, self.admin_id),
        )

    async def native_setup(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message("Only the server owner can publish onboarding.", ephemeral=True)
        await interaction.response.edit_message(
            content="# Native Onboarding Setup\nReview Recommended Channels to select managed public Gaming Community template boards automatically. You may instead select channels manually (at least 7, including 5 writable by everyone) or review existing defaults. No changes until confirmation.",
            view=NativeOnboardingChannelsView(self.guild, self.admin_id),
        )

    async def discord_guide(self, interaction):
        # The existing owner menu is the entry point; this inspection is read-only.
        await interaction.response.defer()
        try:
            current = await self.guild.onboarding()
            enabled = "Enabled" if current.enabled else "Disabled"
            status = (
                f"**Discord state:** {enabled} · {len(current.prompts)} questions · "
                f"{len(current.default_channel_ids)} default channels"
            )
        except discord.HTTPException as exc:
            status = f"**Discord state:** Could not read onboarding (HTTP {exc.status})."
        await interaction.edit_original_response(
            content=(
                "# 🔗 Discord Community Onboarding\n"
                + status + "\n\n"
                "Discord supports native onboarding through its official API. "
                "The server owner can use Preview Native Setup → Review Recommended Channels for initial publication.\n\n"
                "**One-time Community setup in Discord Desktop:**\n"
                "Server Settings → Enable Community → Get Started. Select the existing rules channel "
                "and a private staff channel for Community Updates, then complete Discord's setup.\n\n"
                "**Manual fallback in Discord Desktop:**\n"
                "Server Settings → Onboarding → Questions\n"
                "Review Community settings and public default channels first. "
                "Use Preview Questions for prompts and flags; select the existing managed roles. "
                "Age and gender are optional. Keep existing custom questions.\n\n"
                "Discord requires sufficient public default channels and send access under the selected mode. "
                "After publishing, test with a new member before treating onboarding as complete."
            )[:1950],
            view=MemberOnboardingPreviewView(self.guild, self.admin_id),
        )

    async def review_repair(self, interaction):
        from services.member_onboarding_service import profile_status

        status = profile_status(self.guild)
        missing = status["missing"]
        legacy = status["legacy"]
        lines = [
            "# Review Profile Role Repair",
            "This repair only creates/adopts the current GamerHQ profile roles and retires proven legacy mappings.",
            "",
            f"**Missing current roles:** {len(missing)}",
            f"**Legacy mappings to retire:** {len(legacy)}",
            "",
        ]
        if missing:
            lines.extend(
                f"• {group}: {option.emoji} {option.label}"
                for group, option in missing[:15]
            )
        if legacy:
            lines.append("\nLegacy Discord roles and existing member assignments are preserved.")
            lines.append("Only their old GamerHQ profile mappings are retired.")
        if not missing and not legacy:
            lines.append("✅ No profile-role repair is currently needed.")
        lines.append("\nNothing changes until you confirm.")
        await interaction.response.edit_message(
            content="\n".join(lines)[:1950],
            view=MemberOnboardingRepairConfirmView(
                self.guild,
                self.admin_id,
                expected_missing=tuple(option.key for _, option in missing),
                expected_legacy=tuple(legacy),
            ),
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=manage_text(self.guild),
            view=ManagementView(self.guild, self.admin_id),
        )



class NativeOnboardingChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder="Choose public default channels",
                         channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                         min_values=7, max_values=25, row=0)

    async def callback(self, interaction):
        await self.view.review(interaction, tuple(channel.id for channel in self.values))


class NativeOnboardingChannelsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.add_item(NativeOnboardingChannelSelect())
        self.action("Review Recommended Channels", self.recommended, row=1)
        self.action("Review Existing Defaults", self.existing, row=1)
        self.action("Review Recovery", self.recovery, row=1)
        self.action("Review Undo", self.undo, row=1)
        self.action("Back", self.back, row=1)

    async def recommended(self, interaction):
        await self.review(interaction, None, recommended=True)

    async def existing(self, interaction):
        await self.review(interaction, None)

    async def recovery(self, interaction):
        from services.member_onboarding_service import preview_native_recovery
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        try:
            review = await preview_native_recovery(self.guild, interaction.user.id)
        except (ValueError, discord.HTTPException) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else f"Discord read failed (HTTP {exc.status})."
            return await interaction.edit_original_response(content=notice, view=self)
        outcome = ("Discord applied the reviewed change." if review["outcome"] == "APPLIED"
                   else "Discord did not apply the reviewed change.")
        await interaction.edit_original_response(
            content="# Review Native Recovery\n" + outcome + "\nConfirm reconciles the saved operation only. No Discord write.",
            view=NativeOnboardingRecoveryView(self.guild, self.admin_id, review),
        )

    async def undo(self, interaction):
        from services.member_onboarding_service import preview_native_undo
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        try:
            review = await preview_native_undo(self.guild, interaction.user.id)
        except (ValueError, discord.HTTPException) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else f"Discord read failed (HTTP {exc.status})."
            return await interaction.edit_original_response(content=notice, view=self)
        current, restore = review["current"], review["restore"]
        prior_ids = {row[0] for row in restore["prompts"]}
        removed = [row[2][1] for row in current["prompts"] if row[0] not in prior_ids]
        lines = ["# Review Native Undo",
                 "Restore the exact previous configuration. Existing member selections may be affected.",
                 "Onboarding: " + ("Enabled" if restore["enabled"] else "Disabled"),
                 "Remove questions: " + (", ".join(discord.utils.escape_markdown(title) for title in removed) or "None"),
                 "Previous default channels: " + (" · ".join(f"<#{cid}>" for cid in restore["channels"]) or "None")]
        await interaction.edit_original_response(
            content="\n".join(lines), allowed_mentions=discord.AllowedMentions.none(),
            view=NativeOnboardingRecoveryView(self.guild, self.admin_id, review, undo=True),
        )

    async def review(self, interaction, channel_ids, *, recommended=False):
        from services.member_onboarding_service import preview_native, native_review_token
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        try:
            plan = await preview_native(self.guild, interaction.user.id, channel_ids,
                                        recommended=recommended)
        except (ValueError, discord.HTTPException) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else f"Discord read failed (HTTP {exc.status})."
            await interaction.edit_original_response(content=notice, view=NativeOnboardingChannelsView(self.guild, self.admin_id))
            return
        await NativeOnboardingConfirmView(
            self.guild, self.admin_id, native_review_token(plan)
        ).render(interaction)

    async def back(self, interaction):
        await open_member_onboarding(interaction, self.guild, self.admin_id)


class NativeOnboardingRecoveryView(Menu):
    def __init__(self, guild, actor_id, reviewed, *, undo=False):
        super().__init__(guild, actor_id)
        self.reviewed, self.used, self.undo = reviewed, False, undo
        self.action("Confirm Undo" if undo else "Confirm Recovery", self.confirm,
                    style=discord.ButtonStyle.danger if undo else discord.ButtonStyle.success)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        from services.member_onboarding_service import confirm_native_recovery, confirm_native_undo
        if not await self.interaction_check(interaction):
            return
        if self.used:
            return await interaction.response.send_message("Review already used.", ephemeral=True)
        self.used = True
        await interaction.response.defer()
        try:
            operation = confirm_native_undo if self.undo else confirm_native_recovery
            notice = await operation(self.guild, interaction.user.id, self.reviewed)
        except (ValueError, discord.HTTPException) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else f"Discord read failed (HTTP {exc.status})."
        await interaction.edit_original_response(content=notice, view=NativeOnboardingChannelsView(self.guild, self.admin_id))
        self.stop()

    async def cancel(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.used = True
        self.stop()
        await interaction.response.edit_message(content="Native recovery cancelled.", view=NativeOnboardingChannelsView(self.guild, self.admin_id))


class NativeOnboardingConfirmView(Menu):
    def __init__(self, guild, actor_id, reviewed, page=0):
        super().__init__(guild, actor_id)
        self.reviewed, self.used, self.page = reviewed, False, page
        self.pages = [(key, False) for key in reviewed["desired"]]
        self.pages += [(key, True) for key in reviewed["updates"]]
        self.pages += [(key, False) for key in reviewed["removals"]]
        if page > 0:
            self.action("Previous", self.previous)
        if page < len(self.pages):
            self.action("Next", self.next)
        else:
            self.action("Confirm Native Setup", self.confirm, style=discord.ButtonStyle.success)
        self.action("Cancel", self.cancel)

    async def render(self, interaction):
        if self.page == 0:
            lines = ["# Review Native Onboarding",
                     "Foreign questions and existing default channels are preserved.",
                     ("Recommended public Core boards selected automatically."
                      if self.reviewed.get("recommended") else "Manually selected or existing default channels."),
                     "Onboarding will be enabled. Review each question before confirming.",
                     f"**Questions to add:** {len(self.reviewed['additions'])}",
                     f"**Questions to update:** {len(self.reviewed['updates'])}",
                     f"**Managed questions to remove:** {len(self.reviewed['removals'])}",
                     "Changing or removing answers may affect existing Discord selections.",
                     "**Default channels:** " + " · ".join(f"<#{cid}>" for cid in self.reviewed["channels"])]
        else:
            key, old_page = self.pages[self.page - 1]
            removing = key in self.reviewed["removals"]
            if old_page:
                pid = self.reviewed["managed"][key]
                data = next(row[2] for row in self.reviewed["before"]["prompts"] if row[0] == pid)
            else:
                data = self.reviewed["removals"][key] if removing else self.reviewed["desired"][key]
            _, title, single, required, before_join, options = data
            status = ("Previous configuration" if old_page else "Remove managed question" if removing
                      else "New question" if key in self.reviewed["additions"]
                      else "Update managed question" if key in self.reviewed["updates"] else "Already matches")
            lines = ["# " + discord.utils.escape_markdown(title), status,
                     " · ".join(("Required" if required else "Optional",
                                 "Single answer" if single else "Multiple answers",
                                 "Before join" if before_join else "Channels & Roles"))]
            for label, description, emoji, roles, channels in options:
                targets = [f"<@&{rid}>" for rid in roles] + [f"<#{cid}>" for cid in channels]
                lines.append("• " + discord.utils.escape_markdown(label) + " → " + ", ".join(targets))
        lines.append(f"\nPage {self.page + 1}/{len(self.pages) + 1}")
        await interaction.edit_original_response(content="\n".join(lines), view=self,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def _move(self, interaction, page):
        if not await self.interaction_check(interaction):
            return
        if self.used:
            return await interaction.response.send_message("This review was already used.", ephemeral=True)
        self.used = True
        await interaction.response.defer()
        await NativeOnboardingConfirmView(self.guild, self.admin_id, self.reviewed, page).render(interaction)
        self.stop()

    async def previous(self, interaction):
        await self._move(interaction, self.page - 1)

    async def next(self, interaction):
        await self._move(interaction, self.page + 1)

    async def confirm(self, interaction):
        from services.member_onboarding_service import confirm_native
        if not await self.interaction_check(interaction):
            return
        if self.used or self.page != len(self.pages):
            return await interaction.response.send_message("Finish a fresh review before confirming.", ephemeral=True)
        self.used = True
        await interaction.response.defer()
        try:
            notice = await confirm_native(self.guild, interaction.user.id, self.reviewed)
        except ValueError as exc:
            notice = str(exc)
        except discord.HTTPException as exc:
            notice = f"Discord could not confirm native onboarding (HTTP {exc.status}). Review the current state before retrying."
        await interaction.edit_original_response(
            content=notice, view=MemberOnboardingView(self.guild, self.admin_id),
        )
        self.stop()

    async def cancel(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.used = True
        self.stop()
        await open_member_onboarding(interaction, self.guild, self.admin_id)


def _onboarding_question_detail_text(question):
    state = "Enabled" if question.enabled else "Disabled"
    flags = [
        "Required" if question.required else "Optional",
        "Multiple answers" if question.multiple else "Single answer",
        "Before join" if question.before_join else "Channels & Roles",
    ]
    lines = [
        f"# ❓ {discord.utils.escape_markdown(question.prompt)[:100]}",
        f"**Status:** {state}",
        f"**Mode:** {' · '.join(flags)}",
        f"**Answers:** {len(question.answers)}",
        "",
    ]
    if question.answers:
        lines.extend(
            f"• {discord.utils.escape_markdown(answer.label)[:100]}"
            for answer in question.answers[:12]
        )
        if len(question.answers) > 12:
            lines.append(f"• + {len(question.answers) - 12} more")
    else:
        lines.append("No answers are currently available.")
    lines.extend([
        "",
        "Answer lists are generated from GamerHQ-managed roles or the current popular-game subset, "
        "so role/game changes do not require duplicating the list here.",
    ])
    return "\n".join(lines)[:1950]


async def open_onboarding_questions(interaction, guild, actor_id):
    from services.member_onboarding_service import questions_for_guild
    questions = questions_for_guild(guild, include_disabled=True)
    await interaction.response.edit_message(
        content=(
            "# ❓ Manage Onboarding Questions\n"
            "Edit GamerHQ's desired question settings. Answers stay linked to managed roles/games.\n\n"
            "Choose a question below. Changes affect GamerHQ's saved desired state; native Discord Onboarding "
            "must still be applied manually until Discord exposes a supported bot API."
        ),
        view=OnboardingQuestionsView(guild, actor_id, questions),
    )


class OnboardingQuestionPicker(discord.ui.Select):
    def __init__(self, questions):
        super().__init__(
            placeholder="Choose a question",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=question.prompt[:100],
                    value=question.key,
                    description=(
                        ("Enabled" if question.enabled else "Disabled")
                        + " · "
                        + ("Required" if question.required else "Optional")
                    )[:100],
                )
                for question in questions[:25]
            ],
        )

    async def callback(self, interaction):
        from services.member_onboarding_service import load_config, questions_for_guild
        question = next(
            q for q in questions_for_guild(self.view.guild, include_disabled=True)
            if q.key == self.values[0]
        )
        revision = load_config(self.view.guild.id)["revision"]
        await interaction.response.edit_message(
            content=_onboarding_question_detail_text(question),
            view=OnboardingQuestionDetailView(
                self.view.guild,
                self.view.admin_id,
                question,
                revision,
            ),
        )


class OnboardingQuestionsView(Menu):
    def __init__(self, guild, actor_id, questions):
        super().__init__(guild, actor_id)
        self.questions = tuple(questions)
        if self.questions:
            self.add_item(OnboardingQuestionPicker(self.questions))
        self.action("Reset Defaults", self.review_reset)
        self.action("Back", self.back)

    async def review_reset(self, interaction):
        from services.member_onboarding_service import load_config
        revision = load_config(self.guild.id)["revision"]
        await interaction.response.edit_message(
            content=(
                "# Reset Onboarding Questions?\n"
                "This removes GamerHQ question overrides and restores the built-in prompts/flags. "
                "Managed roles, member roles and games are not deleted.\n\n"
                "Nothing changes until you confirm."
            ),
            view=OnboardingResetConfirmView(self.guild, self.admin_id, revision),
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_member_onboarding_text(self.guild),
            view=MemberOnboardingView(self.guild, self.admin_id),
        )


class OnboardingQuestionEditModal(discord.ui.Modal, title="Edit Onboarding Question"):
    prompt = discord.ui.TextInput(
        label="Question",
        placeholder="Short, clear question shown to members",
        required=True,
        min_length=3,
        max_length=100,
    )

    def __init__(self, guild, actor_id, question, revision):
        super().__init__()
        self.guild_id = guild.id
        self.actor_id = actor_id
        self.question_key = question.key
        self.revision = revision
        self.prompt.default = question.prompt

    async def on_submit(self, interaction):
        if (
            not interaction.guild
            or interaction.guild.id != self.guild_id
            or interaction.user.id != self.actor_id
            or not interaction.user.guild_permissions.administrator
        ):
            return await interaction.response.send_message(
                "This editor is no longer authorized. Reopen Member Onboarding.",
                ephemeral=True,
            )
        from services.member_onboarding_service import (
            load_config,
            questions_for_guild,
            save_question_override,
        )
        try:
            save_question_override(
                self.guild_id,
                self.question_key,
                prompt=str(self.prompt.value),
                expected_revision=self.revision,
            )
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        question = next(
            q for q in questions_for_guild(interaction.guild, include_disabled=True)
            if q.key == self.question_key
        )
        revision = load_config(self.guild_id)["revision"]
        await interaction.response.edit_message(
            content=_onboarding_question_detail_text(question),
            view=OnboardingQuestionDetailView(
                interaction.guild,
                self.actor_id,
                question,
                revision,
            ),
        )


class OnboardingQuestionDetailView(Menu):
    def __init__(self, guild, actor_id, question, revision):
        super().__init__(guild, actor_id)
        self.question = question
        self.revision = revision
        self.action("Edit Question", self.edit)
        self.action("Disable" if question.enabled else "Enable", self.toggle_enabled)
        self.action("Make Optional" if question.required else "Make Required", self.toggle_required)
        self.action(
            "Move to Channels & Roles" if question.before_join else "Ask Before Join",
            self.toggle_before_join,
        )
        self.action(
            "Single Answer" if question.multiple else "Allow Multiple",
            self.toggle_multiple,
        )
        self.action("Back", self.back)

    async def _toggle(self, interaction, **change):
        from services.member_onboarding_service import (
            load_config,
            questions_for_guild,
            save_question_override,
        )
        try:
            save_question_override(
                self.guild.id,
                self.question.key,
                expected_revision=self.revision,
                **change,
            )
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        question = next(
            q for q in questions_for_guild(self.guild, include_disabled=True)
            if q.key == self.question.key
        )
        revision = load_config(self.guild.id)["revision"]
        await interaction.response.edit_message(
            content=_onboarding_question_detail_text(question),
            view=OnboardingQuestionDetailView(
                self.guild,
                self.admin_id,
                question,
                revision,
            ),
        )

    async def edit(self, interaction):
        await interaction.response.send_modal(
            OnboardingQuestionEditModal(
                self.guild,
                self.admin_id,
                self.question,
                self.revision,
            )
        )

    async def toggle_enabled(self, interaction):
        await self._toggle(interaction, enabled=not self.question.enabled)

    async def toggle_required(self, interaction):
        await self._toggle(interaction, required=not self.question.required)

    async def toggle_before_join(self, interaction):
        await self._toggle(interaction, before_join=not self.question.before_join)

    async def toggle_multiple(self, interaction):
        await self._toggle(interaction, multiple=not self.question.multiple)

    async def back(self, interaction):
        await open_onboarding_questions(interaction, self.guild, self.admin_id)


class OnboardingResetConfirmView(Menu):
    def __init__(self, guild, actor_id, revision):
        super().__init__(guild, actor_id)
        self.revision = revision
        self.used = False
        self.action("Confirm Reset", self.confirm)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        if self.used:
            return await interaction.response.send_message(
                "This reset review was already used.",
                ephemeral=True,
            )
        self.used = True
        from services.member_onboarding_service import reset_config
        try:
            reset_config(self.guild.id, expected_revision=self.revision)
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        await open_onboarding_questions(interaction, self.guild, self.admin_id)

    async def cancel(self, interaction):
        await open_onboarding_questions(interaction, self.guild, self.admin_id)


class MemberOnboardingPreviewView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action("Back", self.back)

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_member_onboarding_text(self.guild),
            view=MemberOnboardingView(self.guild, self.admin_id),
        )


class MemberOnboardingRepairConfirmView(Menu):
    def __init__(self, guild, actor_id, *, expected_missing, expected_legacy):
        super().__init__(guild, actor_id)
        self.expected_missing = tuple(expected_missing)
        self.expected_legacy = tuple(expected_legacy)
        self.used = False
        self.action("Confirm Repair", self.confirm)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        if self.used:
            return await interaction.response.send_message(
                "This repair review was already used. Reopen Member Onboarding.",
                ephemeral=True,
            )
        from services.member_onboarding_service import profile_status
        current = profile_status(self.guild)
        current_missing = tuple(option.key for _, option in current["missing"])
        current_legacy = tuple(current["legacy"])
        if current_missing != self.expected_missing or current_legacy != self.expected_legacy:
            return await interaction.response.edit_message(
                content="Profile-role state changed while this review was open. Reopen Member Onboarding before repairing.",
                view=MemberOnboardingView(self.guild, self.admin_id),
            )
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            from services.role_panel_service import sync
            await sync(self.guild, repair=True)
            notice = "✅ Profile roles repaired. Existing member roles were preserved."
        except (ValueError, ServerMessageError, discord.HTTPException):
            notice = "❌ Profile role repair could not be completed safely. Review Roles & Permissions and try again."
        await interaction.edit_original_response(
            content=(notice + "\n\n" + _member_onboarding_text(self.guild))[:1950],
            view=MemberOnboardingView(self.guild, self.admin_id),
        )

    async def cancel(self, interaction):
        await interaction.response.edit_message(
            content=_member_onboarding_text(self.guild),
            view=MemberOnboardingView(self.guild, self.admin_id),
        )



def _server_booster_text(guild):
    from services.server_booster_service import status

    try:
        current = status(guild)
    except (ValueError, ServerMessageError) as exc:
        return (
            "# 💎 Server Boosters\n"
            f"⚠️ {discord.utils.escape_markdown(str(exc))[:500]}\n\n"
            "GamerHQ uses Discord's native Server Booster role as the source of truth "
            "and will never create a replacement booster role."
        )

    channel = current["channel"]
    action = current["action"]
    state = {
        "create": "Setup available",
        "adopt": "Existing lounge can be adopted",
        "repair": "Lounge needs repair",
        "ready": "Ready",
    }[action]
    lines = [
        "# 💎 Server Boosters",
        "Reward current Server Boosters with a private community lounge.",
        "",
        f"**Discord Booster role:** {current['role'].mention}",
        f"**Booster lounge:** {channel.mention if channel else 'Not created yet'}",
        f"**Status:** {state}",
        "",
        "Discord owns booster membership. GamerHQ only manages the optional lounge and its access policy.",
        "Future Progression/Achievement Skills may read booster status for badges, but they must not replace Discord's native role.",
    ]
    return "\n".join(lines)[:1950]


async def open_welcome_post(interaction, guild, actor_id, notice=''):
    from services.welcome_post import status_text
    content = ((notice + '\n\n') if notice else '') + status_text(guild)
    await interaction.response.edit_message(content=content[:2000], view=WelcomePostView(guild, actor_id),
                                            allowed_mentions=discord.AllowedMentions.none())


class WelcomePostView(Menu):
    """Switch and text of the card for new members."""
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.welcome_post import is_enabled
        if is_enabled(guild):
            self.action('Turn Off', self.turn_off, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, style=discord.ButtonStyle.success)
        self.action('Show Card', self.show_card)
        self.action('Edit Text', self.edit_text)
        self.action('Back to Management', self.back)

    async def turn_on(self, interaction):
        await self._switch(interaction, True, '✅ New members now get this welcome post.')

    async def turn_off(self, interaction):
        await self._switch(interaction, False, '✅ The welcome post is off.')

    async def _switch(self, interaction, value, notice):
        from services.welcome_post import set_enabled
        if not await check_admin(interaction, self.guild):
            return
        try:
            set_enabled(self.guild, value)
        except ServerMessageError as exc:
            notice = f'❌ {exc}'
        await open_welcome_post(interaction, self.guild, self.admin_id, notice)

    async def show_card(self, interaction):
        from services.welcome_post import message
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(**message(self.guild, interaction.user, self.guild.me.guild_permissions),
                                        ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def edit_text(self, interaction):
        await interaction.response.send_modal(WelcomePostModal(self.guild, self.admin_id))

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


async def open_member_cards(interaction, guild, actor_id, notice=''):
    from services.contact_switch import available
    state = '✅ On' if available(guild.id) else '⏸️ Off'
    text = ('# ⭐ Follow Streamers\n'
            f'**Follow on Streamer Cards:** {state}\n'
            'Followers get a private message when the streamer joins or hosts a public event. Nobody can be followed '
            'before they turn on **Let Members Follow Me** in their Streamer Card settings.\n\n'
            'Normal member cards have **Message** and **Say Thanks** only.\n\n'
            '-# Turn it on only after the privacy text on the website mentions it. '
            'Cards change within about 10 minutes.')
    await interaction.response.edit_message(content=(f'{notice}\n\n' if notice else '') + text,
                                            view=MemberCardsView(guild, actor_id))


class MemberCardsView(Menu):
    """Server-wide switch for Follow on Streamer Cards."""
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.contact_switch import available
        if available(guild.id):
            self.action('Turn Off', self.turn_off, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, style=discord.ButtonStyle.success)
        self.action('Back to Management', self.back)

    async def turn_on(self, interaction):
        await self._switch(interaction, True, '✅ Follow is on.')

    async def turn_off(self, interaction):
        await self._switch(interaction, False, '✅ Follow is off.')

    async def _switch(self, interaction, value, notice):
        from services.contact_switch import set_available
        if not await check_admin(interaction, self.guild):
            return
        set_available(self.guild.id, value)
        await open_member_cards(interaction, self.guild, self.admin_id, notice)
        from services import streamer_area
        try:
            if streamer_area.active(self.guild):  # the guide mentions following only while it is on
                await streamer_area.publish_guide(self.guild)
        except Exception as error:
            logging.getLogger(__name__).warning('Streamer guide not updated after the Follow switch guild=%s (%s)',
                                                self.guild.id, type(error).__name__)

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


class WelcomePostModal(discord.ui.Modal, title='Edit Welcome Post'):
    def __init__(self, guild, actor_id):
        super().__init__()
        from services.welcome_post import MAX_TEXT, template
        self.guild, self.actor_id = guild, actor_id
        self.text = discord.ui.TextInput(
            label='Text (empty = default)', style=discord.TextStyle.paragraph, required=False,
            default=template(guild), max_length=MAX_TEXT,
            placeholder='{member} {server} {guide} {rules} {choose-your-games}')
        self.add_item(self.text)

    async def on_submit(self, interaction):
        from services.welcome_post import set_text
        if interaction.user.id != self.actor_id or not await check_admin(interaction, self.guild):
            return
        try:
            set_text(self.guild, self.text.value)
            notice = '✅ Text saved.'
        except ServerMessageError as exc:
            notice = f'❌ {exc}'
        await open_welcome_post(interaction, self.guild, self.actor_id, notice)


async def open_server_boosters(interaction, guild, actor_id):
    await interaction.response.edit_message(
        content=_server_booster_text(guild),
        view=ServerBoostersView(guild, actor_id),
    )


class ServerBoostersView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action("Preview Booster Setup", self.review)
        self.action("Back to Management", self.back)

    async def review(self, interaction):
        from services.server_booster_service import review_snapshot, status

        try:
            current = status(self.guild)
            snapshot = review_snapshot(self.guild)
        except (ValueError, ServerMessageError) as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)

        action = current["action"]
        if action == "ready":
            text = (
                "# 💎 Server Booster Lounge\n"
                "✅ The lounge already matches GamerHQ's managed booster policy.\n\n"
                "Nothing needs to change."
            )
        elif action == "create":
            text = (
                "# Review Booster Lounge Setup\n"
                "Create **💎・booster-lounge** in COMMUNITY.\n\n"
                "Access will be limited to the native Discord Server Booster role, Staff and GamerHQ."
            )
        elif action == "adopt":
            text = (
                "# Review Booster Lounge Adoption\n"
                f"Adopt {current['channel'].mention} as GamerHQ's booster lounge and apply the managed private access policy."
            )
        else:
            text = (
                "# Review Booster Lounge Repair\n"
                f"Repair {current['channel'].mention} to the managed name, COMMUNITY placement and private Booster/Staff/Bot access policy."
            )
        if action != "ready":
            text += "\n\nUnknown/custom channel grants are removed so a private lounge cannot remain accidentally exposed."
        text += "\n\nNothing changes until you confirm."
        await interaction.response.edit_message(
            content=text[:1950],
            view=ServerBoosterConfirmView(
                self.guild,
                self.admin_id,
                snapshot,
                actionable=action != "ready",
            ),
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=manage_text(self.guild),
            view=ManagementView(self.guild, self.admin_id),
        )


class ServerBoosterConfirmView(Menu):
    def __init__(self, guild, actor_id, snapshot, *, actionable):
        super().__init__(guild, actor_id)
        self.snapshot = dict(snapshot)
        self.used = False
        if actionable:
            self.action("Confirm Setup / Repair", self.confirm)
        self.action("Back", self.back)

    async def confirm(self, interaction):
        if self.used:
            return await interaction.response.send_message(
                "This Booster review was already used. Reopen Server Boosters.",
                ephemeral=True,
            )
        self.used = True
        await interaction.response.defer(ephemeral=True)
        from services.server_booster_service import apply

        try:
            channel, changed = await apply(self.guild, self.snapshot)
            notice = (
                f"✅ Booster lounge {'updated' if changed else 'already ready'}: {channel.mention}"
            )
        except (ValueError, ServerMessageError, discord.HTTPException):
            notice = (
                "❌ Booster lounge setup could not be completed safely. "
                "Reopen Server Boosters and review the current state."
            )
        await interaction.edit_original_response(
            content=(notice + "\n\n" + _server_booster_text(self.guild))[:1950],
            view=ServerBoostersView(self.guild, self.admin_id),
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_server_booster_text(self.guild),
            view=ServerBoostersView(self.guild, self.admin_id),
        )


def _skill_status_label(status):
    if status.missing_capabilities or status.health in ('UNAVAILABLE', 'ERROR', 'FAIL'):
        return '🔴 Unavailable'
    if status.enabled:
        return '🟢 Enabled'
    return '⚪ Disabled'


def _skills_overview_text(statuses):
    lines = [
        '# 🧩 Skills',
        'Manage portable GamerHQ Skills for this server. Enablement is stored per guild; Discord remains an integration, not the source of truth.',
    ]
    if not statuses:
        lines.append('')
        lines.append('No portable Skills are registered in this build yet.')
        return '\n'.join(lines)
    lines.append('')
    for status in statuses[:25]:
        lines.append(
            f'• **{discord.utils.escape_markdown(status.name)[:80]}** '
            f'v{status.version} — {_skill_status_label(status)}'
        )
    if len(statuses) > 25:
        lines.append(f'\n{len(statuses) - 25} additional Skills are not shown in this Discord selector.')
    lines.append('\nSelect a Skill to review capabilities and activation.')
    return '\n'.join(lines)[:1950]


def _skill_detail_text(status):
    source = 'Built-in GamerHQ Skill' if status.source_kind == 'built-in' else f'External package: {discord.utils.escape_markdown(status.source_distribution or "unknown")[:100]}'
    capabilities = ', '.join(f'`{value}`' for value in status.required_capabilities) or 'None'
    lines = [
        f'# 🧩 {discord.utils.escape_markdown(status.name)[:80]}',
        discord.utils.escape_markdown(status.description)[:500],
        '',
        f'**Version:** {status.version}',
        f'**Source:** {source}',
        f'**Status:** {_skill_status_label(status)}',
        f'**Runtime:** {"Running" if status.running else "Stopped"}',
        f'**Configuration:** {"Available" if status.management_available else "No configuration surface registered."}',
        f'**Required capabilities:** {capabilities}',
    ]
    if status.missing_capabilities:
        lines.append('**Unavailable capabilities:** ' + ', '.join(
            f'`{value}`' for value in status.missing_capabilities
        ))
    if status.health_detail:
        lines.append(f'**Health:** {discord.utils.escape_markdown(status.health_detail)[:300]}')
    return '\n'.join(lines)[:1950]


async def open_skills(interaction, guild, actor_id):
    runtime = getattr(interaction.client, 'skill_runtime', None)
    if runtime is None:
        return await interaction.response.edit_message(
            content='# 🧩 Skills\nSkill Runtime is unavailable in this process.',
            view=ManagementView(guild, actor_id),
        )
    statuses = await runtime.statuses(guild_id=guild.id)
    await interaction.response.edit_message(
        content=_skills_overview_text(statuses),
        view=SkillsView(guild, actor_id, statuses),
    )


class SkillPicker(discord.ui.Select):
    def __init__(self, statuses):
        super().__init__(
            placeholder='Choose a Skill',
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=status.name[:100],
                    value=status.skill_id,
                    description=(f'{_skill_status_label(status)} • v{status.version}')[:100],
                )
                for status in statuses[:25]
            ],
        )

    async def callback(self, interaction):
        runtime = getattr(interaction.client, 'skill_runtime', None)
        if runtime is None:
            return await interaction.response.edit_message(
                content='# 🧩 Skills\nSkill Runtime is unavailable in this process.',
                view=ManagementView(self.view.guild, self.view.admin_id),
            )
        status = await runtime.status(guild_id=self.view.guild.id, skill_id=self.values[0])
        await interaction.response.edit_message(
            content=_skill_detail_text(status),
            view=SkillDetailsView(self.view.guild, self.view.admin_id, status),
        )


class SkillsView(Menu):
    def __init__(self, guild, actor_id, statuses):
        super().__init__(guild, actor_id)
        self.statuses = tuple(statuses)
        if self.statuses:
            self.add_item(SkillPicker(self.statuses))
        self.action('Back to Management', self.back)

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


class SkillDetailsView(Menu):
    def __init__(self, guild, actor_id, status):
        super().__init__(guild, actor_id)
        self.skill_id = status.skill_id
        if not status.missing_capabilities and status.health not in ('UNAVAILABLE', 'ERROR'):
            self.action(
                'Review Disable' if status.enabled else 'Review Enable',
                self.review_toggle,
            )
        if (
            status.skill_id in {'recurring-posts', 'progression', 'awin-affiliate', 'translator'}
            and status.enabled
            and status.management_available
        ):
            self.action('Configure', self.configure)
        if self.skill_id == 'event-manager' and actor_id == guild.owner_id:
            self.action('Review Public Events', self.review_public_events)
        self.action('Back to Skills', self.back)

    async def review_public_events(self, interaction):
        from hosts.gamerhq.skill_resources import review_event_public_areas
        try:
            reviewed = review_event_public_areas(self.guild, interaction.user.id)
        except (ValueError, PermissionError) as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        if reviewed['allowed']:
            return await interaction.response.send_message('Public Event Manager areas are already authorized.', ephemeral=True)
        await interaction.response.edit_message(
            content=('# Allow public Event Manager areas?\n'
                     f'Category: <#{reviewed["categoryId"]}>\n'
                     'Only this server’s Event Manager may create public event areas. Private events remain private. '
                     'This does not create or publish an event. Nothing changes until you confirm.'),
            view=EventPublicPolicyConfirmView(self.guild, self.admin_id, reviewed),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def configure(self, interaction):
        if self.skill_id == 'progression':
            return await open_progression(interaction, self.guild, self.admin_id)
        if self.skill_id == 'awin-affiliate':
            from cogs.awin_management import open_awin
            return await open_awin(interaction, self.guild, self.admin_id)
        if self.skill_id == 'translator':
            from cogs.translator_management import open_translator
            return await open_translator(interaction, self.guild, self.admin_id)
        await open_recurring_posts(interaction, self.guild, self.admin_id)

    async def review_toggle(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message(
                'Only the server owner can enable or disable Skills. Admins can still review Skill status.',
                ephemeral=True,
            )
        runtime = getattr(interaction.client, 'skill_runtime', None)
        if runtime is None:
            return await interaction.response.send_message('Skill Runtime is unavailable.', ephemeral=True)
        status = await runtime.status(guild_id=self.guild.id, skill_id=self.skill_id)
        action = 'Disable' if status.enabled else 'Enable'
        effect = (
            'Future Skill execution will be blocked, while configuration and persisted scheduler jobs are retained.'
            if status.enabled else
            'Required host capabilities will be rechecked before the Skill starts for this server.'
        )
        await interaction.response.edit_message(
            content=(
                f'# {action} {discord.utils.escape_markdown(status.name)[:80]}?\n'
                f'{effect}\n\nNothing changes until you confirm.'
            ),
            view=SkillToggleConfirmView(self.guild, self.admin_id, status),
        )

    async def back(self, interaction):
        runtime = getattr(interaction.client, 'skill_runtime', None)
        statuses = await runtime.statuses(guild_id=self.guild.id) if runtime is not None else ()
        await interaction.response.edit_message(
            content=_skills_overview_text(statuses),
            view=SkillsView(self.guild, self.admin_id, statuses),
        )


class EventPublicPolicyConfirmView(Menu):
    def __init__(self, guild, actor_id, reviewed):
        super().__init__(guild, actor_id)
        self.reviewed = reviewed
        self.action('Confirm Public Events', self.confirm, style=discord.ButtonStyle.primary)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        from hosts.gamerhq.skill_resources import enable_event_public_areas
        from services.server_log_service import emit
        import uuid
        try:
            changed = enable_event_public_areas(self.guild, interaction.user.id, self.reviewed)
        except (ValueError, PermissionError) as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        if changed:
            await emit(self.guild, 'event-public-policy:' + uuid.uuid4().hex,
                       'Event Manager policy updated',
                       'The owner authorized public event areas in the verified Events category.')
        await self.show_details(interaction, '✅ Public event areas authorized. Open the existing event and review Save changes to synchronize it.')

    async def cancel(self, interaction):
        await interaction.response.defer(ephemeral=True)
        await self.show_details(interaction, 'No policy change.')

    async def show_details(self, interaction, notice):
        runtime = interaction.client.skill_runtime
        status = await runtime.status(guild_id=self.guild.id, skill_id='event-manager')
        await interaction.edit_original_response(content=notice + '\n\n' + _skill_detail_text(status),
            view=SkillDetailsView(self.guild, self.admin_id, status))


class SkillToggleConfirmView(Menu):
    def __init__(self, guild, actor_id, status):
        super().__init__(guild, actor_id)
        self.skill_id = status.skill_id
        self.expected_enabled = status.enabled
        self.action('Confirm Disable' if status.enabled else 'Confirm Enable', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message(
                'Only the server owner can enable or disable Skills.',
                ephemeral=True,
            )
        runtime = getattr(interaction.client, 'skill_runtime', None)
        if runtime is None:
            return await interaction.response.send_message('Skill Runtime is unavailable.', ephemeral=True)

        current = await runtime.status(guild_id=self.guild.id, skill_id=self.skill_id)
        if current.enabled != self.expected_enabled:
            return await interaction.response.edit_message(
                content='Skill state changed while this confirmation was open. Review the current state before trying again.',
                view=SkillDetailsView(self.guild, self.admin_id, current),
            )

        await interaction.response.defer(ephemeral=True)
        from services.discord_permissions import DiscordPermissionPreflightError
        try:
            if current.enabled:
                changed = await runtime.disable_skill(guild_id=self.guild.id, skill_id=self.skill_id)
                notice = '✅ Skill disabled.' if changed else 'ℹ️ Skill was already disabled.'
            else:
                changed = await runtime.enable_skill(guild_id=self.guild.id, skill_id=self.skill_id)
                notice = '✅ Skill enabled.' if changed else 'ℹ️ Skill was already enabled.'
        except DiscordPermissionPreflightError as error:
            notice = str(error)
        except (PermissionError, ValueError, KeyError):
            notice = '❌ This Skill cannot be activated with the current host capabilities.'
        except Exception:
            notice = '❌ Skill activation failed. Check the private server log.'

        status = await runtime.status(guild_id=self.guild.id, skill_id=self.skill_id)
        await interaction.edit_original_response(
            content=(notice + '\n\n' + _skill_detail_text(status))[:1950],
            view=SkillDetailsView(self.guild, self.admin_id, status),
        )

    async def cancel(self, interaction):
        runtime = getattr(interaction.client, 'skill_runtime', None)
        status = await runtime.status(guild_id=self.guild.id, skill_id=self.skill_id)
        await interaction.response.edit_message(
            content=_skill_detail_text(status),
            view=SkillDetailsView(self.guild, self.admin_id, status),
        )



async def _progression_call(interaction, guild, contract_id, payload):
    runtime = getattr(interaction.client, 'skill_runtime', None)
    if runtime is None:
        raise RuntimeError('Skill Runtime is unavailable.')
    return await runtime.call_management(
        guild_id=guild.id,
        skill_id='progression',
        contract_id=contract_id,
        payload=payload,
    )


def _max_level_text(config):
    curve = config.get('levelCurve') or {}
    return 'No limit' if curve.get('unlimited') is True else str(curve.get('maxLevel', 100))


def _progression_overview(config):
    enabled_sources = [
        key for key, value in (config.get('xpSources') or {}).items()
        if value.get('enabled')
    ]
    announcements = config.get('announcements') or {}
    return (
        '# 🏆 Progression & Achievements\n'
        'Configure XP, levels, achievements, rewards and announcements.\n\n'
        f'**XP sources enabled:** {len(enabled_sources)}\n'
        f'**Max level:** {_max_level_text(config)}\n'
        f'**Achievements:** {len(config.get("achievements") or [])}\n'
        f'**Rewards:** {len(config.get("rewards") or [])}\n'
        f'**Announcements:** {"Enabled" if announcements.get("enabled") else "Disabled"}\n\n'
        'Discord and the future web dashboard use this same versioned configuration.'
    )[:1950]


async def open_progression(interaction, guild, actor_id):
    try:
        response = await _progression_call(interaction, guild, _PROGRESSION_GET_CONFIG_API, {})
        config = dict(response['config'])
    except Exception:
        return await interaction.response.edit_message(
            content='# 🏆 Progression & Achievements\nConfiguration is currently unavailable.',
            view=ManagementView(guild, actor_id),
        )
    await interaction.response.edit_message(
        content=_progression_overview(config),
        view=ProgressionView(guild, actor_id, config),
    )


class ProgressionView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        self.action('XP Sources', self.xp_sources)
        self.action('Level Curve', self.level_curve)
        self.action('Achievements', self.achievements)
        self.action('Rewards', self.rewards)
        self.action('Announcements', self.announcements)
        from services import progression_legends
        leaderboards = progression_legends.is_open(guild.id)
        if 'leaderboard' in config and leaderboards:
            self.action('Leaderboard', self.leaderboard)
        self.action('Leaderboards: ' + ('On' if leaderboards else 'Frozen'), self.freeze)
        self.action('Public Board', self.public_board)
        self.action('Say Thanks', self.say_thanks)
        self.action('Back to Skill', self.back)

    async def freeze(self, interaction):
        from cogs.progression_leaderboards import open_freeze
        await open_freeze(interaction, self.guild, self.admin_id, self.config)

    async def public_board(self, interaction):
        from cogs.progression_board import open_board
        await open_board(interaction, self.guild, self.admin_id, self.config)

    async def say_thanks(self, interaction):
        from cogs.progression_appreciation import open_admin
        await open_admin(interaction, self.guild, self.admin_id, self.config)

    async def xp_sources(self, interaction):
        await interaction.response.edit_message(
            content=_progression_sources_text(self.config),
            view=ProgressionSourcesView(self.guild, self.admin_id, self.config),
        )

    async def level_curve(self, interaction):
        await interaction.response.send_modal(
            ProgressionLevelCurveModal(self.guild, self.admin_id, self.config)
        )

    async def achievements(self, interaction):
        from cogs.progression_admin import open_rules, supports_review
        if supports_review(interaction.client):
            return await open_rules(interaction, self.guild, self.admin_id, self.config, 'achievements')
        lines = ['# 🏅 Achievements', 'Configured achievements:']
        for item in self.config.get('achievements', ())[:20]:
            lines.append(
                f"• {item.get('emoji','')} **{discord.utils.escape_markdown(str(item.get('name','')))[:70]}** "
                f"— {int(item.get('xp', 0))} XP — {'Enabled' if item.get('enabled') else 'Disabled'}"
            )
        lines.append('\nEditing individual achievements is the next UI slice; definitions are already web-ready configuration.')
        await interaction.response.edit_message(
            content='\n'.join(lines)[:1950],
            view=ProgressionBackView(self.guild, self.admin_id, self.config),
        )

    async def rewards(self, interaction):
        from cogs.progression_admin import open_rules, supports_review
        if supports_review(interaction.client):
            return await open_rules(interaction, self.guild, self.admin_id, self.config, 'rewards')
        lines = ['# 🎁 Rewards']
        rewards = self.config.get('rewards', ())
        if not rewards:
            lines.append('No rewards configured yet.')
        else:
            for item in rewards[:20]:
                trigger = item.get('trigger') or {}
                lines.append(
                    f"• **{discord.utils.escape_markdown(str(item.get('name','')))[:70]}** "
                    f"— {trigger.get('type','unknown')} — {len(item.get('grants') or [])} grant(s)"
                )
        lines.append('\nReward creation/editing will use the same config contract and Review → Confirm flow.')
        await interaction.response.edit_message(
            content='\n'.join(lines)[:1950],
            view=ProgressionBackView(self.guild, self.admin_id, self.config),
        )

    async def leaderboard(self, interaction):
        from cogs.progression_admin import review
        draft = deepcopy(self.config)
        draft['leaderboard']['enabled'] = not draft['leaderboard']['enabled']
        await review(interaction, self.guild, self.admin_id, self.config, draft, 'Leaderboard visibility')

    async def announcements(self, interaction):
        await interaction.response.edit_message(
            content=_progression_announcements_text(self.config),
            view=ProgressionAnnouncementsView(self.guild, self.admin_id, self.config),
        )

    async def back(self, interaction):
        runtime = interaction.client.skill_runtime
        status = await runtime.status(guild_id=self.guild.id, skill_id='progression')
        await interaction.response.edit_message(
            content=_skill_detail_text(status),
            view=SkillDetailsView(self.guild, self.admin_id, status),
        )


class ProgressionBackView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        self.action('Back', self.back)

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config),
        )


def _used_sources(config):
    """``communityEvent`` stays stored but pays nothing: every event uses lfgParticipation."""
    return {key: value for key, value in (config.get('xpSources') or {}).items() if key != 'communityEvent'}


def _progression_sources_text(config):
    from services.progression_board import limit_text
    labels = {
        'voice': '🎙️ Voice',
        'chat': '💬 Chat',
        'lfgParticipation': '🤝 Event Participation',
        'eventHost': '🎤 Event Host',
        'tournamentParticipation': '🏆 Tournament Participation',
        'tournamentWin': '🥇 Tournament Win',
    }
    lines = ['# ⚡ XP Sources', 'Choose a source to edit or enable/disable it.', '']
    for key, source in _used_sources(config).items():
        state = '🟢' if source.get('enabled') else '⚪'
        detail = f"{int(source.get('xp', 0))} XP"
        if key == 'voice':
            detail += f" / {int(source.get('windowMinutes', 10))} min · {limit_text(source)}"
        elif key == 'chat':
            detail += f" / {int(source.get('cooldownMinutes', 5))} min · {limit_text(source)}"
        elif 'dailyCap' in source:
            detail += f" · {limit_text(source)}"
        lines.append(f"{state} **{labels.get(key, key)}** — {detail}")
    return '\n'.join(lines)[:1950]


class ProgressionSourceSelect(discord.ui.Select):
    def __init__(self, config):
        options = []
        for key, value in _used_sources(config).items():
            options.append(discord.SelectOption(
                label=key[:100],
                value=key,
                description=(('Enabled' if value.get('enabled') else 'Disabled') + f" · {value.get('xp',0)} XP")[:100],
            ))
        super().__init__(placeholder='Choose XP source', options=options[:25])

    async def callback(self, interaction):
        key = self.values[0]
        await interaction.response.edit_message(
            content=_progression_source_detail(self.view.config, key),
            view=ProgressionSourceDetailView(self.view.guild, self.view.admin_id, self.view.config, key),
        )


def _progression_source_detail(config, key):
    source = dict((config.get('xpSources') or {}).get(key) or {})
    lines = [
        f'# ⚡ {discord.utils.escape_markdown(key)}',
        f'**Status:** {"Enabled" if source.get("enabled") else "Disabled"}',
        f'**XP:** {source.get("xp", 0)}',
    ]
    for field, label in (('windowMinutes','Window'),('cooldownMinutes','Cooldown')):
        if field in source:
            lines.append(f'**{label}:** {source[field]} minutes')
    if 'dailyCap' in source:
        from services.progression_board import limit_text
        lines.append(f'**Daily limit:** {limit_text(source)}')
    lines.append('\nChanges use the same revision-safe config that a future web dashboard will edit.')
    return '\n'.join(lines)[:1950]


class ProgressionSourcesView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        if self.config.get('xpSources'):
            self.add_item(ProgressionSourceSelect(self.config))
        self.action('Back', self.back, row=2)

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config),
        )


class ProgressionSourceDetailView(Menu):
    def __init__(self, guild, actor_id, config, key):
        super().__init__(guild, actor_id)
        self.config, self.key = dict(config), key
        source = (self.config.get('xpSources') or {}).get(key) or {}
        self.action('Disable' if source.get('enabled') else 'Enable', self.toggle)
        self.action('Edit Values', self.edit)
        if key == 'voice' and 'excludeDeafened' in source:
            self.action('Toggle Deafened Policy', self.deafened)
        self.action('Back', self.back)

    async def deafened(self, interaction):
        from cogs.progression_admin import review
        draft = deepcopy(self.config)
        source = draft['xpSources'][self.key]
        source['excludeDeafened'] = not source['excludeDeafened']
        await review(interaction, self.guild, self.admin_id, self.config, draft, 'Voice eligibility')

    async def toggle(self, interaction):
        draft = dict(self.config)
        draft['xpSources'] = {k: dict(v) for k, v in self.config['xpSources'].items()}
        draft['xpSources'][self.key]['enabled'] = not draft['xpSources'][self.key].get('enabled', True)
        from cogs.progression_admin import review
        await review(interaction, self.guild, self.admin_id, self.config, draft, f'Update XP source: {self.key}')

    async def edit(self, interaction):
        await interaction.response.send_modal(
            ProgressionSourceModal(self.guild, self.admin_id, self.config, self.key)
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_progression_sources_text(self.config),
            view=ProgressionSourcesView(self.guild, self.admin_id, self.config),
        )


class ProgressionSourceModal(discord.ui.Modal):
    def __init__(self, guild, actor_id, config, key):
        super().__init__(title='Edit XP Source')
        self.guild, self.actor_id, self.config, self.key = guild, actor_id, dict(config), key
        source = dict(self.config['xpSources'][key])
        self.xp = discord.ui.TextInput(label='XP per activity unit', default=str(source.get('xp', 1)), max_length=8)
        self.add_item(self.xp)
        if key == 'voice':
            self.timing = discord.ui.TextInput(label='Minutes per XP window', default=str(source.get('windowMinutes', 10)), max_length=5)
            self.cap = self._limit_input(source)
            self.add_item(self.timing); self.add_item(self.cap)
        elif key == 'chat':
            self.timing = discord.ui.TextInput(label='Cooldown minutes', default=str(source.get('cooldownMinutes', 5)), max_length=5)
            self.cap = self._limit_input(source)
            self.add_item(self.timing); self.add_item(self.cap)
        elif 'dailyCap' in source:
            self.cap = self._limit_input(source)
            self.add_item(self.cap)

    @staticmethod
    def _limit_input(source):
        from services.progression_board import daily_limit
        return discord.ui.TextInput(label='Daily XP limit (empty = no limit)', required=False, max_length=7,
                                    default=str(daily_limit(source) or ''))

    def _limit(self):
        from services.progression_board import NO_DAILY_LIMIT
        text = str(self.cap).strip()
        return int(text) if text else NO_DAILY_LIMIT

    async def on_submit(self, interaction):
        if interaction.user.id != self.actor_id or not await check_admin(interaction, self.guild):
            return
        try:
            xp = int(str(self.xp))
            if xp <= 0:
                raise ValueError
            draft = dict(self.config)
            draft['xpSources'] = {k: dict(v) for k, v in self.config['xpSources'].items()}
            draft['xpSources'][self.key]['xp'] = xp
            if hasattr(self, 'timing'):
                timing = int(str(self.timing)); cap = self._limit()
                if timing <= 0 or cap <= 0:
                    raise ValueError
                field = 'windowMinutes' if self.key == 'voice' else 'cooldownMinutes'
                draft['xpSources'][self.key][field] = timing
                draft['xpSources'][self.key]['dailyCap'] = cap
            elif hasattr(self, 'cap'):
                cap = self._limit()
                if cap <= 0:
                    raise ValueError
                draft['xpSources'][self.key]['dailyCap'] = cap
        except ValueError:
            return await interaction.response.send_message('Use positive whole numbers.', ephemeral=True)
        from cogs.progression_admin import review
        await review(interaction, self.guild, self.actor_id, self.config, draft, f'Update XP source: {self.key}')


class ProgressionLevelCurveModal(discord.ui.Modal, title='Edit Level Curve'):
    def __init__(self, guild, actor_id, config):
        super().__init__()
        self.guild, self.actor_id, self.config = guild, actor_id, dict(config)
        curve = config.get('levelCurve') or {}
        self.base = discord.ui.TextInput(label='Base XP', default=str(curve.get('base',100)), max_length=8)
        self.linear = discord.ui.TextInput(label='Linear increase', default=str(curve.get('linear',20)), max_length=8)
        self.quadratic = discord.ui.TextInput(label='Quadratic increase', default=str(curve.get('quadratic',2)), max_length=8)
        self.max_level = discord.ui.TextInput(label='Maximum level (empty = no limit)', required=False, max_length=4,
            default='' if curve.get('unlimited') is True else str(curve.get('maxLevel',100)))
        for item in (self.base,self.linear,self.quadratic,self.max_level): self.add_item(item)

    async def on_submit(self, interaction):
        if interaction.user.id != self.actor_id or not await check_admin(interaction, self.guild):
            return
        try:
            values = [int(str(x)) for x in (self.base,self.linear,self.quadratic)]
            cap = str(self.max_level).strip()
            max_level = int(cap) if cap else None
            if values[0] <= 0 or min(values[1:]) < 0 or (max_level is not None and max_level <= 0):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message('Use valid whole numbers.', ephemeral=True)
        draft = dict(self.config)
        # The stored maximum stays next to "no limit", so an older Skill can still read it.
        stored = (self.config.get('levelCurve') or {}).get('maxLevel', 100)
        draft['levelCurve'] = {
            'base': values[0], 'linear': values[1], 'quadratic': values[2],
            'maxLevel': stored if max_level is None else max_level, 'unlimited': max_level is None,
        }
        from cogs.progression_admin import review
        await review(interaction, self.guild, self.actor_id, self.config, draft, 'Update Level Curve')


def _progression_announcements_text(config):
    value = config.get('announcements') or {}
    channel = f"<#{value['channelId']}>" if value.get('channelId') else 'Not selected'
    return (
        '# 📣 Progression Announcements\n'
        f'**Status:** {"Enabled" if value.get("enabled") else "Disabled"}\n'
        f'**Channel:** {channel}\n'
        f'**Level ups:** {"On" if value.get("levelUp") else "Off"}\n'
        f'**Achievements:** {"On" if value.get("achievement") else "Off"}\n'
        f'**Rewards:** {"On" if value.get("reward") else "Off"}\n\n'
        f'**Template:**\n{discord.utils.escape_markdown(str(value.get("template","")))[:900]}'
    )[:1950]


class ProgressionAnnouncementChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(
            placeholder='Choose announcement channel',
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1, max_values=1,
        )

    async def callback(self, interaction):
        draft = dict(self.view.config)
        draft['announcements'] = dict(self.view.config.get('announcements') or {})
        draft['announcements']['channelId'] = int(self.values[0].id)
        from cogs.progression_admin import review
        await review(interaction, self.view.guild, self.view.admin_id, self.view.config, draft, 'Change Announcement Channel')


class ProgressionAnnouncementsView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        self.add_item(ProgressionAnnouncementChannelSelect())
        value = self.config.get('announcements') or {}
        self.action('Disable' if value.get('enabled') else 'Enable', self.toggle_enabled, row=2)
        self.action('Edit Template / Triggers', self.edit, row=2)
        self.action('Back', self.back, row=2)

    async def toggle_enabled(self, interaction):
        draft = dict(self.config)
        draft['announcements'] = dict(self.config.get('announcements') or {})
        draft['announcements']['enabled'] = not draft['announcements'].get('enabled', False)
        from cogs.progression_admin import review
        await review(interaction, self.guild, self.admin_id, self.config, draft, 'Toggle Announcements')

    async def edit(self, interaction):
        await interaction.response.send_modal(
            ProgressionAnnouncementsModal(self.guild, self.admin_id, self.config)
        )

    async def back(self, interaction):
        await interaction.response.edit_message(
            content=_progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config),
        )


class ProgressionAnnouncementsModal(discord.ui.Modal, title='Edit Announcements'):
    def __init__(self, guild, actor_id, config):
        super().__init__()
        self.guild, self.actor_id, self.config = guild, actor_id, dict(config)
        value = config.get('announcements') or {}
        self.triggers = discord.ui.TextInput(
            label='Triggers (level,achievement,reward)',
            default=','.join(key for key, field in (
                ('level','levelUp'),('achievement','achievement'),('reward','reward')
            ) if value.get(field)),
            max_length=50,
        )
        self.template = discord.ui.TextInput(
            label='Message template',
            default=str(value.get('template','')),
            max_length=1800,
            style=discord.TextStyle.paragraph,
        )
        self.add_item(self.triggers); self.add_item(self.template)

    async def on_submit(self, interaction):
        if interaction.user.id != self.actor_id or not await check_admin(interaction, self.guild):
            return
        selected = {x.strip().lower() for x in str(self.triggers).split(',') if x.strip()}
        if not selected <= {'level','achievement','reward'}:
            return await interaction.response.send_message('Use only: level, achievement, reward.', ephemeral=True)
        draft = dict(self.config)
        draft['announcements'] = dict(self.config.get('announcements') or {})
        draft['announcements'].update({
            'levelUp': 'level' in selected,
            'achievement': 'achievement' in selected,
            'reward': 'reward' in selected,
            'template': str(self.template),
        })
        from cogs.progression_admin import review
        await review(interaction, self.guild, self.actor_id, self.config, draft, 'Update Announcement Rules')


def _progression_config_review_text(before, after, title):
    return (
        f'# Review {title}\n'
        f'Current revision: **{before.get("revision", 1)}**\n\n'
        'The complete Progression configuration will be validated by the Skill. '
        'Nothing changes until you confirm.'
    )[:1950]


class ProgressionConfigConfirmView(Menu):
    def __init__(self, guild, actor_id, before, draft):
        super().__init__(guild, actor_id)
        self.before, self.draft = deepcopy(before), deepcopy(draft)
        self.used = False
        self.action('Confirm Save', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        from cogs.progression_admin import supports_review, validate_changed_reward_roles, VALIDATE
        if not await self.interaction_check(interaction):
            return
        if self.used:
            return await interaction.response.send_message('This review was already used.', ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            validate_changed_reward_roles(self.guild, self.before, self.draft)
            if supports_review(interaction.client):
                await _progression_call(interaction, self.guild, VALIDATE,
                    {'config': self.draft, 'expectedRevision': int(self.before['revision'])})
            response = await _progression_call(
                interaction,
                self.guild,
                _PROGRESSION_UPDATE_CONFIG_API,
                {
                    'config': self.draft,
                    'expectedRevision': int(self.before.get('revision', 1)),
                },
            )
            config = dict(response['config'])
            notice = '✅ Progression configuration saved.'
        except Exception:
            response = await _progression_call(
                interaction, self.guild, _PROGRESSION_GET_CONFIG_API, {}
            )
            config = dict(response['config'])
            notice = '❌ Configuration changed or could not be saved. Review the current settings again.'
        await interaction.edit_original_response(
            content=(notice + '\n\n' + _progression_overview(config))[:1950],
            view=ProgressionView(self.guild, self.admin_id, config),
        )

    async def cancel(self, interaction):
        await interaction.response.edit_message(
            content=_progression_overview(self.before),
            view=ProgressionView(self.guild, self.admin_id, self.before),
        )


async def _recurring_call(interaction, guild, contract_id, payload):
    runtime = getattr(interaction.client, 'skill_runtime', None)
    if runtime is None:
        raise RuntimeError('Skill Runtime is unavailable.')
    return await runtime.call_management(
        guild_id=guild.id,
        skill_id='recurring-posts',
        contract_id=contract_id,
        payload=payload,
        actor_id=interaction.user.id,
    )


def _recurring_post(value):
    if not isinstance(value, dict):
        try:
            value = dict(value)
        except Exception as exc:
            raise ValueError('Invalid Recurring Posts management response.') from exc
    try:
        schedule = dict(value['schedule'])
        return SimpleNamespace(
            id=str(value['id']),
            name=str(value['name']),
            channel_id=int(value['channelId']),
            content=str(value['content']),
            schedule=schedule,
            active=bool(value['active']),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('Invalid Recurring Posts management response.') from exc


def _recurring_schedule_label(value):
    schedule = schedule_from_dict(value)
    if isinstance(schedule, IntervalSchedule):
        minutes = schedule.seconds // 60
        if minutes % 60 == 0:
            hours = minutes // 60
            return f"Every {hours} hour{'s' if hours != 1 else ''}"
        return f"Every {minutes} minutes"
    if isinstance(schedule, DailySchedule):
        return f"Daily at {schedule.hour:02d}:{schedule.minute:02d} · {schedule.timezone}"
    if isinstance(schedule, WeeklySchedule):
        days = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
        return (
            f"{days[schedule.weekday]} at {schedule.hour:02d}:{schedule.minute:02d} "
            f"· {schedule.timezone}"
        )
    raise ValueError('Unsupported Recurring Posts schedule.')


def _recurring_overview(posts):
    lines = [
        '# 🔁 Recurring Posts',
        'Create automatic server posts using the shared Skill Scheduler.',
        'Minimum interval: **15 minutes**. Daily and weekly schedules use an explicit timezone.',
        '',
    ]
    if not posts:
        lines.append('No recurring posts configured yet.')
    else:
        for post in posts[:20]:
            state = '🟢 Active' if post.active else '⏸️ Paused'
            lines.append(
                f'• **{discord.utils.escape_markdown(post.name)[:70]}** — {state}\n'
                f'  <#{post.channel_id}> · {_recurring_schedule_label(post.schedule)}'
            )
    return '\n'.join(lines)[:1950]


async def open_recurring_posts(interaction, guild, actor_id):
    try:
        response = await _recurring_call(interaction, guild, _RECURRING_LIST_API, {})
        posts = tuple(_recurring_post(value) for value in response.get('posts', ()))
    except Exception:
        return await interaction.response.edit_message(
            content='# 🔁 Recurring Posts\nConfiguration is currently unavailable.',
            view=ManagementView(guild, actor_id),
        )
    await interaction.response.edit_message(
        content=_recurring_overview(posts),
        view=RecurringPostsView(guild, actor_id, posts),
    )


class RecurringPostPicker(discord.ui.Select):
    def __init__(self, posts):
        super().__init__(
            placeholder='Choose a recurring post',
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=post.name[:100],
                    value=post.id,
                    description=(('Active' if post.active else 'Paused') + ' · ' + _recurring_schedule_label(post.schedule))[:100],
                )
                for post in posts[:20]
            ],
        )

    async def callback(self, interaction):
        response = await _recurring_call(
            interaction,
            self.view.guild,
            _RECURRING_GET_API,
            {'postId': self.values[0]},
        )
        post = _recurring_post(response['post'])
        await interaction.response.edit_message(
            content=_recurring_post_detail(post),
            view=RecurringPostDetailView(self.view.guild, self.view.admin_id, post),
        )


class RecurringPostsView(Menu):
    def __init__(self, guild, actor_id, posts):
        super().__init__(guild, actor_id)
        self.posts = tuple(posts)
        if self.posts:
            self.add_item(RecurringPostPicker(self.posts))
        self.action('Add Post', self.add, row=2)
        self.action('Back to Skill', self.back, row=2)

    async def add(self, interaction):
        await open_message_channel_picker(interaction, self.guild, self.admin_id)

    async def back(self, interaction):
        runtime = interaction.client.skill_runtime
        status = await runtime.status(guild_id=self.guild.id, skill_id='recurring-posts')
        await interaction.response.edit_message(
            content=_skill_detail_text(status),
            view=SkillDetailsView(self.guild, self.admin_id, status),
        )


async def _message_channel_choices(interaction, guild, actor_id):
    if interaction.guild_id != guild.id or interaction.user.id != actor_id:
        raise PermissionError('This management session is not available.')
    return await interaction.client.skill_runtime.list_message_channels(
        guild_id=guild.id, skill_id='recurring-posts', actor_id=actor_id,
    )


async def open_message_channel_picker(interaction, guild, actor_id, *, post=None, query='', page=0):
    await interaction.response.defer()
    try:
        choices = await _message_channel_choices(interaction, guild, actor_id)
    except Exception:
        return await interaction.edit_original_response(
            content='Channel access could not be verified. Reopen Skill Management and check bot permissions.',
            view=None,
        )
    view = (RecurringPostChannelView(guild, actor_id, choices, query=query, page=page)
            if post is None else RecurringPostEditChannelView(guild, actor_id, post, choices, query=query, page=page))
    await interaction.edit_original_response(content=view.text(), view=view)


class MessageChannelSearch(discord.ui.Modal):
    def __init__(self, picker):
        super().__init__(title='Search destination channels')
        self.picker = picker
        self.query = discord.ui.TextInput(label='Channel or category name', required=False, max_length=100,
                                          default=picker.query)
        self.add_item(self.query)

    async def on_submit(self, interaction):
        if interaction.user.id != self.picker.admin_id or not await check_admin(interaction, self.picker.guild):
            if not interaction.response.is_done():
                await interaction.response.send_message('This management session is not available.', ephemeral=True)
            return
        await open_message_channel_picker(interaction, self.picker.guild, self.picker.admin_id,
                                          post=self.picker.post, query=str(self.query.value).strip())


class MessageChannelPicker(Menu):
    """Paginated Host options, refreshed on navigation and selection."""
    def __init__(self, guild, actor_id, choices, *, post=None, query='', page=0):
        super().__init__(guild, actor_id)
        self.post, self.query = post, query
        self.matches = tuple(choice for choice in choices if query.casefold() in
                             (choice.category + ' ' + choice.name).casefold())
        self.pages = max(1, (len(self.matches) + 24) // 25)
        self.page = min(max(0, page), self.pages - 1)
        options = [discord.SelectOption(
            label=choice.name[:100], value=str(choice.id),
            description=(('Private · ' if choice.private else 'Public · ') + (choice.category or 'No category'))[:100],
        ) for choice in self.matches[self.page * 25:(self.page + 1) * 25]]
        if options:
            self.add_item(RecurringChannelSelect(options) if post is None else RecurringPostEditChannelSelect(post, options))
        if self.page:
            self.action('Previous', self.previous, row=1)
        if self.page + 1 < self.pages:
            self.action('Next', self.next, row=1)
        self.action('Search', self.search, row=1)
        self.action('Refresh', self.refresh, row=1)
        self.action('Cancel', self.cancel, row=2)

    def text(self):
        heading = 'New Recurring Post' if self.post is None else 'Change Destination Channel'
        detail = ('Choose a public or private channel. Only channels with effective bot View Channel and Send Messages are listed.'
                  if self.matches else 'No eligible channels found. Check View Channel and Send Messages or change the search.')
        return f'# 🔁 {heading}\n{detail}\nPage {self.page + 1}/{self.pages}.'

    async def previous(self, interaction):
        await open_message_channel_picker(interaction, self.guild, self.admin_id, post=self.post,
                                          query=self.query, page=self.page - 1)

    async def next(self, interaction):
        await open_message_channel_picker(interaction, self.guild, self.admin_id, post=self.post,
                                          query=self.query, page=self.page + 1)

    async def refresh(self, interaction):
        await open_message_channel_picker(interaction, self.guild, self.admin_id, post=self.post, query=self.query, page=self.page)

    async def search(self, interaction):
        await interaction.response.send_modal(MessageChannelSearch(self))

    async def cancel(self, interaction):
        if self.post is not None:
            return await interaction.response.edit_message(content=_recurring_post_detail(self.post),
                view=RecurringPostDetailView(self.guild, self.admin_id, self.post))
        await open_recurring_posts(interaction, self.guild, self.admin_id)


class RecurringChannelSelect(discord.ui.Select):
    def __init__(self, options):
        super().__init__(placeholder='Choose destination channel', options=options, min_values=1, max_values=1)

    async def callback(self, interaction):
        channel_id = int(self.values[0])
        await interaction.response.defer()
        try:
            choices = await _message_channel_choices(interaction, self.view.guild, self.view.admin_id)
            if not any(choice.id == channel_id for choice in choices):
                raise PermissionError('Destination is no longer available.')
        except Exception:
            return await interaction.edit_original_response(
                content='That channel is no longer available. Reopen Skill Management and check bot permissions.', view=None)
        await interaction.edit_original_response(
            content='# 🔁 New Recurring Post\nChoose a schedule type.',
            view=RecurringPostScheduleView(self.view.guild, self.view.admin_id, channel_id),
        )


class RecurringPostChannelView(MessageChannelPicker):
    pass


class RecurringPostScheduleView(Menu):
    def __init__(self, guild, actor_id, channel_id, post=None):
        super().__init__(guild, actor_id)
        self.channel_id = channel_id
        self.post = post
        self.action('Interval', self.interval)
        self.action('Daily', self.daily)
        self.action('Weekly', self.weekly)
        self.action('Cancel', self.cancel)

    async def interval(self, interaction):
        await interaction.response.send_modal(
            RecurringPostModal(self.guild, self.admin_id, self.channel_id, 'interval', post=self.post)
        )

    async def daily(self, interaction):
        await interaction.response.send_modal(
            RecurringPostModal(self.guild, self.admin_id, self.channel_id, 'daily', post=self.post)
        )

    async def weekly(self, interaction):
        await interaction.response.send_modal(
            RecurringPostModal(self.guild, self.admin_id, self.channel_id, 'weekly', post=self.post)
        )

    async def cancel(self, interaction):
        if self.post is not None:
            return await interaction.response.edit_message(
                content=_recurring_post_detail(self.post),
                view=RecurringPostDetailView(self.guild, self.admin_id, self.post),
            )
        await open_recurring_posts(interaction, self.guild, self.admin_id)


class RecurringPostModal(discord.ui.Modal):
    def __init__(self, guild, actor_id, channel_id, kind, *, post=None):
        editing = post is not None
        super().__init__(
            title=(
                {'interval': 'Edit Interval Post', 'daily': 'Edit Daily Post', 'weekly': 'Edit Weekly Post'}[kind]
                if editing else
                {'interval': 'Interval Post', 'daily': 'Daily Post', 'weekly': 'Weekly Post'}[kind]
            )
        )
        self.guild, self.actor_id, self.channel_id, self.kind = guild, actor_id, channel_id, kind
        self.post = post
        self.name = discord.ui.TextInput(
            label='Name',
            max_length=80,
            placeholder='Rules reminder',
            default=post.name if editing else None,
        )
        self.content = discord.ui.TextInput(
            label='Message',
            style=discord.TextStyle.paragraph,
            max_length=2000,
            placeholder='Message to post automatically',
            default=post.content if editing else None,
        )
        self.add_item(self.name)
        self.add_item(self.content)

        existing = post.schedule if editing else {}
        if kind == 'interval':
            default_minutes = (
                str(int(existing.get('seconds', 180 * 60)) // 60)
                if existing.get('type') == 'interval'
                else '180'
            )
            self.schedule = discord.ui.TextInput(
                label='Every N minutes (min. 15)',
                placeholder='180',
                default=default_minutes,
                max_length=6,
            )
            self.add_item(self.schedule)
        elif kind == 'daily':
            default_time = (
                f"{int(existing['hour']):02d}:{int(existing['minute']):02d}"
                if existing.get('type') == 'daily'
                else '09:00'
            )
            self.schedule = discord.ui.TextInput(
                label='Time (HH:MM)',
                placeholder='09:00',
                default=default_time,
                max_length=5,
            )
            self.timezone = discord.ui.TextInput(
                label='IANA timezone',
                placeholder='Europe/Berlin',
                default=str(existing.get('timezone', 'Europe/Berlin')),
                max_length=64,
            )
            self.add_item(self.schedule)
            self.add_item(self.timezone)
        else:
            days = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
            default_weekday = (
                days[int(existing['weekday'])]
                if existing.get('type') == 'weekly'
                else 'Monday'
            )
            default_time = (
                f"{int(existing['hour']):02d}:{int(existing['minute']):02d}"
                if existing.get('type') == 'weekly'
                else '09:00'
            )
            self.weekday = discord.ui.TextInput(
                label='Weekday',
                placeholder='Monday',
                default=default_weekday,
                max_length=9,
            )
            self.schedule = discord.ui.TextInput(
                label='Time (HH:MM)',
                placeholder='09:00',
                default=default_time,
                max_length=5,
            )
            self.timezone = discord.ui.TextInput(
                label='IANA timezone',
                placeholder='Europe/Berlin',
                default=str(existing.get('timezone', 'Europe/Berlin')),
                max_length=64,
            )
            self.add_item(self.weekday)
            self.add_item(self.schedule)
            self.add_item(self.timezone)

    def _schedule_value(self):
        if self.kind == 'interval':
            minutes = int(str(self.schedule.value).strip())
            return {'type': 'interval', 'seconds': minutes * 60}
        hour, minute = [int(value) for value in str(self.schedule.value).strip().split(':', 1)]
        timezone = str(self.timezone.value).strip()
        if self.kind == 'daily':
            return {'type': 'daily', 'hour': hour, 'minute': minute, 'timezone': timezone}
        days = {
            'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
            'friday': 4, 'saturday': 5, 'sunday': 6,
        }
        weekday = days[str(self.weekday.value).strip().lower()]
        return {
            'type': 'weekly',
            'weekday': weekday,
            'hour': hour,
            'minute': minute,
            'timezone': timezone,
        }

    async def on_submit(self, interaction):
        if interaction.user.id != self.actor_id:
            return await interaction.response.send_message('This management session belongs to another administrator.', ephemeral=True)
        if not await check_admin(interaction, self.guild):
            return
        try:
            payload = {
                'name': str(self.name.value),
                'channelId': self.channel_id,
                'content': str(self.content.value),
                'schedule': self._schedule_value(),
            }
            if self.post is not None:
                payload['postId'] = self.post.id
                payload['active'] = self.post.active
            await interaction.response.defer()
            response = await _recurring_call(
                interaction,
                self.guild,
                _RECURRING_VALIDATE_API,
                payload,
            )
            preview = response['preview']
        except (ValueError, KeyError):
            reply = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            return await reply(
                'That schedule is invalid. Use at least 15 minutes, a valid HH:MM time, and an IANA timezone such as Europe/Berlin.',
                ephemeral=True,
            )
        except Exception:
            reply = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            return await reply('Recurring Post could not be validated. Check View Channel and Send Messages and retry.', ephemeral=True)

        await interaction.edit_original_response(
            content=_recurring_review_text(preview, editing=self.post is not None),
            view=RecurringPostSaveConfirmView(
                self.guild,
                self.actor_id,
                payload,
                editing=self.post is not None,
            ),
        )


def _recurring_review_text(preview, *, editing):
    status = '🟢 Active' if bool(preview.get('active', True)) else '⏸️ Paused'
    content = discord.utils.escape_markdown(str(preview.get('content', '')))
    if len(content) > 600:
        content = content[:597] + '...'
    title = 'Review Recurring Post Changes' if editing else 'Review New Recurring Post'
    return (
        f'# 🔁 {title}\n'
        f'**Name:** {discord.utils.escape_markdown(str(preview.get("name", "")))[:80]}\n'
        f'**Status:** {status}\n'
        f'**Channel:** <#{int(preview["channelId"])}>\n'
        f'**Schedule:** {preview.get("scheduleSummary", "Unknown schedule")}\n\n'
        f'**Message**\n{content}\n\n'
        'Nothing changes until you confirm.'
    )[:1950]


class RecurringPostSaveConfirmView(Menu):
    def __init__(self, guild, actor_id, payload, *, editing):
        super().__init__(guild, actor_id)
        self.payload = dict(payload)
        self.editing = editing
        self.action('Confirm Changes' if editing else 'Create Post', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        await interaction.response.defer()
        contract = _RECURRING_UPDATE_API if self.editing else _RECURRING_CREATE_API
        try:
            await _recurring_call(interaction, self.guild, contract, self.payload)
            response = await _recurring_call(interaction, self.guild, _RECURRING_LIST_API, {})
            posts = tuple(_recurring_post(value) for value in response.get('posts', ()))
        except Exception:
            return await interaction.followup.send(
                'Recurring Post could not be saved. Check View Channel and Send Messages and reopen the review.',
                ephemeral=True,
            )
        await interaction.edit_original_response(
            content=(
                ('✅ Recurring Post updated.\n\n' if self.editing else '✅ Recurring Post created.\n\n')
                + _recurring_overview(posts)
            ),
            view=RecurringPostsView(self.guild, self.admin_id, posts),
        )

    async def cancel(self, interaction):
        post_id = str(self.payload.get('postId', '')).strip()
        if post_id:
            response = await _recurring_call(
                interaction,
                self.guild,
                _RECURRING_GET_API,
                {'postId': post_id},
            )
            post = _recurring_post(response['post'])
            return await interaction.response.edit_message(
                content=_recurring_post_detail(post),
                view=RecurringPostDetailView(self.guild, self.admin_id, post),
            )
        await open_recurring_posts(interaction, self.guild, self.admin_id)


def _recurring_post_detail(post):
    state = '🟢 Active' if post.active else '⏸️ Paused'
    preview = discord.utils.escape_markdown(post.content)
    if len(preview) > 700:
        preview = preview[:697] + '...'
    return (
        f'# 🔁 {discord.utils.escape_markdown(post.name)[:80]}\n'
        f'**Status:** {state}\n'
        f'**Channel:** <#{post.channel_id}>\n'
        f'**Schedule:** {_recurring_schedule_label(post.schedule)}\n\n'
        f'**Message**\n{preview}'
    )[:1950]


class RecurringPostEditChannelSelect(discord.ui.Select):
    def __init__(self, post, options):
        super().__init__(placeholder='Choose new destination channel', options=options, min_values=1, max_values=1)
        self.post = post

    async def callback(self, interaction):
        channel_id = int(self.values[0])
        payload = {
            'postId': self.post.id,
            'name': self.post.name,
            'channelId': channel_id,
            'content': self.post.content,
            'schedule': self.post.schedule,
            'active': self.post.active,
        }
        await interaction.response.defer()
        try:
            response = await _recurring_call(interaction, self.view.guild, _RECURRING_VALIDATE_API, payload)
        except Exception:
            return await interaction.edit_original_response(
                content='That channel could not be used. Reopen Skill Management and check bot permissions.', view=None)
        await interaction.edit_original_response(
            content=_recurring_review_text(response['preview'], editing=True),
            view=RecurringPostSaveConfirmView(self.view.guild, self.view.admin_id, payload, editing=True),
        )


class RecurringPostEditChannelView(MessageChannelPicker):
    def __init__(self, guild, actor_id, post, choices, *, query='', page=0):
        super().__init__(guild, actor_id, choices, post=post, query=query, page=page)


class RecurringPostDetailView(Menu):
    def __init__(self, guild, actor_id, post):
        super().__init__(guild, actor_id)
        self.post = post
        self.post_id = post.id
        self.active = post.active
        self.action('Edit', self.edit)
        self.action('Change Channel', self.change_channel)
        self.action('Pause' if post.active else 'Resume', self.toggle)
        self.action('Delete', self.delete)
        self.action('Back', self.back)

    async def edit(self, interaction):
        await interaction.response.edit_message(
            content='# 🔁 Edit Recurring Post\nChoose the schedule type. Existing values are prefilled when the type stays the same.',
            view=RecurringPostScheduleView(
                self.guild,
                self.admin_id,
                self.post.channel_id,
                post=self.post,
            ),
        )

    async def change_channel(self, interaction):
        await open_message_channel_picker(interaction, self.guild, self.admin_id, post=self.post)

    async def toggle(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can change recurring posts.', ephemeral=True)
        response = await _recurring_call(
            interaction,
            self.guild,
            _RECURRING_SET_ACTIVE_API,
            {'postId': self.post_id, 'active': not self.active},
        )
        post = _recurring_post(response['post'])
        await interaction.response.edit_message(
            content=_recurring_post_detail(post),
            view=RecurringPostDetailView(self.guild, self.admin_id, post),
        )

    async def delete(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message(
                'Only the server owner can delete recurring posts.',
                ephemeral=True,
            )
        try:
            response = await _recurring_call(
                interaction,
                self.guild,
                _RECURRING_DELETE_PREVIEW_API,
                {'postId': self.post_id},
            )
            impact = dict(response.get('impact', {}))
            warning = str(response.get('warning', 'Deleting this recurring post cannot be undone.'))
        except Exception:
            return await interaction.response.send_message(
                'Delete preview is currently unavailable. Nothing was deleted.',
                ephemeral=True,
            )
        lines = [
            '# 🗑️ Delete Recurring Post?',
            warning,
            '',
            f'**Post:** {discord.utils.escape_markdown(self.post.name)[:80]}',
            f'**Configuration removed:** {"Yes" if impact.get("configurationRemoved") else "No"}',
            f'**Scheduler job removed:** {"Yes" if impact.get("schedulerJobRemoved") else "No"}',
            f'**Previously posted Discord messages removed:** {"Yes" if impact.get("previousDiscordMessagesDeleted") else "No"}',
            '',
            'Nothing changes until you confirm.',
        ]
        await interaction.response.edit_message(
            content='\n'.join(lines)[:1950],
            view=RecurringPostDeleteConfirmView(self.guild, self.admin_id, self.post_id),
        )

    async def back(self, interaction):
        await open_recurring_posts(interaction, self.guild, self.admin_id)


class RecurringPostDeleteConfirmView(Menu):
    def __init__(self, guild, actor_id, post_id):
        super().__init__(guild, actor_id)
        self.post_id = post_id
        self.action('Confirm Delete', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can delete recurring posts.', ephemeral=True)
        await _recurring_call(
            interaction,
            self.guild,
            _RECURRING_DELETE_API,
            {'postId': self.post_id},
        )
        response = await _recurring_call(
            interaction,
            self.guild,
            _RECURRING_LIST_API,
            {},
        )
        posts = tuple(_recurring_post(value) for value in response.get('posts', ()))
        await interaction.response.edit_message(
            content='✅ Recurring Post deleted.\n\n' + _recurring_overview(posts),
            view=RecurringPostsView(self.guild, self.admin_id, posts),
        )

    async def cancel(self, interaction):
        response = await _recurring_call(
            interaction,
            self.guild,
            _RECURRING_GET_API,
            {'postId': self.post_id},
        )
        post = _recurring_post(response['post'])
        await interaction.response.edit_message(
            content=_recurring_post_detail(post),
            view=RecurringPostDetailView(self.guild, self.admin_id, post),
        )


class ServerTemplatesView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.server_templates import TEMPLATES, progress
        self.templates = TEMPLATES
        for template in TEMPLATES:
            async def use(interaction, selected=template):
                await self.preview(interaction, selected)
            state = progress(guild, template)
            label = ('Resume Setup' if state in ('applying', 'remaining') else 'Preview Setup' if state == 'complete'
                     else 'Use Template') if len(TEMPLATES) == 1 else template.name
            self.action(label, use, style=discord.ButtonStyle.primary)
        self.action('Advanced Settings', self.advanced)
        self.action('Optional Modules', self.optional_modules)
        self.action('Skills', self.skills)
        self.action('Host Permission Check', self.host_permissions)
        self.action('Review System Messages', self.system_messages, row=1)
        self.action('Archive Merged Channels', self.archive_channels, row=1)
        self.action('Back to Management', self.back_to_management, row=1)

    async def back_to_management(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))

    async def archive_channels(self, interaction):
        if not await self.interaction_check(interaction):
            return
        from services import channel_archive
        draft = channel_archive.preview(self.guild, interaction.user)
        await interaction.response.edit_message(
            content=channel_archive.text(draft), view=ArchiveMergedChannelsView(self.guild, self.admin_id, draft),
            allowed_mentions=discord.AllowedMentions.none())

    async def system_messages(self, interaction):
        if not await self.interaction_check(interaction):
            return
        from services import template_system_messages as system_messages
        from services.server_templates import GAMERHQ
        await interaction.response.defer(ephemeral=True)
        try:
            plan = await system_messages.review(self.guild, interaction.user, interaction.client, GAMERHQ)
        except (ServerMessageError, discord.HTTPException, TimeoutError) as error:
            return await interaction.edit_original_response(content=str(error) if isinstance(error, ServerMessageError) else 'System message settings could not be verified. No changes made.', view=self)
        view = TemplateSystemMessagesView(self.guild, self.admin_id, plan)
        await interaction.edit_original_response(content=view.text(), view=view, allowed_mentions=discord.AllowedMentions.none())

    async def host_permissions(self, interaction):
        await open_host_permission_check(interaction, setup=True)

    async def skills(self, interaction):
        await open_skills(interaction, self.guild, self.admin_id)

    async def optional_modules(self, interaction):
        await interaction.response.edit_message(
            content='# Optional Modules\nPreview Marketplace or Affiliate Stats separately. Use Integrations for publisher connections and Skills for Skill-owned features.',
            view=TemplateModulesView(self.guild, self.admin_id))

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    def text(self):
        return ('# Server Templates\n' + '\n'.join(f'**{template.name}**' for template in self.templates)
                + '\nReview categories, channels, roles and the existing onboarding, profile, game selection, LFG and Events entry points. '
                  'Templates are optional. You can manage Skills directly. After Core setup, review System Messages to configure the native welcome destination.')

    async def advanced(self, interaction):
        await interaction.response.edit_message(content='# Advanced Server Structure', view=StructureView(self.guild, self.admin_id))

    async def preview(self, interaction, template):
        from services import server_templates as templates
        await interaction.response.defer(ephemeral=True)
        try:
            draft = await templates.preview(self.guild, interaction.user, template, interaction.client)
            await templates.add_onboarding_follow_up(self.guild, draft)
        except (ServerMessageError, discord.HTTPException, TimeoutError, ValueError):
            return await interaction.edit_original_response(content='The setup preview could not be verified. Open a fresh preview to try again.', view=self)
        view = TemplatePreviewView(self.guild, self.admin_id, draft)
        summary = templates.counts(draft)
        view.confirm.disabled = not templates.can_apply(draft)
        lines = [f'# {template.name}', 'Preview Setup', ' · '.join(f'{key} {value}' for key, value in summary.items()),
                 'Apply Template confirms the safe actions in this preview. Full Report lists every decision.',
                 templates.game_summary(draft)]
        if templates.binding_summary(draft):
            lines.append(templates.binding_summary(draft))
        if draft.get('install_permissions'):
            lines.append('**Core install baseline** · ' + draft['install_permissions']
                         + ' Existing channels are also checked for effective access.')
        staff = next((row for row in draft['structure']['rows'] if row['kind'] == 'staff-role'), None)
        if staff and staff['status'] != 'EXACT_MATCH':
            if staff['bulk_action'] in ('create', 'reuse'):
                action = 'create' if staff['bulk_action'] == 'create' else 'link the verified existing role'
                lines.append(f'Apply Template will {action} **GamerHQ Staff** for private-area access. '
                             'The template assigns it to nobody. Review private areas in a fresh preview afterward.')
                if staff['bulk_action'] == 'reuse':
                    lines.append('Review current role holders before confirming. They can see private areas once those areas grant access.')
            else:
                lines.append('GamerHQ Staff needs owner review. Private setup remains blocked. See Full Report for the reason.')
        if draft['new_boards']:
            lines.append(f"The template will also add default entry points in {len(draft['new_boards'])} new channels after verification.")
        await interaction.edit_original_response(content='\n'.join(lines), view=view, attachments=[],
                                                 allowed_mentions=discord.AllowedMentions.none())


class TemplateSystemMessagesView(Menu):
    def __init__(self, guild, actor_id, plan):
        super().__init__(guild, actor_id)
        self.plan = plan
        self.finished = False
        self.confirm.disabled = plan["before"] == plan["target"]

    def text(self):
        current = f"<#{self.plan['before']}>" if self.plan["before"] else "Not set"
        target = f"<#{self.plan['target']}>"
        status = "Already configured." if self.plan["before"] == self.plan["target"] else "Confirm to update the system message destination."
        return (f"# Review System Messages\nCurrent: {current}\nRecommended: {target}\n{status}\n"
                "Existing notification flags, Community settings and channel permissions are preserved. "
                "No channels or messages are deleted.")

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    @discord.ui.button(label="Confirm System Messages", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.finished:
            return await interaction.response.send_message("This review was already used. Reopen setup.", ephemeral=True)
        self.finished = True
        from services import template_system_messages as system_messages
        from services.server_templates import GAMERHQ
        await interaction.response.defer(ephemeral=True)
        try:
            changed = await system_messages.confirm(self.guild, interaction.user, interaction.client, GAMERHQ, self.plan)
            result = "System message destination updated and read back." if changed else "System message destination already configured."
        except (ServerMessageError, discord.HTTPException, TimeoutError) as error:
            result = str(error) if isinstance(error, ServerMessageError) else "Update outcome could not be verified. Reopen review before retrying."
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.edit_original_response(content=result, view=view, allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Back")
    async def back(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)
        self.stop()


class ArchiveMergedChannelsView(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.finished = False
        self.confirm.disabled = not draft["ready"]

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    @discord.ui.button(label="Confirm Archive", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.finished:
            return await interaction.response.send_message(
                "This review was already used. Open Archive Merged Channels again.", ephemeral=True)
        self.finished = True
        from services import channel_archive
        await interaction.response.defer(ephemeral=True)
        try:
            archived, problems = await channel_archive.archive(self.guild, interaction.user, self.draft)
            lines = [f"✅ Archived: {', '.join('#' + name for name in archived)}. "
                     "Undo is in the Owner Change Log."] if archived else []
            lines += [f"⚠️ {problem}." for problem in problems]
            result = "\n".join(lines)
        except (ServerMessageError, discord.HTTPException, TimeoutError) as error:
            result = (str(error) if isinstance(error, ServerMessageError)
                      else "The result could not be verified. Open Archive Merged Channels again.")
        await interaction.edit_original_response(
            content=result, view=ServerTemplatesView(self.guild, self.admin_id),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Back")
    async def back(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)
        self.stop()


class TemplateModulesView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.server_templates import OPTIONAL_SECTIONS
        for section in OPTIONAL_SECTIONS:
            async def review(interaction, selected=section):
                from cogs.server import OperationsView
                from services.server_operations import preview
                from services.server_templates import optional_section_rows
                await interaction.response.defer(ephemeral=True)
                draft = await preview(self.guild, interaction.user, 'setup', interaction.client, scope='bulk')
                draft['rows'] = optional_section_rows(draft, selected)
                view = OperationsView(self.guild, draft, interaction.client, friendly=True)
                await interaction.edit_original_response(**view.preview_message(include_report=True))
            self.action('Preview ' + section, review)
        self.action('Back', self.back)

    async def back(self, interaction):
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id


class TemplatePreviewView(ReportErrors, Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.finished = False
        self.review_pins.disabled = not draft.get('pin_grants')

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    @discord.ui.button(label='Copy Report', custom_id='gamerhq:report:copy')
    async def copy(self, interaction, button):
        from cogs.report_views import copy_report
        from services.server_templates import report_summary
        await copy_report(interaction, report_summary(self.draft))

    @discord.ui.button(label='Full Report', custom_id='gamerhq:report:full')
    async def full(self, interaction, button):
        from cogs.report_views import full_report
        from services.server_templates import report_details
        await full_report(interaction, report_details(self.draft), 'template-preview.txt')

    @discord.ui.button(label='Review Pin Permissions')
    async def review_pins(self, interaction, button):
        view = TemplatePinRepairView(self)
        automatic = sum(grant.automatic for grant in self.draft['pin_grants'].values())
        total = len(self.draft['pin_grants'])
        await interaction.response.send_message(
            f'# Core Pin Messages repair\n{automatic} of {total} channels can be repaired through this preview. '
            'Review the exact destinations in Full Report. Confirmation adds only Pin Messages for the Host member. '
            'A synced channel becomes unsynced if changed. Channels requiring an owner grant in Discord are skipped. '
            'This action changes no messages or pins.',
            view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Apply Template', style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        from services import server_templates as templates
        if self.finished:
            return await interaction.response.send_message('This preview has already been used.', ephemeral=True)
        self.finished = True
        stage = 'opening the setup confirmation'
        try:
            await interaction.response.defer(ephemeral=True)
            await interaction.edit_original_response(content='Applying the reviewed template and checking the result…', view=None, attachments=[])
            stage = 'applying the reviewed template'
            result, final, remaining = await templates.apply(self.guild, interaction.user, self.draft, interaction.client)
            stage = 'showing the verified results'
            title = 'Setup Complete' if not remaining else 'Setup Progress'
            details = '\n\n'.join(label.replace('_', ' ').title() + '\n' + '\n'.join(items)
                                  for label, items in result.items() if items)
            summary = (f"{title}\nReused {len(result['reused'])} · Created {len(result['created'])} · "
                       f"Failed {len(result['failed'])} · Blocked {final['Blocked']} · Remaining {remaining}")
            next_action = ('\nOpen a fresh preview to verify remaining actions before retrying.' if remaining else '')
            compact = '\n'.join([summary, *result['failed'], next_action]).strip()
            view = TemplateResultView(self.guild, self.admin_id, compact, details or summary)
            return await interaction.edit_original_response(
                content=f"# {summary}{next_action}", view=view, attachments=[],
                allowed_mentions=discord.AllowedMentions.none())
        except (ServerMessageError, discord.HTTPException, TimeoutError) as error:
            text = (str(error) if isinstance(error, ServerMessageError)
                    else f'Setup stopped while {stage}. Open `/server setup` for a fresh preview.')
            if interaction.response.is_done():
                return await interaction.followup.send(text, ephemeral=True)
            return await interaction.response.send_message(text, ephemeral=True)

    @discord.ui.button(label='Cancel')
    async def cancel(self, interaction, button):
        self.finished = True
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view, attachments=[])


class TemplatePinRepairView(ReportErrors, Menu):
    def __init__(self, parent):
        super().__init__(parent.guild, parent.admin_id)
        self.draft = parent.draft
        self.confirm.disabled = not any(grant.automatic for grant in self.draft['pin_grants'].values())

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    @discord.ui.button(label='Full Report', custom_id='gamerhq:report:full')
    async def report(self, interaction, button):
        from cogs.report_views import full_report
        from services.server_templates import report_details
        await full_report(interaction, report_details(self.draft), 'template-pin-preview.txt')

    @discord.ui.button(label='Confirm Pin Permissions', style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        from services import server_template_pins, server_templates

        if button.disabled:
            return await interaction.response.send_message('Open a fresh preview to review the remaining permissions.', ephemeral=True)
        button.disabled = True
        await interaction.response.defer(ephemeral=True)
        try:
            outcomes, refreshed = await server_template_pins.apply(self.guild, interaction.user, self.draft, interaction.client)
        except (ServerMessageError, discord.HTTPException, TimeoutError):
            return await interaction.followup.send(
                'Pin permission repair could not be verified. Reopen /server setup before retrying.', ephemeral=True)
        verification = (server_templates.report_details(refreshed) if refreshed else
                        'Board verification did not finish. Reopen /server setup before retrying.')
        details = '\n'.join([*(f'{name} — {outcome}' for name, outcome in outcomes), '', verification])
        summary = 'Pin permission review complete. Open a fresh Core preview to verify and apply managed entry points.'
        await interaction.followup.send(summary, ephemeral=True,
                                         view=TemplateResultView(self.guild, self.admin_id, summary, details))


class TemplateResultView(ReportErrors, Menu):
    def __init__(self, guild, actor_id, summary, details):
        super().__init__(guild, actor_id)
        self.summary, self.details = summary, details

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    @discord.ui.button(label='Copy Report', custom_id='gamerhq:report:copy')
    async def copy(self, interaction, button):
        from cogs.report_views import copy_report
        await copy_report(interaction, self.summary)

    @discord.ui.button(label='Full Report', custom_id='gamerhq:report:full')
    async def full(self, interaction, button):
        from cogs.report_views import full_report
        await full_report(interaction, self.details, 'template-results.txt')

    @discord.ui.button(label='Back to Templates')
    async def back(self, interaction, button):
        view = ServerTemplatesView(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)


class StructureView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.server_operations import PHASE_TITLES
        entries = [('Review Structure', 'reconcile', 'structure'), ('Preview Fixes', 'repair', None)]
        if actor_id == guild.owner_id:
            entries.insert(0, (PHASE_TITLES['bulk'], 'setup', 'bulk'))
            entries.extend((PHASE_TITLES[scope], mode, scope) for mode, scope in (
                ('setup', 'foundations'), ('setup', 'channels'), ('repair', 'placement'), ('setup', 'messages')))
            entries.append(('Review Existing Managed Messages', 'reconcile', 'messages'))
        for label, mode, scope in entries:
            async def run(interaction, selected=mode, phase=scope):
                from cogs.server import open_operation
                await open_operation(interaction, selected, friendly=True, scope=phase)
            self.action(label, run, style=discord.ButtonStyle.primary if scope == 'bulk' else discord.ButtonStyle.secondary)
        if actor_id == guild.owner_id:
            self.action('Removed Resources', self.removed_resources)
            self.action('Setup Wizard', self.wizard)
        self.action('Preview Duplicate Cleanup', self.duplicates)
        self.action('Back to Management', self.back)

    async def removed_resources(self, interaction):
        from services import resource_restore_service as restore
        names = restore.removed_names(self.guild)
        if not names:
            return await interaction.response.send_message(
                'No intentionally removed managed channels are waiting for restore.', ephemeral=True)
        await interaction.response.send_message(
            '# Removed Resources\nSelect a resource to preview an explicit restore. Nothing is recreated automatically.',
            view=RemovedResourcesView(self.guild, self.admin_id, names), ephemeral=True)

    async def wizard(self, interaction):
        view = SetupWizard(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)

    async def duplicates(self, interaction):
        from services.message_reconciliation import audit
        from cogs.server import DuplicateAuditView
        await interaction.response.defer(ephemeral=True)
        rows = await audit(self.guild, interaction.user, bot=interaction.client)
        view = DuplicateAuditView(self.guild, self.admin_id, rows, interaction.client, friendly=True)
        await interaction.edit_original_response(content=view.text(), view=view)

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


def integration_text(guild):
    from services.bot_group_service import LABELS, member
    return '# Integrations\nSelect an installed bot, then confirm its assignment.\n' + '\n'.join(
        f'• {label}: {"Available" if member(guild, name) else "Not available / optional"}' for name, label in LABELS.items())


class IntegrationsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        from services.bot_group_service import LABELS
        for name, label in LABELS.items():
            async def select(interaction, selected=name):
                await interaction.response.edit_message(content='Select the installed bot member for this integration.',
                    view=SelectBotView(self.guild, self.admin_id, selected))
            self.action(label, select)
        self.action('Back to Management', self.back, row=4)

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


class BotPicker(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder='Select Bot', min_values=1, max_values=1)

    async def callback(self, interaction):
        guild = self.view.guild
        selected = guild.get_member(self.values[0].id)
        if selected is None:
            try:
                selected = await guild.fetch_member(self.values[0].id)
            except discord.HTTPException:
                selected = None
        if selected is None or not selected.bot or selected.id == guild.me.id:
            return await interaction.response.send_message('Select an external bot that is currently a member of this server.', ephemeral=True)
        await interaction.response.edit_message(content=f'Use **{discord.utils.escape_markdown(selected.display_name)}** for this integration? No permissions change until you review fixes.',
            view=ConfirmBotView(guild, self.view.admin_id, self.view.integration, selected.id), allowed_mentions=discord.AllowedMentions.none())


class SelectBotView(Menu):
    def __init__(self, guild, actor_id, integration):
        super().__init__(guild, actor_id)
        self.integration = integration
        self.add_item(BotPicker())


class ConfirmBotView(Menu):
    def __init__(self, guild, actor_id, integration, member_id):
        super().__init__(guild, actor_id)
        self.integration, self.member_id, self.finished = integration, member_id, False

    @discord.ui.button(label='Confirm Bot', style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if self.finished or not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            member = await self.guild.fetch_member(self.member_id)
        except discord.HTTPException:
            member = None
        if member is None or member.id != self.member_id or not member.bot or member.id == self.guild.me.id:
            return await interaction.edit_original_response(content='That bot is no longer available. Select it again.', view=None)
        if not await self.interaction_check(interaction):
            return
        self.finished = True
        key = f'bot_member:{self.guild.id}:{self.integration}'
        changed = db.get_setting(key) != str(member.id)
        db.set_setting(key, member.id)
        from services.bot_group_service import remember_member
        remember_member(self.guild, member)
        if changed:
            from services.server_log_service import emit
            from services.bot_group_service import LABELS
            await emit(self.guild, 'integration:' + uuid.uuid4().hex, '🔌 Integration Updated',
                LABELS[self.integration] + ' bot assignment saved. Review permissions in `/server manage`.')
        await interaction.edit_original_response(content='Bot assignment saved. Review Structure / Preview Fixes to preview permissions.', view=StructureView(self.guild, self.admin_id))


class SetupCompleteView(Menu):
    def text(self):
        return '# ✅ GamerHQ Setup Complete\nGamerHQ is already configured.\nUse `/server manage` for normal administration.'

    @discord.ui.button(label='Open Server Management', style=discord.ButtonStyle.primary)
    async def manage(self, interaction, button):
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))

    @discord.ui.button(label='Run Setup Again — Advanced')
    async def again(self, interaction, button):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message('Only the owner can rerun setup.', ephemeral=True)
        view = SetupWizard(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)


class SetupWizard(Menu):
    def __init__(self, guild, actor_id, page=0):
        super().__init__(guild, actor_id)
        self.page = page
        self.section.label = 'Finish Setup' if page == 5 else 'Open Section'

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    def text(self):
        descriptions = ('Review existing channels before adding missing core resources.',
            'Choose installed bots. Optional integrations can be left unconfigured.',
            'Review managed roles and private areas before confirming changes.',
            'Configure the game library and optional channels in Games; events remain centralized.',
            'Review links, preview missing resources and fix permissions. Every change requires confirmation.',
            'Finish checks the core structure using stored resources. Unresolved items remain available for review.')
        return f'# GamerHQ Setup — {SECTIONS[self.page]}\nStep {self.page + 1} of 6\n{descriptions[self.page]}\n' + \
            'Use `/server setup` to return here after configuring a section.'

    @discord.ui.button(label='Open Section', style=discord.ButtonStyle.primary)
    async def section(self, interaction, button):
        manager = ManagementView(self.guild, self.admin_id)
        if self.page in (0, 4):
            await manager.structure(interaction, advanced=True)
        elif self.page == 1:
            await manager.integrations(interaction)
        elif self.page == 2:
            await manager.roles(interaction)
        elif self.page == 3:
            await manager.games(interaction)
        else:
            if structure_issues(self.guild):
                return await interaction.response.edit_message(content='Some core items still need review. Open the structure panel to continue.', view=StructureView(self.guild, self.admin_id))
            db.set_setting(setup_key(self.guild), '1')
            await interaction.response.defer(ephemeral=True)
            from services.server_log_service import emit
            await emit(self.guild, 'setup-complete', '✅ GamerHQ Setup Complete', 'Use `/server manage` for normal administration.')
            view = SetupCompleteView(self.guild, self.admin_id)
            await interaction.edit_original_response(content=view.text(), view=view)

    @discord.ui.button(label='Next')
    async def next(self, interaction, button):
        self.page = min(5, self.page + 1)
        self.section.label = 'Finish Setup' if self.page == 5 else 'Open Section'
        await interaction.response.edit_message(content=self.text(), view=self)

    @discord.ui.button(label='Back')
    async def back(self, interaction, button):
        self.page = max(0, self.page - 1)
        self.section.label = 'Finish Setup' if self.page == 5 else 'Open Section'
        await interaction.response.edit_message(content=self.text(), view=self)


class DeveloperView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action('Self-Test', self.selftest, style=discord.ButtonStyle.primary)
        self.action('Health', self.health)
        self.action('Configuration Preview', self.configuration_preview)
        for label, mode in [('Reconcile', 'reconcile'), ('Repair', 'repair')]:
            async def run(interaction, selected=mode):
                from cogs.server import open_operation
                await open_operation(interaction, selected)
            self.action(label, run)
        self.action('Duplicate Scan', self.duplicates)
        self.action('Legacy Game Migration', self.legacy_games)
        self.action('Production Doctor', self.doctor)
        self.action('Private Achievements', self.private_achievements)

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    async def health(self, interaction):
        from cogs.health import HealthView
        from services.health_service import scan, summary
        await interaction.response.defer(ephemeral=True)
        findings = await scan(self.guild, interaction.client, messages=False)
        await interaction.edit_original_response(content=summary(findings), view=HealthView(self.guild, self.admin_id, findings))

    async def selftest(self, interaction):
        await interaction.response.defer(ephemeral=True)
        view = SelfTestView(self.guild, self.admin_id)
        await interaction.edit_original_response(content=await view.render(interaction.client), view=view,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def configuration_preview(self, interaction):
        from services import server_configuration_preview
        await interaction.response.defer(ephemeral=True)
        try:
            summary, rows = await server_configuration_preview.preview(
                interaction.guild, interaction.user, interaction.client)
        except (ServerMessageError, discord.HTTPException, OSError, ValueError, TimeoutError):
            return await interaction.edit_original_response(
                content='Configuration could not be verified. Retry from the configured guild as its owner.',
                view=None)
        view = ConfigurationPreviewView(self.guild, self.admin_id, summary, rows)
        await interaction.edit_original_response(content=view.text(), view=view,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def duplicates(self, interaction):
        from services.message_reconciliation import audit
        from cogs.server import DuplicateAuditView
        await interaction.response.defer(ephemeral=True)
        rows = await audit(self.guild, interaction.user, bot=interaction.client)
        view = DuplicateAuditView(self.guild, self.admin_id, rows, interaction.client)
        await interaction.edit_original_response(content=view.text(), view=view)

    async def legacy_games(self, interaction):
        from cogs.game_channels import GamesList
        view = GamesList(self.guild, self.admin_id, 'legacy')
        await interaction.response.edit_message(content=view.text(), view=view)

    async def private_achievements(self, interaction):
        await interaction.response.send_modal(PrivateAchievementsModal())

    async def doctor(self, interaction):
        await interaction.response.send_message('Production Doctor runs on the VPS without Discord changes:\n'
            '```sh\npython -m tools.production_doctor --help\n```\n'
            'Follow docs/PRODUCTION_OPERATIONS.md. Never paste `.env` contents into Discord.', ephemeral=True)


class SelfTestView(Menu):
    """Owner-only, read-only feature self-test with test-account configuration."""

    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action('Run Again', self.again, style=discord.ButtonStyle.primary)
        self.action('Test Accounts', self.accounts)

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    async def render(self, bot):
        from services import feature_selftest, selftest_journeys
        checks = await feature_selftest.run(self.guild, bot, messages=True)
        feature_selftest.save(checks, guild_id=self.guild.id)
        note = ('Staging: one test event was created and deleted again.' if selftest_journeys.allowed(bot)
                else 'Read-only. Nothing was changed.')
        return (f'# 🧪 GamerHQ Self-Test\n{note}\n'
                + feature_selftest.report(checks, limit=1700))[:1990]

    async def again(self, interaction):
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content=await self.render(interaction.client), view=self,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def accounts(self, interaction):
        await interaction.response.send_modal(SelfTestAccountsModal(self))


class SelfTestAccountsModal(discord.ui.Modal, title='Self-Test Accounts'):
    def __init__(self, view):
        super().__init__()
        from services import feature_selftest
        self.view = view
        current = ', '.join(map(str, feature_selftest.test_member_ids(view.guild.id)))
        self.ids = discord.ui.TextInput(label='Discord user IDs (comma separated)', default=current,
            required=False, max_length=120, placeholder='Up to 5 test account IDs')
        self.add_item(self.ids)

    async def on_submit(self, interaction):
        from services import feature_selftest
        if not interaction.guild or interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can set test accounts.', ephemeral=True)
        try:
            ids = feature_selftest.parse_member_ids(self.ids.value)
        except ValueError as error:
            return await interaction.response.send_message(f'❌ {error}', ephemeral=True)
        feature_selftest.set_test_member_ids(interaction.guild.id, ids)
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content=await self.view.render(interaction.client), view=self.view,
                                                 allowed_mentions=discord.AllowedMentions.none())


class PrivateAchievementsModal(discord.ui.Modal, title='Private Achievements'):
    """Stores the hidden achievements; nothing here shows or logs their names."""

    code = discord.ui.TextInput(label='Code', style=discord.TextStyle.paragraph, max_length=4000,
                                placeholder='Made by tools/private_achievements.py. Replaces the stored rules.')

    async def on_submit(self, interaction):
        from services import private_achievements, progression_structure
        if not interaction.guild or interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can store private achievements.',
                                                           ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            data = private_achievements.unpack(self.code.value)
            added = await progression_structure.store_private_achievements(
                getattr(interaction.client, 'skill_runtime', None), interaction.guild, data)
        except ValueError as error:
            return await interaction.followup.send(f'❌ {error}', ephemeral=True)
        except Exception as error:
            logging.getLogger(__name__).warning('Private achievements not stored guild=%s error=%s', interaction.guild.id, type(error).__name__)
            return await interaction.followup.send('❌ Progression did not accept the achievements. Nothing was stored.',
                                                   ephemeral=True)
        await interaction.followup.send(f"✅ Stored {len(data['achievements'])} hidden achievements and "
                                        f"{len(data['rules'])} rules. {added} were new in Progression.", ephemeral=True)


class ConfigurationPreviewView(Menu):
    def __init__(self, guild, actor_id, summary, rows):
        super().__init__(guild, actor_id)
        self.summary, self.rows, self.page = summary, rows, 0
        self.last = (len(rows) + 7) // 8

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    def text(self):
        lines = ['# Server Configuration Preview', 'Read-only. Review each action in the existing setup tools.']
        if self.page == 0:
            lines.extend(self.summary)
        else:
            offset = (self.page - 1) * 8
            for kind, name, action, detail in self.rows[offset:offset + 8]:
                label = discord.utils.escape_mentions(discord.utils.escape_markdown(name[:80]))
                lines.append(f'• {kind} / {label} · {action} · {detail}')
        lines.append(f'Page {self.page + 1}/{self.last + 1}')
        return '\n'.join(lines)[:1950]

    @discord.ui.button(label='Previous')
    async def previous(self, interaction, button):
        self.page = max(0, self.page - 1)
        await interaction.response.edit_message(content=self.text(), view=self)

    @discord.ui.button(label='Next')
    async def next_page(self, interaction, button):
        self.page = min(self.last, self.page + 1)
        await interaction.response.edit_message(content=self.text(), view=self)


class RemovedResourcesView(Menu):
    def __init__(self, guild, actor_id, names):
        super().__init__(guild, actor_id)
        options = [discord.SelectOption(label=name[:100], value=name) for name in names[:25]]
        picker = discord.ui.Select(placeholder='Choose removed resource', options=options)

        async def choose(interaction):
            if interaction.user.id != self.guild.owner_id:
                return await interaction.response.send_message('Only the server owner can restore resources.', ephemeral=True)
            from services import resource_restore_service as restore
            try:
                draft = restore.preview(self.guild, interaction.user, picker.values[0])
            except ServerMessageError as exc:
                return await interaction.response.send_message(str(exc), ephemeral=True)
            row = draft['row']
            parent = self.guild.get_channel(draft['parent_id'])
            await interaction.response.send_message(
                f"# Restore {row['label']}\nCreate a new managed channel under **{parent.name}**? "
                "The previous Discord channel history cannot be recovered.",
                view=RestoreRemovedConfirm(self.guild, interaction.user.id, draft),
                ephemeral=True,
            )

        picker.callback = choose
        self.add_item(picker)


class RestoreRemovedConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.action('Confirm Restore', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if interaction.user.id != self.guild.owner_id:
            return await interaction.response.send_message('Only the server owner can restore resources.', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        from services import resource_restore_service as restore
        try:
            resource = await restore.restore(self.guild, interaction.user, self.draft)
            await interaction.edit_original_response(
                content=f'✅ Restored {resource.mention}. Existing application data was preserved.', view=None)
        except (ServerMessageError, discord.HTTPException) as exc:
            await interaction.edit_original_response(content=str(exc), view=None)

    async def cancel(self, interaction):
        await interaction.response.edit_message(content='Cancelled. Nothing restored.', view=None)
