"""Owner/admin read-only diagnostics and friendly server-check dashboard."""
import io

import discord

from services.response_service import SafeView
from services.game_area_cleanup import authorized
from services import area_status, health_service
from services.health_presentation import Priority, classify, project
from cogs.report_views import ReportErrors


GROUPS = (
    "Core", "Games", "Community", "LFG & Voice", "Support",
    "Integrations", "Security & Privacy", "Review findings",
)
PAGE_SIZE = 3
PRIORITY_LABELS = {
    Priority.PASS: ("✅", "Ready"),
    Priority.INFORMATION: ("ℹ️", "Information"),
    Priority.OPTIONAL: ("ℹ️", "Optional"),
    Priority.RECOMMENDATION: ("💡", "Recommendation"),
    Priority.ACTION: ("⚠️", "Action required"),
    Priority.CRITICAL: ("❌", "Critical"),
}
ROUTE_LABELS = {
    "games": "Review Games", "integrations": "Review Integrations",
    "structure": "Review Structure", "support": "Review Support",
    "permissions": "Review Host Permissions", "management": "Review Features",
    "server_log": "Review Server Log", "technical": "Technical Report",
}


def group_for(finding):
    return classify(finding).rule.area


def grouped(findings):
    result = {name: [] for name in GROUPS}
    for finding in findings:
        result[group_for(finding)].append(finding)
    return result


def group_state(rows):
    return max((classify(row).priority for row in rows), default=Priority.PASS)


def state_label(state):
    return PRIORITY_LABELS[state]


def dashboard(findings):
    status = project(findings)
    explanations = {
        "BLOCKED": "Critical conditions or missing storage evidence prevent a ready verdict.",
        "ACTION REQUIRED": "Some conditions need verification before readiness can be confirmed.",
        "READY WITH RECOMMENDATIONS": "No urgent conditions were reported by these checks.",
        "READY": "No urgent conditions or recommendations were reported by these checks.",
    }
    lines = [
        "# 🩺 GamerHQ Server Check",
        f"**{status.verdict}** — {explanations[status.verdict]}",
        f'{status.count(Priority.CRITICAL)} critical · {status.count(Priority.ACTION)} action required · '
        f'{status.count(Priority.RECOMMENDATION)} recommendations · '
        f'{status.count(Priority.OPTIONAL) + status.count(Priority.INFORMATION)} optional / info',
        "",
    ]
    if status.top_actions:
        lines.append("**Recommended next actions**")
        for index, row in enumerate(status.top_actions, 1):
            lines.extend((
                f"{index}. **{row.rule.title}** — {state_label(row.priority)[1]}",
                f"   {row.rule.impact}",
                f"   Next: {row.rule.next_action}",
            ))
    else:
        lines.append("No actionable findings from this scan.")
    lines.extend(("", "Choose an area for more findings. Technical Report runs the deeper read-only scan.",
                  "These checks do not replace live functional acceptance. Nothing was changed."))
    return "\n".join(lines)


def detail_rows(findings, name):
    return tuple(row for row in project(findings).findings
                 if row.rule.area == name and row.priority != Priority.PASS)


