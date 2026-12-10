"""Transient, private participation views over the Event Manager's public contracts.

No event persistence, admission rule, scheduler or Discord resource identity lives here.
"""
from __future__ import annotations

import logging
import secrets

import discord
from skill_runtime import ManagementConflictError
from skill_runtime.runtime.management_router import SkillManagementError

from cogs.event_editor import safe
from cogs.event_navigation import EventView

MEMBER_APPLICATION_OPERATIONS = frozenset({
    "application-preview", "application-submit", "application-get", "application-mine",
    "application-list", "application-review", "application-withdraw",
})
NOTIFICATION_OPERATIONS = frozenset({"application-notification-claim", "application-notification-result"})
APPLICATION_OPERATIONS = MEMBER_APPLICATION_OPERATIONS | NOTIFICATION_OPERATIONS
APPLICATION_CONTRACTS = frozenset(f"event-manager.{op}.v1" for op in APPLICATION_OPERATIONS)
ERRORS = (ValueError, PermissionError, ManagementConflictError, SkillManagementError)


def supports_applications(interaction):
    runtime = getattr(getattr(interaction, "client", None), "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and callable(getattr(registry, "contains", None))
        and callable(getattr(registry, "get", None)) and registry.contains("event-manager") and
        APPLICATION_CONTRACTS <= {contract.id for contract in registry.get("event-manager").manifest.management_apis.exposes})


def editor_policy(described):
    """Render only the reviewed Discord modal-compatible descriptor."""
    policy = described.get("participationPolicy")
    if not isinstance(policy, dict):
        return None
    if (policy.get("default") != "direct_join" or policy.get("maxQuestions") != 5
            or policy.get("maxQuestionLength") != 45 or policy.get("maxAnswerLength") != 500
            or policy.get("privateInvitationRequired") is not True):
        return None
    modes = policy.get("modes")
    if not isinstance(modes, list) or not any(isinstance(mode, dict) and
            mode.get("value") == "application_required" and mode.get("eventKinds") == ["once"]
            and mode.get("nativeOnly") is True for mode in modes):
        return None
    return policy


async def api(interaction, operation, payload):
    from cogs.event_manager import call
    return await call(interaction, operation, payload)


def status_text(application):
    return {"pending": "Pending host review", "accepted": "Accepted", "declined": "Declined",
            "withdrawn": "Withdrawn"}.get(application["status"], "Unavailable")


def details_embed(title, questions, answers, *, description=None):
    embed = discord.Embed(title=safe(title, 200), description=description)
    for question in questions[:5]:
        # A reviewed 500-character answer fits even when every character is
        # escaped. Do not put answers in logs, public content or component IDs.
        embed.add_field(name=safe(question["label"], 100) + (" (required)" if question["required"] else " (optional)"),
                        value=safe(answers.get(question["id"]) or "No answer", 1024), inline=False)
    return embed


