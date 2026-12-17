"""Transient Discord views for the installed Event Manager's public operations."""
from __future__ import annotations

from datetime import datetime
import logging
import time
from zoneinfo import ZoneInfo

import discord
from skill_runtime import ManagementConflictError

from cogs.event_editor import safe


def session_open(row, event):
    duration = row.get("configSnapshot", event["config"])["durationMinutes"]
    return row["status"] in ("scheduled", "active") and row["startAt"] + duration * 60 > time.time()


def legacy_membership(event):
    """The reviewed Skill has no mode marker; only legacy records are supported."""
    return "membershipMode" not in event or event["membershipMode"] == "legacy"


def can_offer_membership_leave(event, occurrences, actor):
    """UI eligibility only; the Skill remains authoritative for the mutation."""
    if not legacy_membership(event) or event["status"] not in ("active", "paused"):
        return False
    if actor in event.get("revokedAccess", ()):
        return False
    if actor == event.get("ownerId") or actor in event["members"]:
        return True
    # Legacy session-only participants can leave the event using the existing
    # Skill operation. Invitations and completed attendance confer no access.
    return any(actor in row["participants"] and session_open(row, event) for row in occurrences)


class EventView(discord.ui.View):
    def __init__(self, cog, interaction):
        super().__init__(timeout=600)
        self.cog = cog
        self.actor_id = interaction.user.id
        self.guild_id = interaction.guild.id

    async def interaction_check(self, interaction):
        if getattr(interaction.guild, "id", None) == self.guild_id and interaction.user.id == self.actor_id:
            return True
        await interaction.response.send_message("Open your own event controls to use this action.", ephemeral=True)
        return False

    async def invoke(self, interaction, event_id, action, *, start_at=None):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            if start_at is not None:
                await self.cog.member_action(interaction, event_id, action, start_at=start_at)
            else:
                await self.cog.action(interaction, event_id, action)
        except (ValueError, PermissionError, ManagementConflictError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def on_error(self, interaction, error, item):
        logging.getLogger(__name__).error("Event navigation failed", exc_info=error)
        response = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await response("Event Manager could not complete this action. Try again.", ephemeral=True)


class EventPicker(EventView):
    PAGE_SIZE = 25

    def __init__(self, cog, interaction, events, counts, action, title, *, applications=False, official_team=False):
        super().__init__(cog, interaction)
        self.events = sorted(events, key=lambda event: (event.get("nextOccurrence") or float("inf"), event["config"]["name"].casefold()))
        self.action, self.title, self.counts = action, title, counts
        self.applications = applications
        self.official_team = official_team
        self.page = 0
        self.rebuild()

    def content(self):
        pages = (len(self.events) - 1) // self.PAGE_SIZE + 1
        return f"# {self.title}\n\nChoose an event · Page {self.page + 1} of {pages}"

    def rebuild(self):
        self.clear_items()
        start = self.page * self.PAGE_SIZE
        events = self.events[start:start + self.PAGE_SIZE]
        options = []
        for i, event in enumerate(events):
            config = event["config"]
            stamp = event.get("nextOccurrence")
            date = datetime.fromtimestamp(stamp, ZoneInfo(config["timezone"])).strftime("%d %b %H:%M") if stamp else "No upcoming date"
            parts = [event["status"].title(), date, f"{len(event['members'])} members",
                     f"{self.counts.get(event['id'], 0)}/{config['maxPlayers']} registered"]
            if config.get("game"):
                parts.insert(0, config["game"])
            label = ("🏆 " if event.get("official") is True else "") + config["name"]
            options.append(discord.SelectOption(label=label[:100], value=str(i), description=" · ".join(parts)[:100]))
        select = discord.ui.Select(placeholder="Choose by event title", options=options)

        async def selected(interaction):
            await self.invoke(interaction, events[int(select.values[0])]["id"], self.action)

        select.callback = selected
        self.add_item(select)
        for shift, label, disabled in ((-1, "Previous", self.page == 0), (1, "Next", start + self.PAGE_SIZE >= len(self.events))):
            button = discord.ui.Button(label=label, row=1, disabled=disabled)

            async def turn(interaction, delta=shift):
                if await self.interaction_check(interaction):
                    self.page = min(max(self.page + delta, 0), (len(self.events) - 1) // self.PAGE_SIZE)
                    self.rebuild()
                    await interaction.response.edit_message(content=self.content(), view=self)

            button.callback = turn
            self.add_item(button)
        if self.applications:
            button = discord.ui.Button(label="Applications", row=1)

            async def applications(interaction):
                if await self.interaction_check(interaction):
                    from cogs.event_applications import show_mine
                    await interaction.response.defer(ephemeral=True)
                    await show_mine(self.cog, interaction)

            button.callback = applications
            self.add_item(button)
        if self.official_team:
            from cogs.event_official import add_team_button
            add_team_button(self, row=2)


# Group already-eligible actions; the public Skill operations remain unchanged.
EVENT_MENUS = (
    ("players", "Players & Invitations", ("players", "manage-applications", "leave-series")),
    ("settings", "Event Settings", ("edit",)),
    ("organizer", "Organizer & Team", ("assign-organizer",)),
    ("attendance", "Attendance", ("attendance-plan", "confirm-attendance")),
    ("more", "More Actions", ("pause", "resume", "cancel-session", "sync", "delete",
                              "server-events", "cleanup-list")),
)
EVENT_MENU_NAMES = {key: label for key, label, _ in EVENT_MENUS}


def event_menu(actions, requested="main"):
    """Partition existing eligible actions without adding or removing operations."""
    groups = {key: [(action, label) for action, label in actions if action in keys]
              for key, _, keys in EVENT_MENUS}
    if requested in groups and groups[requested]:
        return requested, groups[requested] + [("menu:main", "Back")]
    grouped = {action for _, _, keys in EVENT_MENUS for action in keys}
    root = [(action, label) for action, label in actions if action not in grouped]
    root.extend((f"menu:{key}", label) for key, label, _ in EVENT_MENUS if groups[key])
    return "main", root


class EventActions(EventView):
    def __init__(self, cog, interaction, event, occurrences, manages, *, attendance=False, applications=False, membership_leave=False, menu="main"):
        super().__init__(cog, interaction)
        self.event = event
        self.manages = manages
        self.menu = "main"
        self.session = None
        if event["status"] == "deleted" or not legacy_membership(event):
            return
        self.session = min((row for row in occurrences if session_open(row, event)),
                           key=lambda row: row["startAt"], default=None)
        user = str(interaction.user.id)
        attending = self.session and user in self.session["participants"]
        actions = []
        if attending:
            actions.append(("leave", "Skip Session" if event["config"].get("kind") == "recurring" else "Leave Event"))
        elif event["status"] == "active" and (event["config"]["visibility"] == "public"
                or user in event["members"] or user == event.get("ownerId")):
            if applications and event["config"].get("participationMode") == "application_required" and user not in event["members"]:
                actions.append(("apply", "Apply"))
            else:
                actions.append(("join", "Join Session" if membership_leave and
                                event["config"].get("kind") == "recurring" else "Join"))
        if applications and user == event.get("ownerId") and (
                event["config"].get("participationMode") == "application_required" or "applicationPolicyRevision" in event):
            actions.append(("manage-applications", "Manage Applications"))
        if event["config"].get("kind") == "recurring":
            if membership_leave and can_offer_membership_leave(event, occurrences, user):
                # Root action, separate from the occurrence-specific Skip Session.
                actions.append(("leave-event", "Leave Event"))
            elif not membership_leave and (
                    user in event["members"] or user == event.get("ownerId") or attending):
                actions.append(("leave-series", "Leave Event Permanently"))
        if attendance:
            actions.append(("attendance-plan", "My Attendance"))
        actions.append(("switch-event", "Switch Event"))
        permissions = interaction.user.guild_permissions
        if permissions.administrator or permissions.manage_guild:
            actions.append(("server-events", "All Server Events"))
            runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
            if runtime and runtime.registry.contains("event-manager") and any(
                    api.id == "event-manager.cleanup-list.v1" for api in
                    runtime.registry.get("event-manager").manifest.management_apis.exposes):
                actions.append(("cleanup-list", "Deleted Events"))
        if manages:
            actions.extend([("edit", "Edit Event"), ("players", "Manage Players"),
                            ("pause", "Pause") if event["status"] == "active" else ("resume", "Resume")])
            if self.session:
                actions.append(("cancel-session", "Cancel Session"))
            actions.append(("sync", "Sync Event"))
            actions.append(("delete", "Delete Event"))
            if event.get("official") is True and event.get("canReassignOfficial") is True:
                actions.append(("assign-organizer", "Assign Organizer"))
        if manages and user == event.get("ownerId"):
            from services.progression_completion import supports_completion, cutover, eligible_rows
            if supports_completion(getattr(interaction, "client", None)) and eligible_rows(
                    event, occurrences, interaction.user.id, not_before=cutover(interaction.guild.id), now=int(time.time())):
                actions.append(("confirm-attendance", "Confirm Attendance"))
        self.menu, visible_actions = event_menu(actions, menu)
        for index, (action, label) in enumerate(visible_actions):
            button = discord.ui.Button(label=label, row=index // 4,
                style=discord.ButtonStyle.danger if action in ("delete", "cancel-session") else discord.ButtonStyle.secondary)

            async def clicked(interaction, choice=action):
                start_at = self.session["startAt"] if self.session and choice in ("join", "leave") else None
                await self.invoke(interaction, event["id"], choice, start_at=start_at)

            button.callback = clicked
            self.add_item(button)

    def content(self):
        event, config = self.event, self.event["config"]
        if not legacy_membership(event):
            return "These event controls are unavailable. Reopen My Events."
        lines = [f"# {safe(config['name'], 100)}", f"{event['status'].title()} · {config['visibility'].title()}"]
        if event.get("official") is True:
            lines.insert(1, "🏆 Official GamerHQ Event")
            if self.manages and event.get("canReassignOfficial") is not True:
                lines.append("Only a server administrator can assign an official organizer.")
        elif self.manages:
            lines.insert(1, "Member Event")
            lines.append("Official organizer assignment is only available for official events. Normal host succession is unchanged.")
        if config.get("game"):
            lines.append(f"Game: {safe(config['game'], 100)}")
        if event.get("summary"):
            lines.append(safe(event["summary"], 300))
        lines.append(f"{len(event['members'])} event members")
        if self.session:
            lines.append(f"<t:{self.session['startAt']}:F> · {len(self.session['participants'])}/{config['maxPlayers']} registered")
        elif event.get("nextOccurrence"):
            lines.append(f"Next session: <t:{event['nextOccurrence']}:F>")
        if self.menu != "main":
            lines.append(f"\n**{EVENT_MENU_NAMES[self.menu]}**")
        return "\n".join(lines)


class ConfirmEventChange(EventView):
    def __init__(self, cog, interaction, event_id, operation, revision, start_at=None):
        super().__init__(cog, interaction)
        self.operation, self.event_id, self.revision, self.start_at = operation, event_id, revision, start_at
        self.confirm.label = {"delete": "Delete Event", "delete-retire": "Delete Event", "cleanup": "Clean Up Event"}.get(operation, "Cancel Session")

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        from cogs.event_manager import call
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        payload = {"eventId": self.event_id, "revision": self.revision}
        if self.start_at is not None:
            payload.update(startAt=self.start_at, status="cancelled")
        try:
            await call(interaction, self.operation, payload)
        except (ValueError, PermissionError, ManagementConflictError) as error:
            return await interaction.followup.send(str(error)[:300], ephemeral=True)
        self.stop()
        deleting = self.operation in ("delete", "delete-retire", "cleanup")
        await interaction.edit_original_response(content="Event ended; synchronizing resources." if deleting else "Session cancelled.", view=None)
        await self.cog.finish(interaction, self.event_id,
                              "Event ended. Database attendance history retained." if deleting else "The event chat and attendance history were retained.")

    @discord.ui.button(label="Keep Event", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            self.stop()
            await interaction.response.edit_message(content="No changes saved.", view=None)