def page_count(findings, name):
    return max(1, (len(detail_rows(findings, name)) + PAGE_SIZE - 1) // PAGE_SIZE)


def visible_rows(findings, name, page=0):
    if name is None:
        return project(findings).top_actions
    page = max(0, min(page, page_count(findings, name) - 1))
    return detail_rows(findings, name)[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]


def group_detail(findings, name, page=0):
    rows = grouped(findings).get(name, [])
    emoji, label = state_label(group_state(rows))
    total = page_count(findings, name)
    page = max(0, min(page, total - 1))
    lines = [f"# {emoji} {name} · {label}",
             "**Read-only. No repair is performed here.**",
             f"Page {page + 1} of {total} · {sum(row.state == 'PASS' for row in rows)} checks passed.",
             ""]
    current = visible_rows(findings, name, page)
    if not current:
        lines.append("No additional findings in this area.")
    for row in current:
        icon, priority = state_label(row.priority)
        lines.extend((f"{icon} **{row.rule.title}** — {priority}",
                      row.rule.impact, f"Next: {row.rule.next_action}", ""))
    lines.append("Review actions open existing management tools only. Technical Report preserves the exact scanner results.")
    return "\n".join(lines)


class AreaSelect(discord.ui.Select):
    def __init__(self, view):
        groups = grouped(view.findings)
        options = []
        for name in GROUPS:
            rows = groups[name]
            if not rows:
                continue
            emoji, label = state_label(group_state(rows))
            problems = sum(classify(row).priority >= Priority.RECOMMENDATION for row in rows)
            options.append(discord.SelectOption(
                label=name,
                value=name,
                emoji=emoji,
                description=(label + (f" · {problems} need attention" if problems else ""))[:100],
                default=name == view.selected,
            ))
        super().__init__(placeholder="Choose an area", min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction):
        view = self.view
        if view is None or not await view.interaction_check(interaction):
            return
        if not self.values or not grouped(view.findings).get(self.values[0]):
            return await interaction.response.send_message("Finding area changed. Refresh the check.", ephemeral=True)
        view.selected = self.values[0]
        view.page = 0
        view.rebuild()
        await interaction.response.edit_message(
            content=view.text(),
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class HealthView(ReportErrors, SafeView):
    """Friendly read-only server check; /server health and /server manage share it."""

    def __init__(self, guild, actor_id, findings, *, selected=None):
        super().__init__(timeout=240)
        self.guild = guild
        self.actor_id = actor_id
        self.findings = findings
        self.selected = selected
        self.page = 0
        self.rebuild()

    async def interaction_check(self, interaction):
        if (getattr(getattr(interaction, "guild", None), "id", None) != self.guild.id
                or interaction.user.id != self.actor_id or not authorized(self.guild, interaction.user)):
            await interaction.response.send_message("❌ Owner or administrator access required.", ephemeral=True)
            return False
        return True

    def text(self):
        return group_detail(self.findings, self.selected, self.page) if self.selected else dashboard(self.findings)

    def rebuild(self):
        self.clear_items()
        available = grouped(self.findings)
        if self.selected and not available.get(self.selected):
            self.selected = None
        self.page = max(0, min(self.page, page_count(self.findings, self.selected) - 1))
        if any(available.values()):
            self.add_item(AreaSelect(self))

        back = discord.ui.Button(label="Overview", style=discord.ButtonStyle.secondary, row=1,
                                 disabled=self.selected is None)
        back.callback = self.overview
        self.add_item(back)

        refresh = discord.ui.Button(label="Refresh", emoji="🔄", row=1)
        refresh.callback = self.refresh
        self.add_item(refresh)

        details = discord.ui.Button(label="Technical Report", emoji="🔎", style=discord.ButtonStyle.primary, row=1)
        details.callback = self.details
        self.add_item(details)

        if self.selected:
            previous = discord.ui.Button(label="Previous", row=2, disabled=self.page == 0)
            previous.callback = self.previous_page
            self.add_item(previous)
            following = discord.ui.Button(label="Next", row=2,
                                          disabled=self.page + 1 >= page_count(self.findings, self.selected))
            following.callback = self.next_page
            self.add_item(following)

        routes = dict.fromkeys(row.rule.destination for row in
                               visible_rows(self.findings, self.selected, self.page)
                               if row.priority >= Priority.RECOMMENDATION)
        for route in routes:
            if route == "technical":
                continue  # The report button is always available.
            button = discord.ui.Button(label=ROUTE_LABELS[route], row=3)

            async def callback(interaction, destination=route):
                await self.open_destination(interaction, destination)

            button.callback = callback
            self.add_item(button)

        close = discord.ui.Button(label="Close", row=4)
        close.callback = self.close
        self.add_item(close)
        if self.actor_id == self.guild.owner_id:
            copy = discord.ui.Button(label='Copy Report', row=4, custom_id='gamerhq:report:copy')
            copy.callback = self.copy_report
            self.add_item(copy)

    async def change_page(self, interaction, delta):
        if not await self.interaction_check(interaction) or not self.selected:
            return
        self.page += delta
        self.rebuild()
        await interaction.response.edit_message(content=self.text(), view=self,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def previous_page(self, interaction):
        await self.change_page(interaction, -1)

    async def next_page(self, interaction):
        await self.change_page(interaction, 1)

    async def copy_report(self, interaction):
        if interaction.user.id != self.guild.owner_id or not await self.interaction_check(interaction):
            return
        from cogs.report_views import copy_report
        issues = [f for f in self.findings if f.state not in {'PASS', 'INFO'}]
        lines = ['GamerHQ Server Health', f'{len(self.findings)} checks · {len(issues)} need attention']
        lines.extend(f'{f.state}: {f.name} — {f.detail}' for f in issues)
        lines.append('Next: Open the affected area in Server Check to review available actions.')
        await copy_report(interaction, '\n'.join(lines))

    async def overview(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.selected = None
        self.page = 0
        self.rebuild()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def details(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.edit_original_response(
            content="🔄 Running Deep Check…\nChecking managed messages and recovery mappings.",
            view=None,
        )
        try:
            self.findings = await health_service.scan(self.guild, interaction.client, messages=True)
            area_status.remember(self.guild.id, self.findings)
        except (TimeoutError, discord.HTTPException):
            self.rebuild()
            await interaction.edit_original_response(
                content="Detailed checks could not finish. Nothing was changed; retry later.",
                view=self,
            )
            return
        report = "\n".join(
            f'{"WARNING" if f.state == "WARN" else f.state.replace("_", " ")}: {f.name} — {f.detail}'
            for f in self.findings
        )
        report += "\n\nRegistered commands\n" + "\n".join(
            "/" + name + " — " + description
            for name, description in health_service.command_inventory(interaction.client, self.guild)
        )
        self.rebuild()
        await interaction.edit_original_response(
            content=self.text() + "\n\n📎 Complete technical results are attached.",
            view=self,
            attachments=[discord.File(io.BytesIO(report.encode("utf-8")), filename="gamerhq-server-check.txt")],
        )

    async def refresh(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content="🔄 Checking GamerHQ…", view=None)
        try:
            self.findings = await health_service.scan(self.guild, interaction.client, messages=False)
            area_status.remember(self.guild.id, self.findings)
        except (TimeoutError, discord.HTTPException):
            self.rebuild()
            return await interaction.edit_original_response(
                content="The Server Check could not finish. Nothing was changed; retry shortly.",
                view=self,
            )
        self.rebuild()
        await interaction.edit_original_response(content=self.text(), view=self, attachments=[])

    async def open_destination(self, interaction, destination):
        if not await self.interaction_check(interaction):
            return
        allowed = {row.rule.destination for row in
                   visible_rows(self.findings, self.selected, self.page)
                   if row.priority >= Priority.RECOMMENDATION}
        if destination not in allowed:
            return await interaction.response.send_message(
                "Finding changed. Refresh the check.", ephemeral=True)
        from cogs.server_management import (
            ManagementView, StructureView, IntegrationsView, integration_text,
            manage_text, open_host_permission_check,
        )
        if destination == "games":
            from cogs.game_channels import GamesMenu
            view = GamesMenu(self.guild, self.actor_id)
            return await interaction.response.edit_message(content=view.text(), view=view)
        if destination == "support":
            if self.actor_id == self.guild.owner_id:
                from cogs.ticket_entry_repair import open_management
                return await open_management(interaction)
            return await interaction.response.send_message(
                "Support-entry repair is owner-only. Ask the server owner to review it.",
                ephemeral=True,
            )
        if destination == "permissions":
            return await open_host_permission_check(interaction)
        if destination == "server_log":
            return await ManagementView(self.guild, self.actor_id).server_log(interaction)
        if destination == "integrations":
            return await interaction.response.edit_message(
                content=integration_text(self.guild),
                view=IntegrationsView(self.guild, self.actor_id),
            )
        if destination == "structure":
            return await interaction.response.edit_message(
                content="# 🧱 Server Structure\nReview existing resources before applying any changes.",
                view=StructureView(self.guild, self.actor_id),
            )
        if destination == "technical":
            return await self.details(interaction)
        if destination == "management":
            return await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.actor_id))
        return await interaction.response.send_message("No supported management destination.", ephemeral=True)

    async def close(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.edit_message(content="Server Check closed. Nothing was changed.", view=None)
        self.stop()


async def open_server_check(interaction):
    if not interaction.guild or not authorized(interaction.guild, interaction.user):
        return await interaction.response.send_message("❌ Owner or administrator access required.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    await interaction.edit_original_response(
        content="🔄 Checking GamerHQ…\nReading stored mappings, current server structure and effective access.",
        view=None,
    )
    try:
        findings = await health_service.scan(interaction.guild, interaction.client, messages=False)
    except (TimeoutError, discord.HTTPException):
        return await interaction.edit_original_response(
            content="The Server Check could not finish. Nothing was changed; retry shortly.",
            view=None,
        )
    area_status.remember(interaction.guild.id, findings)
    view = HealthView(interaction.guild, interaction.user.id, findings)
    await interaction.edit_original_response(content=view.text(), view=view)