class PrivateApplicationView(EventView):
    def __init__(self, cog, interaction):
        super().__init__(cog, interaction)
        self.busy = False

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        if self.is_finished() or self.busy:
            await interaction.response.send_message("This application panel is no longer active. Reopen it from My Events.", ephemeral=True)
            return False
        return True

    async def fail(self, interaction, error):
        response = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await response(safe(error, 300), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def on_error(self, interaction, error, item):
        # Unexpected external errors may contain private payload details.
        # Log only the class, never the exception text/trace or answers.
        logging.getLogger(__name__).warning("Application interaction failed guild=%s error=%s",
            self.guild_id, type(error).__name__)
        response = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await response("Application action could not be completed. Reopen My Events to check the saved status.",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class AnswerModal(discord.ui.Modal):
    def __init__(self, view):
        super().__init__(title="Event Application")
        self.view = view
        self.inputs = []
        for question in view.questions:
            control = discord.ui.TextInput(label=question["label"], required=question["required"],
                default=view.answers.get(question["id"], ""), max_length=500, style=discord.TextStyle.paragraph)
            self.inputs.append((question["id"], control))
            self.add_item(control)

    async def on_submit(self, interaction):
        if not await self.view.interaction_check(interaction):
            return
        self.view.answers = {key: str(control) for key, control in self.inputs if str(control).strip()}
        self.view.reviewed = None
        self.view.confirm.disabled = True
        await interaction.response.edit_message(content=self.view.content(), embed=self.view.embed(), view=self.view,
            allowed_mentions=discord.AllowedMentions.none())

    async def on_error(self, interaction, error):
        await self.view.on_error(interaction, error, None)


class ApplicationDraft(PrivateApplicationView):
    def __init__(self, cog, interaction, preview):
        super().__init__(cog, interaction)
        self.event_id, self.name = preview["eventId"], preview["name"]
        self.event_revision, self.questions = preview["eventRevision"], preview["questions"]
        self.answers, self.reviewed = {}, None
        self.request_id = secrets.token_hex(16)
        self.fill.disabled = not self.questions
        self.confirm.disabled = True

    def content(self):
        return ("# Event Application\nYour answers are visible only to you and the current event host. "
                "Do not include sensitive personal information. Nothing is submitted until Confirm.")

    def embed(self):
        return details_embed(self.name, self.questions, self.answers,
            description=("Reviewed. Confirm to submit." if self.reviewed is not None
                         else "Answer the questions, then preview." if self.questions
                         else "No questions required. Preview before confirming."))

    @discord.ui.button(label="Answer Questions", row=0)
    async def fill(self, interaction, button):
        if await self.interaction_check(interaction) and self.questions:
            await interaction.response.send_modal(AnswerModal(self))

    @discord.ui.button(label="Preview", row=0)
    async def preview(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        self.reviewed = None
        self.confirm.disabled = True
        await interaction.response.defer(ephemeral=True)
        try:
            result = await api(interaction, "application-preview", {"eventId": self.event_id, "answers": dict(self.answers)})
            if result["eventRevision"] != self.event_revision or result["questions"] != self.questions:
                raise ManagementConflictError("The event changed. Reopen the application and review the current questions.")
            self.answers = dict(result["answers"])
            self.reviewed = dict(self.answers)
            self.confirm.disabled = False
            await interaction.edit_original_response(content=self.content(), embed=self.embed(), view=self,
                allowed_mentions=discord.AllowedMentions.none())
        except ERRORS as error:
            await self.fail(interaction, error)
        finally:
            self.busy = False

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success, row=1)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.reviewed is None or self.reviewed != self.answers:
            return await interaction.response.send_message("Preview your current answers before confirming.", ephemeral=True)
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            result = await api(interaction, "application-submit", {"eventId": self.event_id,
                "eventRevision": self.event_revision, "requestId": self.request_id, "answers": dict(self.reviewed)})
            self.stop()
            await interaction.edit_original_response(content=f"Application: {status_text(result)}. Open My Events → Applications to check your status.",
                embed=None, view=None, allowed_mentions=discord.AllowedMentions.none())
        except ERRORS as error:
            await self.fail(interaction, error)
        finally:
            self.busy = False

    @discord.ui.button(label="Cancel", row=1)
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            self.stop()
            await interaction.response.edit_message(content="Application draft discarded.", embed=None, view=None)


async def open_draft(cog, interaction, event_id, *, replace=False):
    preview = await api(interaction, "application-preview", {"eventId": event_id})
    view = ApplicationDraft(cog, interaction, preview)
    send = interaction.edit_original_response if replace else interaction.followup.send
    kwargs = {} if replace else {"ephemeral": True}
    await send(content=view.content(), embed=view.embed(), view=view,
        allowed_mentions=discord.AllowedMentions.none(), **kwargs)


async def open_application(cog, interaction, event_id):
    try:
        application = await api(interaction, "application-get", {"eventId": event_id})
    except ValueError as error:
        if str(error) != "No application found.":
            raise
        return await open_draft(cog, interaction, event_id)
    view = ApplicationStatus(cog, interaction, application)
    await interaction.followup.send(content=view.content(), embed=view.embed(), view=view,
        ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class ApplicationStatus(PrivateApplicationView):
    def __init__(self, cog, interaction, application, name="Event Application"):
        super().__init__(cog, interaction)
        self.application, self.name = application, name
        self.withdraw.disabled = application["status"] != "pending"
        self.reapply.disabled = application["status"] not in ("accepted", "withdrawn")

    def content(self):
        return f"# {safe(self.name, 100)}\n**Status:** {status_text(self.application)}"

    def embed(self):
        return details_embed("Your submitted answers", self.application.get("questions", []),
            self.application.get("answers", {})) if self.application.get("questions") else None

    @discord.ui.button(label="Withdraw Application", style=discord.ButtonStyle.danger)
    async def withdraw(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        view = ConfirmWithdrawal(self.cog, interaction, self.application)
        await interaction.response.edit_message(content="Withdraw this pending application?", embed=None, view=view)
        self.stop()

    @discord.ui.button(label="Apply Again")
    async def reapply(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            await open_draft(self.cog, interaction, self.application["eventId"], replace=True)
            self.stop()
        except ERRORS as error:
            await self.fail(interaction, error)
        finally:
            self.busy = False

    @discord.ui.button(label="My Events")
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            self.stop()
            await interaction.response.defer(ephemeral=True)
            await self.cog.navigate(interaction, "manage", ignore_channel=True)


class ConfirmWithdrawal(PrivateApplicationView):
    def __init__(self, cog, interaction, application):
        super().__init__(cog, interaction)
        self.application = application

    @discord.ui.button(label="Confirm Withdrawal", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            result = await api(interaction, "application-withdraw", {"eventId": self.application["eventId"],
                "revision": self.application["revision"]})
            self.stop()
            await interaction.edit_original_response(content=f"Application: {status_text(result)}.", view=None)
        except ERRORS as error:
            await self.fail(interaction, error)
        finally:
            self.busy = False

    @discord.ui.button(label="Keep Application")
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            self.stop()
            await interaction.response.edit_message(content="No changes saved.", view=None)


class MyApplicationsEntry(PrivateApplicationView):
    @discord.ui.button(label="Applications")
    async def applications(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer(ephemeral=True)
            await show_mine(self.cog, interaction)


class MyApplications(PrivateApplicationView):
    def __init__(self, cog, interaction, rows):
        super().__init__(cog, interaction)
        self.rows, self.page = rows, 0
        self.rebuild()

    def content(self):
        return f"# My Applications\nChoose an application · Page {self.page + 1}" if self.rows else "# My Applications\nNo applications yet."

    def rebuild(self):
        for item in tuple(self.children):
            if isinstance(item, discord.ui.Select):
                self.remove_item(item)
        rows = self.rows[self.page * 25:(self.page + 1) * 25]
        if rows:
            select = discord.ui.Select(placeholder="Choose an application", row=0,
                options=[discord.SelectOption(label=row["name"][:100], value=str(i), description=status_text(row))
                         for i, row in enumerate(rows)])

            async def choose(interaction):
                if not await self.interaction_check(interaction):
                    return
                await interaction.response.defer(ephemeral=True)
                row = rows[int(select.values[0])]
                try:
                    result = await api(interaction, "application-get", {"eventId": row["eventId"]})
                    view = ApplicationStatus(self.cog, interaction, result, row["name"])
                    await interaction.edit_original_response(content=view.content(), embed=view.embed(), view=view,
                        allowed_mentions=discord.AllowedMentions.none())
                    self.stop()
                except ERRORS as error:
                    await self.fail(interaction, error)

            select.callback = choose
            self.add_item(select)
        self.more.disabled = len(self.rows) <= 25

    @discord.ui.button(label="More Applications", row=1)
    async def more(self, interaction, button):
        if await self.interaction_check(interaction):
            self.page = (self.page + 1) % max(1, (len(self.rows) + 24) // 25)
            self.rebuild()
            await interaction.response.edit_message(content=self.content(), view=self)

    @discord.ui.button(label="My Events", row=1)
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            self.stop()
            await interaction.response.defer(ephemeral=True)
            await self.cog.navigate(interaction, "manage", ignore_channel=True)


async def show_mine(cog, interaction):
    rows = (await api(interaction, "application-mine", {}))["applications"]
    view = MyApplications(cog, interaction, rows)
    await interaction.followup.send(content=view.content(), view=view, ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none())


class ReviewApplications(PrivateApplicationView):
    """Owner-only paged review; fetch fresh state before displaying any answers."""

    def __init__(self, cog, interaction, event_id, listing):
        super().__init__(cog, interaction)
        self.event_id, self.listing = event_id, listing
        self.cursors = [""]
        self.selected = None
        self.decision = None
        self.rebuild(interaction.guild)

    def content(self):
        count = self.listing["members"]
        maximum = self.listing["capacity"]
        lines = ["# Manage Applications", f"{count}/{maximum} registered · Page {len(self.cursors)}"]
        if not self.listing["applications"]:
            lines.append("No applications on this page.")
        if self.selected:
            lines.append(f"**Status:** {status_text(self.selected)}")
            if self.decision is not None:
                lines.append("Confirm accepting this applicant into the event." if self.decision else "Confirm declining this application.")
            elif self.selected["status"] in ("accepted", "declined"):
                lines.append("Private notice: " + self.selected.get("notificationState", "unconfirmed").title())
        else:
            lines.append("Choose an applicant to review.")
        return "\n".join(lines)

    def embed(self, guild):
        if not self.selected:
            return None
        member = guild.get_member(int(self.selected["memberId"]))
        name = member.display_name if member else "Server member"
        return details_embed(name, self.selected.get("questions", []), self.selected.get("answers", {}))

    async def current(self, interaction):
        return await api(interaction, "application-list", {"eventId": self.event_id,
            "after": self.cursors[-1], "limit": 25})

    def verify_selected(self, listing):
        if not self.selected:
            raise ValueError("Choose an applicant first.")
        selected = next((row for row in listing["applications"] if row["memberId"] == self.selected["memberId"]), None)
        if (selected is None or selected["revision"] != self.selected["revision"]
                or selected["status"] != self.selected["status"]
                or listing["eventRevision"] != self.listing["eventRevision"]):
            raise ManagementConflictError("Application or event changed. Refresh applications.")
        return selected

    def rebuild(self, guild):
        self.clear_items()
        rows = self.listing["applications"]
        if rows:
            options = []
            for index, row in enumerate(rows):
                member = guild.get_member(int(row["memberId"]))
                name = member.display_name if member else "Server member"
                options.append(discord.SelectOption(label=f"{index + 1}. {name}"[:100], value=str(index),
                    description=status_text(row), default=bool(self.selected and self.selected["memberId"] == row["memberId"])))
            select = discord.ui.Select(placeholder="Choose an applicant", row=0, options=options)

            async def choose(interaction):
                if not await self.interaction_check(interaction):
                    return
                self.busy = True
                await interaction.response.defer(ephemeral=True)
                try:
                    member_id = rows[int(select.values[0])]["memberId"]
                    self.listing = await self.current(interaction)
                    self.selected = next((row for row in self.listing["applications"] if row["memberId"] == member_id), None)
                    self.decision = None
                    await self.render(interaction)
                except ERRORS as error:
                    await self.clear_private(interaction, error)
                finally:
                    self.busy = False

            select.callback = choose
            self.add_item(select)

        def button(label, row, callback, *, disabled=False, style=discord.ButtonStyle.secondary):
            item = discord.ui.Button(label=label, row=row, disabled=disabled, style=style)
            item.callback = callback
            self.add_item(item)

        async def previous(interaction):
            await self.turn(interaction, -1)

        async def next_page(interaction):
            await self.turn(interaction, 1)

        async def refresh(interaction):
            await self.turn(interaction, 0)

        button("Previous", 1, previous, disabled=len(self.cursors) == 1)
        button("Next", 1, next_page, disabled=self.listing.get("nextCursor") is None)
        button("Refresh", 1, refresh)
        if self.decision is not None:
            button("Confirm Accept" if self.decision else "Confirm Decline", 2, self.confirm,
                   style=discord.ButtonStyle.success if self.decision else discord.ButtonStyle.danger)
            button("Cancel", 2, self.cancel_decision)
        elif self.selected and self.selected["status"] == "pending":
            async def accept(interaction):
                await self.prepare(interaction, True)

            async def decline(interaction):
                await self.prepare(interaction, False)

            button("Accept", 2, accept, disabled=self.listing["members"] >= self.listing["capacity"],
                   style=discord.ButtonStyle.success)
            button("Decline", 2, decline, style=discord.ButtonStyle.danger)
        elif self.selected and self.selected.get("notificationState") == "pending":
            button("Send Private Notice", 2, self.send_notice)

        async def back(interaction):
            if await self.interaction_check(interaction):
                self.stop()
                await interaction.response.edit_message(content="Application review closed.", embed=None, view=None)
        button("Close", 3, back)

    async def render(self, interaction):
        self.rebuild(interaction.guild)
        await interaction.edit_original_response(content=self.content(), embed=self.embed(interaction.guild), view=self,
            allowed_mentions=discord.AllowedMentions.none())

    async def clear_private(self, interaction, error):
        # Do not keep a cached private answer visible after authorization or
        # revision failure. Reopening performs a new owner-authorized read.
        self.selected = None
        self.stop()
        await interaction.edit_original_response(content=safe(error, 300), embed=None, view=None,
            allowed_mentions=discord.AllowedMentions.none())

    async def turn(self, interaction, delta):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            if delta < 0 and len(self.cursors) > 1:
                self.cursors.pop()
            elif delta > 0 and self.listing.get("nextCursor") is not None:
                self.cursors.append(self.listing["nextCursor"])
            self.listing = await self.current(interaction)
            self.selected, self.decision = None, None
            await self.render(interaction)
        except ERRORS as error:
            await self.clear_private(interaction, error)
        finally:
            self.busy = False

    async def prepare(self, interaction, accept):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            listing = await self.current(interaction)
            self.selected = self.verify_selected(listing)
            if self.selected["status"] != "pending":
                raise ValueError("This application is no longer pending.")
            self.listing, self.decision = listing, accept
            await self.render(interaction)
        except ERRORS as error:
            await self.clear_private(interaction, error)
        finally:
            self.busy = False

    async def cancel_decision(self, interaction):
        await self.turn(interaction, 0)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction) or self.decision is None:
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            listing = await self.current(interaction)
            selected = self.verify_selected(listing)
            result = await api(interaction, "application-review", {"eventId": self.event_id,
                "memberId": selected["memberId"], "revision": selected["revision"],
                "eventRevision": listing["eventRevision"], "accept": self.decision})
        except ERRORS as error:
            await self.clear_private(interaction, error)
            return
        finally:
            self.busy = False
        # Decision is already committed. No external effect may roll it back.
        self.stop()
        try:
            await interaction.edit_original_response(content=f"Application: {status_text(result)}. Decision saved.", embed=None, view=None)
        finally:
            # Even a failed UI response must not suppress resource recovery.
            try:
                if result.get("synchronizationPending"):
                    await self.cog.finish(interaction, self.event_id, "Membership saved.", after_member_change=True)
            finally:
                await self.notice(interaction, result)

    async def notice(self, interaction, result):
        from cogs.event_manager import deliver_application_notice
        try:
            state = await deliver_application_notice(interaction, self.event_id, result["memberId"], result["revision"])
        except Exception:
            state = "unconfirmed"
        await interaction.followup.send(f"Private notification: {state}. Application status remains available in My Events.",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def on_error(self, interaction, error, item):
        self.selected = None
        self.stop()
        try:
            if interaction.response.is_done():
                await interaction.edit_original_response(content="Reopen Manage Applications to check the saved status.",
                    embed=None, view=None, allowed_mentions=discord.AllowedMentions.none())
            else:
                await interaction.response.edit_message(content="Reopen Manage Applications to check the saved status.",
                    embed=None, view=None, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass
        logging.getLogger(__name__).warning("Application review failed guild=%s error=%s", self.guild_id, type(error).__name__)

    async def send_notice(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.busy = True
        await interaction.response.defer(ephemeral=True)
        try:
            listing = await self.current(interaction)
            selected = self.verify_selected(listing)
            if selected.get("notificationState") != "pending":
                raise ValueError("This notification is no longer pending.")
            self.stop()
            await interaction.edit_original_response(content="Decision retained.", embed=None, view=None)
            await self.notice(interaction, selected)
        except ERRORS as error:
            await self.clear_private(interaction, error)
        finally:
            self.busy = False


async def show_review(cog, interaction, event_id):
    listing = await api(interaction, "application-list", {"eventId": event_id, "limit": 25})
    view = ReviewApplications(cog, interaction, event_id, listing)
    await interaction.followup.send(content=view.content(), view=view, ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none())
