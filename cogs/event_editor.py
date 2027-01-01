"""Established Discord event builder, backed exclusively by public Skill APIs.

Only transient drafts and presentation live here. Reuse the V1 builder controls,
never its persistence, recurrence engine, channel creation or lifecycle handlers.
"""
from __future__ import annotations

import asyncio
import copy
import json
import secrets
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord

from cogs.lfg import (BuilderDateSelect, BuilderTimeSelect, BuilderPlayersSelect,
    BuilderRecurrenceSelect, EventTitleModal, WeekdayToggle)


async def api(interaction, operation, payload):
    from cogs.event_manager import call
    return await call(interaction, operation, payload)


def safe(value, limit=200):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


def selected_ids(value):
    # Presentation only. Validation and membership policy remain in the Skill.
    return set(value.split(",")) - {""} if isinstance(value, str) else set(map(str, value))


class GuardedControl:
    """Keep reused callbacks behind the current editor's authorization check."""
    async def callback(self, interaction):
        if await self.builder.interaction_check(interaction):
            await super().callback(interaction)


class DateSelect(GuardedControl, BuilderDateSelect):
    pass


class TimeSelect(GuardedControl, BuilderTimeSelect):
    pass


class PlayersSelect(GuardedControl, BuilderPlayersSelect):
    pass


class RecurrenceSelect(BuilderRecurrenceSelect):
    def __init__(self, builder):
        super().__init__(builder)
        if builder.recurrence_mode == "recurring":
            self.placeholder = "Recurring Event · Edit weekdays"
            for option in self.options:
                option.default = False

    async def callback(self, interaction):
        if not await self.builder.interaction_check(interaction):
            return
        if self.values[0] == "once":
            self.builder.draft.update(kind="once", weekdays=[])
            if self.builder.draft.get("lastDate"):
                self.builder.draft["lastDate"] = ""
            self.builder.rebuild()
            return await interaction.response.edit_message(content=self.builder.content(), view=self.builder)
        page = WeekdayView(self.builder)
        await interaction.response.edit_message(content=page.content(), view=page)


def long_date(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return safe(value)
    return f"{day.day} {day:%B %Y}"


class LastDateModal(discord.ui.Modal, title="Last Date"):
    """Optional end of a recurring event (Event Manager 0.1.17, #152)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.value = discord.ui.TextInput(label="Last date (YYYY-MM-DD, empty = no end)", required=False,
            max_length=10, default=page.last_date, placeholder="e.g. 2027-01-31")
        self.add_item(self.value)

    async def on_submit(self, interaction):
        if not await self.page.interaction_check(interaction):
            return
        value = str(self.value).strip()
        if value:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError()
            except ValueError:
                return await interaction.response.send_message("Use YYYY-MM-DD, e.g. 2027-01-31.", ephemeral=True)
            if value < (self.page.builder.date or ""):
                return await interaction.response.send_message(
                    f"The last date cannot be before the first date ({long_date(self.page.builder.date)}).", ephemeral=True)
        self.page.last_date = value
        await interaction.response.edit_message(content=self.page.content(), view=self.page)


class WeekdayView(discord.ui.View):
    def __init__(self, builder):
        super().__init__(timeout=900)
        self.builder = builder
        self.original = dict(builder.draft)
        self.selected = {int(day) for day in builder.draft.get("weekdays", []) or builder.recurring_days}
        self.last_date = builder.draft.get("lastDate") or ""
        self.can_end = not builder.legacy_schedule and any(f.config_path == "lastDate" for f in builder.fields)
        self.rebuild()

    def rebuild(self):
        self.clear_items()
        for day in range(7):
            self.add_item(WeekdayToggle(self, day))
        self.add_item(self.apply_days)
        if self.can_end:
            self.add_item(self.edit_last_date)
        self.add_item(self.back)

    def content(self):
        names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        days = ", ".join(names[day] for day in sorted(self.selected)) or "Choose at least one weekday"
        retention = ("An imported schedule and its end condition are retained until you explicitly confirm replacement through the administrator migration command."
            if self.builder.legacy_schedule else f"Ends after {long_date(self.last_date)}." if self.last_date
            else "Repeats until you edit, pause or delete it.")
        return (f"# Recurring Event\n\nSelect each weekday independently.\n\n**Every:** {days}\n"
            f"**Time:** {self.builder._display_time()} · {safe(self.builder.timezone_name)}\n\n"
            f"{retention} Nothing has been saved yet.")

    async def interaction_check(self, interaction):
        # Cancel always leads back to the draft, also when it changed in the meantime.
        leaving = (getattr(interaction, "data", None) or {}).get("custom_id") == self.back.custom_id
        if self.is_finished() or (self.builder.draft != self.original and not leaving):
            await interaction.response.send_message("Reopen weekday settings from your current event draft.", ephemeral=True)
            return False
        return await self.builder.interaction_check(interaction)

    @discord.ui.button(label="Apply", style=discord.ButtonStyle.success, row=2)
    async def apply_days(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if not self.selected:
            return await interaction.response.send_message("Choose at least one weekday.", ephemeral=True)
        builder, days = self.builder, self.builder.recurring_days
        builder.recurring_days = sorted(self.selected)
        builder.draft.update(kind="recurring", weekdays=builder.recurring_days)
        if self.can_end and self.last_date != (self.original.get("lastDate") or ""):
            builder.draft["lastDate"] = self.last_date
        builder.rebuild()
        try:
            await interaction.response.edit_message(content=builder.content(), view=builder)
        except discord.HTTPException:
            # Discord did not take the answer (too late): this page is still shown, so keep it usable.
            builder.recurring_days = days
            builder.draft.clear()
            builder.draft.update(self.original)
            builder.rebuild()
            raise
        self.stop()

    @discord.ui.button(label="Last Date", emoji="🏁", style=discord.ButtonStyle.secondary, row=2)
    async def edit_last_date(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.send_modal(LastDateModal(self))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, row=2)
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.edit_message(content=self.builder.content(), view=self.builder)
            self.stop()


class DetailsModal(EventTitleModal):
    """Extend the familiar Title modal instead of inventing another primary flow."""
    def __init__(self, builder):
        super().__init__(builder)
        self.title_input.max_length = 100
        self.title_input.default = builder.title
        self.game = discord.ui.TextInput(label="Game", default=builder.draft.get("game", ""), required=False, max_length=100,
            placeholder="e.g. Valorant: a library game also shows the card in its channel")
        self.description = discord.ui.TextInput(label="Description", default=builder.draft.get("description", ""),
            required=False, max_length=4000, style=discord.TextStyle.paragraph)
        self.add_item(self.game)
        self.add_item(self.description)
        from services.event_voice_place import VOICE_TYPES
        place = getattr(builder, "voice_place", None)
        self.voice_select = discord.ui.ChannelSelect(channel_types=list(VOICE_TYPES), min_values=0, max_values=1,
            required=False, placeholder="Temporary event voice (default)",
            default_values=[discord.SelectDefaultValue(id=place, type=discord.SelectDefaultValueType.channel)] if place else [])
        self.voice_place = discord.ui.Label(text="Voice channel (optional)", component=self.voice_select,
            description="Pick an existing voice channel, e.g. Chill Lounge. Empty = temporary event voice.")
        self.add_item(self.voice_place)
        # Owner wish 2026-12-20: name co-hosts (e.g. a Meet & Greet with two hosts) on card and announcement.
        hosts = list(getattr(builder, "cohosts", None) or ())
        self.cohost_select = discord.ui.UserSelect(min_values=0, max_values=3, required=False,
            placeholder="Only the organizer",
            default_values=[discord.SelectDefaultValue(id=h, type=discord.SelectDefaultValueType.user) for h in hosts])
        self.cohosts = discord.ui.Label(text="Co-hosts (optional)", component=self.cohost_select,
            description="Shown with the organizer on the card and in Announce Event. No extra rights.")
        self.add_item(self.cohosts)

    async def on_submit(self, interaction):
        if not await self.builder.interaction_check(interaction):
            return
        if not str(self.title_input).strip():
            return await interaction.response.send_message("Please enter an event title.", ephemeral=True)
        self.builder.draft.update(name=str(self.title_input).strip(), game=str(self.game), description=str(self.description))
        chosen = list(getattr(self.voice_select, "values", None) or ())
        self.builder.voice_place = chosen[0].id if chosen else None
        self.builder.cohosts = [user.id for user in (getattr(self.cohost_select, "values", None) or ()) if not getattr(user, "bot", False)]
        from services.event_game_link import match_game
        game = match_game(str(self.game)) if str(self.game).strip() else None
        self.builder.game_role = int(game["role_id"]) if game else None
        if game:
            self.builder.draft["game"] = game["name"][:100]
        self.builder.rebuild()
        await interaction.response.edit_message(content=self.builder.content(), view=self.builder)


class SettingModal(discord.ui.Modal):
    def __init__(self, page, field):
        super().__init__(title=page.label(field)[:45])
        self.page, self.field = page, field
        self.value = discord.ui.TextInput(label=page.label(field)[:45], default=str(page.draft.get(field.config_path, "")),
            required=field.required, max_length=4000 if field.type == "long_text" else 100,
            style=discord.TextStyle.paragraph if field.type == "long_text" else discord.TextStyle.short)
        self.add_item(self.value)

    async def on_submit(self, interaction):
        if not await self.page.interaction_check(interaction):
            return
        try:
            value = int(str(self.value)) if self.field.type == "integer" else str(self.value)
        except ValueError:
            return await interaction.response.send_message("Enter a whole number.", ephemeral=True)
        try:
            if self.field.config_path == "startDate" and date.fromisoformat(value).isoformat() != value:
                raise ValueError()
            if self.field.config_path == "localTime":
                wall = time.fromisoformat(value)
                if len(value) != 5 or wall.tzinfo or wall.second or wall.microsecond:
                    raise ValueError()
            if self.field.config_path == "timezone":
                ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            return await interaction.response.send_message("Use YYYY-MM-DD for dates, HH:MM for time, and an IANA timezone such as Europe/Berlin.", ephemeral=True)
        self.page.draft[self.field.config_path] = value
        await interaction.response.edit_message(content=self.page.content(), view=self.page)


class DraftPage(discord.ui.View):
    """A submenu edits its own copy until Apply is selected."""

    def __init__(self, builder):
        super().__init__(timeout=900)
        self.builder = builder
        self.original = copy.deepcopy(builder.draft)
        self.draft = copy.deepcopy(builder.draft)

    async def interaction_check(self, interaction):
        if self.is_finished() or self.builder.draft != self.original:
            await interaction.response.send_message("This panel is out of date. Reopen it from your event.", ephemeral=True)
            return False
        return await self.builder.interaction_check(interaction)

    async def finish(self, interaction, *, apply):
        if not await self.interaction_check(interaction):
            return
        if apply:
            if self.builder.official_policy and not self.builder.event_id and "official" not in self.draft:
                self.builder.draft.pop("official", None)
            self.builder.draft.update(self.draft)
            self.builder.rebuild()
        await interaction.response.edit_message(content=self.builder.content(), view=self.builder)
        self.stop()

    @discord.ui.button(label="Apply", style=discord.ButtonStyle.success, row=4)
    async def apply(self, interaction, button):
        await self.finish(interaction, apply=True)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, row=4)
    async def cancel(self, interaction, button):
        await self.finish(interaction, apply=False)


class SettingsView(DraftPage):
    LABELS = {
        "description": "Description", "chatEnabled": "Event chat", "voiceEnabled": "Temporary voice channel",
        "durationMinutes": "Duration in minutes", "startDate": "Exact date", "localTime": "Exact time",
        "maxPlayers": "Custom player limit", "timezone": "Time zone", "voiceLeadMinutes": "Custom reminder lead time",
        "voiceOpenLeadMinutes": "Voice channel opening lead time",
    }

    def __init__(self, builder):
        super().__init__(builder)
        fields = [field for field in builder.fields if field.config_path in self.LABELS]
        if builder.official_policy and not builder.event_id:
            official_button = discord.ui.Button(label=self.official_label(), row=1, style=discord.ButtonStyle.secondary)

            async def toggle_official(interaction):
                if not await self.interaction_check(interaction):
                    return
                if self.draft.get("official") is True:
                    self.draft.pop("official", None)
                else:
                    self.draft["official"] = True
                official_button.label = self.official_label()
                await interaction.response.edit_message(content=self.content(), view=self)

            official_button.callback = toggle_official
            self.add_item(official_button)
        if builder.participation_policy:
            button = discord.ui.Button(label="Participation", row=1, style=discord.ButtonStyle.secondary)

            async def participation(interaction):
                if await self.interaction_check(interaction):
                    page = ParticipationView(self)
                    await interaction.response.edit_message(content=page.content(), view=page)

            button.callback = participation
            self.add_item(button)
        if not fields:
            return
        select = discord.ui.Select(placeholder="Choose an advanced setting", row=0,
            options=[discord.SelectOption(label=self.label(field), value=str(index)) for index, field in enumerate(fields)])

        async def choose(interaction):
            if not await self.interaction_check(interaction):
                return
            field = fields[int(select.values[0])]
            if field.type == "boolean":
                self.draft[field.config_path] = not self.draft.get(field.config_path, field.config_path == "chatEnabled")
                await interaction.response.edit_message(content=self.content(), view=self)
            else:
                await interaction.response.send_modal(SettingModal(self, field))

        select.callback = choose
        self.add_item(select)

    def official_label(self):
        return "Type: Official Event" if self.draft.get("official") is True else "Type: Member Event"

    def label(self, field):
        return self.LABELS[field.config_path]

    def content(self):
        draft = self.draft
        chat = "On" if draft.get("chatEnabled", True) else "Off (existing chat becomes read-only)"
        voice = "On" if draft.get("voiceEnabled") else "Off"
        return (f"# Advanced Settings\n\n**Event chat:** {chat}\n**Temporary voice channel:** {voice}\n"
                f"**Duration:** {draft.get('durationMinutes', 120)} minutes\n"
                f"**Description:** {safe(draft.get('description') or 'None', 350)}\n"
                f"**Schedule:** {draft.get('startDate', '—')} at {draft.get('localTime', '—')} "
                f"({safe(draft.get('timezone', 'UTC'))})\n**Player limit:** {draft.get('maxPlayers', 5)}\n"
                + (f"**Event type:** {'🏆 Official Event' if draft.get('official') is True else 'Member Event'}\n"
                   if self.builder.official_policy or draft.get("official") is True else "")
                + (f"**Participation:** {participation_label(draft)}\n" if self.builder.participation_policy else "")
                + "\nApply updates this draft. Preview and save the event to publish your changes.")


def participation_label(draft):
    return "Application Required" if draft.get("participationMode") == "application_required" else "Direct Join"


class ParticipationQuestionsModal(discord.ui.Modal):
    """Edit the existing draft only; leading * marks a required question."""

    def __init__(self, page):
        super().__init__(title="Application Questions")
        self.page = page
        self.inputs = []
        current = page.questions
        for index in range(page.policy["maxQuestions"]):
            question = current[index] if index < len(current) else None
            value = (("*" if question["required"] else "") + question["label"]) if question else ""
            control = discord.ui.TextInput(label=f"Question {index + 1} (* = required)",
                default=value, required=False, max_length=page.policy["maxQuestionLength"] + 1)
            self.inputs.append(control)
            self.add_item(control)

    async def on_submit(self, interaction):
        if not await self.page.interaction_check(interaction):
            return
        questions = []
        for index, control in enumerate(self.inputs):
            value = str(control).strip()
            if not value:
                continue
            required = value.startswith("*")
            label = (value[1:] if required else value).strip()
            if not label or len(label) > self.page.policy["maxQuestionLength"]:
                return await interaction.response.send_message("Enter a short question after the optional *.", ephemeral=True)
            existing = self.page.questions[index] if index < len(self.page.questions) else None
            questions.append({"id": existing["id"] if existing else secrets.token_hex(8),
                              "label": label, "required": required})
        self.page.questions = questions
        await interaction.response.edit_message(content=self.page.content(), view=self.page,
            allowed_mentions=discord.AllowedMentions.none())


class ParticipationView(discord.ui.View):
    """A nested settings page, not another event creator."""

    def __init__(self, settings):
        super().__init__(timeout=900)
        self.settings = settings
        self.policy = settings.builder.participation_policy
        self.original = copy.deepcopy(settings.draft)
        self.mode = self.original.get("participationMode", "direct_join")
        self.questions = copy.deepcopy(self.original.get("applicationQuestions", []))
        self.eligible = settings.builder.application_native and self.original.get("kind") == "once"
        self.refresh_controls()

    def refresh_controls(self):
        self.direct.style = discord.ButtonStyle.primary if self.mode == "direct_join" else discord.ButtonStyle.secondary
        self.required.style = discord.ButtonStyle.primary if self.mode == "application_required" else discord.ButtonStyle.secondary
        self.required.disabled = not self.eligible
        self.edit_questions.disabled = self.mode != "application_required" or not self.eligible
        self.apply.disabled = self.mode == "application_required" and not self.eligible

    async def interaction_check(self, interaction):
        if self.is_finished() or self.settings.draft != self.original:
            await interaction.response.send_message("Reopen Participation from Advanced Settings.", ephemeral=True)
            return False
        return await self.settings.interaction_check(interaction)

    def content(self):
        lines = ["# Participation", "", f"**Mode:** {participation_label({'participationMode': self.mode})}",
                 "Direct Join: eligible players can join immediately.",
                 "Application Required: the host reviews applications before admission."]
        if not self.eligible:
            lines.append("Applications are available only for native one-time events.")
        if self.mode == "application_required":
            lines.append("**Questions**")
            lines.extend(f"{i + 1}. {safe(q['label'], 90)} ({'Required' if q['required'] else 'Optional'})"
                         for i, q in enumerate(self.questions))
            if not self.questions:
                lines.append("No questions — players still apply for approval.")
            lines.append("Use * at the start of a question to make the answer required. Leave a field blank to remove it.")
        lines.append("Apply updates Advanced Settings only. Preview and save the original event to publish.")
        return "\n".join(lines)

    async def select_mode(self, interaction, mode):
        if not await self.interaction_check(interaction):
            return
        if mode == "application_required" and not self.eligible:
            return await interaction.response.send_message("Choose a native one-time event first.", ephemeral=True)
        self.mode = mode
        self.refresh_controls()
        await interaction.response.edit_message(content=self.content(), view=self,
            allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Direct Join", row=0)
    async def direct(self, interaction, button):
        await self.select_mode(interaction, "direct_join")

    @discord.ui.button(label="Application Required", row=0)
    async def required(self, interaction, button):
        await self.select_mode(interaction, "application_required")

    @discord.ui.button(label="Edit Questions", row=1)
    async def edit_questions(self, interaction, button):
        if await self.interaction_check(interaction) and self.mode == "application_required" and self.eligible:
            await interaction.response.send_modal(ParticipationQuestionsModal(self))

    @discord.ui.button(label="Apply", style=discord.ButtonStyle.success, row=2)
    async def apply(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if self.mode == "application_required" and not self.eligible:
            return await interaction.response.send_message("Choose Direct Join for this event.", ephemeral=True)
        self.settings.draft.update(participationMode=self.mode,
            applicationQuestions=copy.deepcopy(self.questions) if self.mode == "application_required" else [])
        await interaction.response.edit_message(content=self.settings.content(), view=self.settings,
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Back", row=2)
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.edit_message(content=self.settings.content(), view=self.settings)
            self.stop()


class ParticipantSelect(discord.ui.UserSelect):
    def __init__(self, page, remove):
        label = ("Choose players or invitees to remove" if remove else
                 "Choose players to add" if page.direct() else "Choose players to invite")
        super().__init__(placeholder=label, min_values=1, max_values=25, row=0)
        self.page, self.remove = page, remove

    async def callback(self, interaction):
        if not await self.page.interaction_check(interaction):
            return
        draft = self.page.draft
        chosen = {str(member.id) for member in self.values if not member.bot}
        if self.remove:
            if self.page.builder.owner_id in chosen:
                return await interaction.response.send_message("The host cannot be removed. They can leave an individual session.", ephemeral=True)
            for field in ("members", "invited"):
                draft[field] = ",".join(sorted(selected_ids(draft.get(field, "")) - chosen))
        elif self.page.direct():
            draft["members"] = ",".join(sorted(selected_ids(draft.get("members", "")) | chosen))
            draft["invited"] = ",".join(sorted(selected_ids(draft.get("invited", "")) - chosen))
        else:
            current = selected_ids(draft.get("invited", ""))
            chosen -= selected_ids(draft.get("members", ""))
            draft["invited"] = ",".join(sorted(current | chosen))
        await interaction.response.edit_message(content=self.page.content(), view=self.page, allowed_mentions=discord.AllowedMentions.none())


class ParticipantsView(DraftPage):
    def direct(self):
        """Added players become members at once; application events keep their approval."""
        return self.builder.direct_members and self.draft.get("participationMode") != "application_required"

    def content(self):
        members = selected_ids(self.draft.get("members", "")) | ({self.builder.owner_id} if self.builder.owner_id else set())
        invited = selected_ids(self.draft.get("invited", ""))
        invited -= members
        def names(values):
            return ", ".join(f"<@{ident}>" for ident in sorted(values)[:15]) + (" …" if len(values) > 15 else "") if values else "None"
        host = f"<@{self.builder.owner_id}>" if self.builder.owner_id else "Unassigned"
        roster = f"# Manage Players\n\n**Host:** {host}\n**Event members ({len(members)}/{self.builder.max_players}):** {names(members)}\n"
        if self.direct():
            return (roster + (f"**Pending invitations ({len(invited)}):** {names(invited)}\n" if invited else "")
                    + "\n**Add Player** makes someone an event member right away: they are in every upcoming session, "
                    "see the event chat and get a private message. They can leave at any time. "
                    "Apply updates the draft; saving the event adds them.")
        return (roster +
                f"**Pending invitations ({len(invited)}):** {names(invited)}\n\n"
                + ("Players can apply in /lfg invitations; host approval is required. "
                   if self.draft.get("participationMode") == "application_required" else "Players can accept in /lfg invitations. ")
                + "Invitations do not reserve a slot. Apply updates the draft.")

    async def picker(self, interaction, *, remove):
        if not await self.interaction_check(interaction):
            return
        for child in list(self.children):
            if isinstance(child, ParticipantSelect):
                self.remove_item(child)
        self.add_item(ParticipantSelect(self, remove))
        await interaction.response.edit_message(content=self.content(), view=self, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Add Player", style=discord.ButtonStyle.primary, row=2)
    async def add(self, interaction, button):
        await self.picker(interaction, remove=False)

    @discord.ui.button(label="Remove Player", style=discord.ButtonStyle.secondary, row=2)
    async def remove(self, interaction, button):
        await self.picker(interaction, remove=True)


class EventPreviewView(discord.ui.View):
    def __init__(self, builder):
        super().__init__(timeout=900)
        self.builder = builder
        self.confirm.label = "Save changes" if builder.event_id else "Create Event"
        self.confirm.disabled = builder.reviewed is None

    async def interaction_check(self, interaction):
        return await self.builder.interaction_check(interaction)

    @discord.ui.button(label="Edit", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
    async def edit(self, interaction, button):
        if await self.interaction_check(interaction):
            self.builder.rebuild()
            await interaction.response.edit_message(content=self.builder.content(), view=self.builder)

    @discord.ui.button(label="Create Event", emoji="✅", style=discord.ButtonStyle.success, row=1)
    async def confirm(self, interaction, button):
        await self.builder.save(interaction)

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.danger, row=1)
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            self.builder.submitted = True
            await interaction.response.edit_message(content="Draft discarded.", view=None)
            self.builder.stop()
            self.stop()

    @discord.ui.button(label="Manage Players", style=discord.ButtonStyle.secondary, row=2)
    async def participants(self, interaction, button):
        if await self.interaction_check(interaction):
            view = ParticipantsView(self.builder)
            await interaction.response.edit_message(content=view.content(), view=view)

    @discord.ui.button(label="Advanced Settings", style=discord.ButtonStyle.secondary, row=2)
    async def settings(self, interaction, button):
        if await self.interaction_check(interaction):
            view = SettingsView(self.builder)
            await interaction.response.edit_message(content=view.content(), view=view)

    @discord.ui.button(label="Game & Language", style=discord.ButtonStyle.secondary, row=2)
    async def game(self, interaction, button):
        if await self.interaction_check(interaction):
            view = GameView(self.builder)
            await interaction.response.edit_message(content=view.content(), view=view)


class GameSearchModal(discord.ui.Modal, title="Search Game"):
    query = discord.ui.TextInput(label="Game", placeholder="e.g. Path of Exile. Empty shows all games.",
                                 required=False, max_length=100)

    def __init__(self, page):
        super().__init__()
        self.page = page

    async def on_submit(self, interaction):
        await self.page.search(interaction, str(self.query).strip())


class GameView(DraftPage):
    # Discord allows 25 options: "No game", the general choices and the current game stay on every page.
    PAGE_SIZE = 20

    def __init__(self, builder):
        from database import db
        from services.event_game_link import GENERAL_CHOICES
        super().__init__(builder)
        self.general = GENERAL_CHOICES
        taken = {name.casefold() for name in self.general}
        self.library = sorted((game for game in db.get_all_games(active_only=True)
                               if 0 < len(game["name"]) <= 100 and game["name"].casefold() not in taken),
                              key=lambda game: game["name"].casefold())
        self.found = [game["name"] for game in self.library]
        self.query = ""
        current = self.draft.get("game", "")
        self.page = self.found.index(current) // self.PAGE_SIZE if current in self.found else 0
        self.selector = discord.ui.Select(placeholder="Choose a game")
        self.selector.callback = self.choose_game
        self.show_games()
        self.add_item(self.selector)
        self.languages = builder.languages  # None = never chosen for this event
        self.add_language_select(0, "Main language", "No language")
        self.add_language_select(1, "Second language (optional)", "No second language")

    @property
    def pages(self):
        return max(1, -(-len(self.found) // self.PAGE_SIZE))

    def shown_games(self):
        return self.found[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]

    def show_games(self):
        current = self.draft.get("game", "")
        self.options = list(dict.fromkeys(["", *self.general, current, *self.shown_games()]))
        self.selector.options = [
            discord.SelectOption(label=name or "No game", value=str(index), default=name == current)
            for index, name in enumerate(self.options)]
        self.previous.disabled = self.page == 0
        self.next.disabled = self.page >= self.pages - 1

    async def choose_game(self, interaction):
        if await self.interaction_check(interaction):
            self.draft["game"] = self.options[int(self.selector.values[0])]
            self.show_games()
            await interaction.response.edit_message(content=self.content(), view=self)

    async def turn(self, interaction, step):
        if await self.interaction_check(interaction):
            self.page = min(max(self.page + step, 0), self.pages - 1)
            self.show_games()
            await interaction.response.edit_message(content=self.content(), view=self)

    async def search(self, interaction, query):
        if not await self.interaction_check(interaction):
            return
        from services.event_game_link import search_games
        games = search_games(query, self.library) if query else self.library
        if not games:
            return await interaction.response.send_message(
                f"No game found for **{safe(query)}**. Choose **Other Games**, or type the name in Title & Details.",
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        self.found, self.query, self.page = [game["name"] for game in games], query, 0
        self.show_games()
        await interaction.response.edit_message(content=self.content(), view=self)

    @discord.ui.button(label="Previous Games", style=discord.ButtonStyle.secondary, row=3)
    async def previous(self, interaction, button):
        await self.turn(interaction, -1)

    @discord.ui.button(label="Next Games", style=discord.ButtonStyle.secondary, row=3)
    async def next(self, interaction, button):
        await self.turn(interaction, 1)

    @discord.ui.button(label="Search Game", emoji="🔎", style=discord.ButtonStyle.primary, row=3)
    async def find_game(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.send_modal(GameSearchModal(self))

    def list_label(self):
        shown = self.shown_games()
        if not shown:
            return "No library games yet"
        return (f"{f'Search “{safe(self.query)}”: ' if self.query else ''}{safe(shown[0])} – {safe(shown[-1])}"
                f" (page {self.page + 1} of {self.pages})")

    def add_language_select(self, position, placeholder, empty):
        from services.event_languages import LANGUAGES
        shown = self.spoken()
        current = shown[position] if len(shown) > position else ""
        select = discord.ui.Select(placeholder=placeholder, options=[
            discord.SelectOption(label=empty, value="none"),
            *(discord.SelectOption(label=f"{name} ({own})" if own != name else name, value=code, emoji=flag,
                                   default=code == current) for code, (flag, name, own) in LANGUAGES.items())])

        async def choose(interaction):
            if not await self.interaction_check(interaction):
                return
            chosen = "" if select.values[0] == "none" else select.values[0]
            pair = [*self.spoken(), "", ""][:2]
            if position == 0:
                # Without a main language there is no second one either.
                pair = [chosen, pair[1] if chosen else ""]
            elif chosen and not pair[0]:
                return await interaction.response.send_message("Choose the main language first.", ephemeral=True)
            else:
                pair[1] = chosen
            from services.event_languages import clean
            self.languages = clean(pair)
            for child, value in zip(self.language_selects, [*self.languages, "", ""]):
                for option in child.options:
                    option.default = option.value == value
            await interaction.response.edit_message(content=self.content(), view=self)

        select.callback = choose
        self.add_item(select)
        self.language_selects = [*getattr(self, "language_selects", ()), select]

    def spoken(self):
        """The choice on this page, else what the event shows already (streamer card)."""
        return self.languages if self.languages is not None else self.builder.spoken()

    async def finish(self, interaction, *, apply):
        if apply and await self.interaction_check(interaction):
            self.builder.languages = self.languages
            if self.draft.get("game") != self.original.get("game"):
                from services.event_game_link import match_game
                game = match_game(self.draft.get("game")) if self.draft.get("game") else None
                self.builder.game_role = int(game["role_id"]) if game else None
        elif apply:
            return
        await super().finish(interaction, apply=apply)

    def content(self):
        from services.event_languages import label
        return (f"# Game & Language\n\n**Game:** {safe(self.draft.get('game') or 'No game')}\n"
                f"**Games in the list:** {self.list_label()}\n"
                f"**Language:** {label(self.spoken()) or 'Not set'}\n\n"
                "Members see both on the event card and in the calendar. The first language is the main one. "
                "Use Title & Details to type any other game.")


class SkillEventEditor(discord.ui.View):
    def __init__(self, actor_id, fields, draft, *, event_id=None, revision=None, guild_id=None, legacy_schedule=False, owner_id=None,
                 participation_policy=None, application_native=True, official_policy=None, direct_members=False):
        super().__init__(timeout=900)
        self.actor_id, self.fields, self.draft, self.guild_id = actor_id, fields, draft, guild_id
        self.event_id, self.revision = event_id, revision
        self.original_invites = selected_ids(draft.get("invited", ""))
        self.original_members = selected_ids(draft.get("members", ""))
        self.direct_members = direct_members
        self.legacy_schedule = legacy_schedule
        self.official_policy = official_policy
        self.participation_policy = participation_policy
        self.application_native = application_native and not legacy_schedule
        self.owner_id = str(actor_id) if not event_id else owner_id
        self.recurring_days = list(draft.get("weekdays", []))
        self.request_id, self.reviewed = secrets.token_hex(16), None
        self.submitted, self.saving = False, asyncio.Lock()
        self.voice_place = None
        if event_id and guild_id:
            from services import event_voice_place
            self.voice_place = event_voice_place.get(guild_id, event_id)
        self.original_voice_place = self.voice_place
        self.cohosts = []
        if event_id and guild_id:
            from services import event_cohosts
            self.cohosts = event_cohosts.get(guild_id, event_id)
        self.original_cohosts = list(self.cohosts)
        self.game_role = None
        if event_id and guild_id:
            from services import event_game_link
            self.game_role = event_game_link.get(guild_id, event_id)
        self.original_game_role = self.game_role
        self.languages = None
        if event_id and guild_id:
            from services import event_languages
            self.languages = event_languages.get(guild_id, event_id)
        self.original_languages = self.languages
        self.request = {}  # The member request this new event comes from: request_id and host.
        self.rebuild()

    # Transient presentation properties expected by the existing builder controls.
    title = property(lambda s: s.draft.get("name", ""), lambda s, v: s.draft.__setitem__("name", v))
    date = property(lambda s: s.draft.get("startDate"), lambda s, v: s.draft.__setitem__("startDate", v))
    max_players = property(lambda s: s.draft.get("maxPlayers", 5), lambda s, v: s.draft.__setitem__("maxPlayers", v))
    timezone_name = property(lambda s: s.draft.get("timezone", "UTC"))
    recurrence_mode = property(lambda s: s.draft.get("kind", "once"))
    hour = property(lambda s: int(s.draft.get("localTime", "19:00").split(":")[0]))
    minute = property(lambda s: int(s.draft.get("localTime", "19:00").split(":")[1]))
    period = property(lambda s: "AM" if s.hour < 12 else "PM")
    time_12h = property(lambda s: f"{s.hour % 12 or 12}:{s.minute:02d}", lambda s, v: s.set_time(v, s.period))

    def set_time(self, clock, period):
        hour, minute = map(int, clock.split(":"))
        self.draft["localTime"] = f"{hour % 12 + (12 if period == 'PM' else 0):02d}:{minute:02d}"

    def _sync_24h_time(self):
        pass  # Reused time selector already wrote the wall time through the property.

    def _display_time(self):
        return f"{self.time_12h} {self.period}"

    def recurrence_label(self):
        if self.recurrence_mode == "once":
            return "One-time"
        field = next((field for field in self.fields if field.config_path == "weekdays"), None)
        selected = set(map(str, self.draft.get("weekdays", [])))
        days = ", ".join(option.label for option in field.options if option.value in selected) if field else ""
        until = f" until {long_date(self.draft['lastDate'])}" if self.draft.get("lastDate") else ""
        return f"Every {days}{until}" if days else "Choose weekdays"

    def game_channel_note(self):
        if not getattr(self, "game_role", None):
            return " · not a library game, no game channel"
        from services.event_game_link import game_for_role
        try:
            game = game_for_role(self.game_role)
        except Exception:
            game = None
        return f" · card also in <#{game['channel_id']}>" if game and game.get("channel_id") else ""

    def voice_text(self):
        if self.voice_place:
            return f"<#{self.voice_place}> (existing channel)"
        return "On" if self.draft.get("voiceEnabled") else "Off"

    def spoken(self):
        """Languages members will see; official events fall back to the host's streamer card."""
        if self.languages is not None or not self.guild_id:
            return self.languages or ()
        from services.event_languages import of_streamer
        return of_streamer(self.guild_id, self.owner_id) if self.draft.get("official") is True else ()

    def game_text(self):
        if self.draft.get("game"):
            return f"{safe(self.draft['game'], 100)}{self.game_channel_note()}"
        return "Not set · add it under Title & Details"

    def language_text(self):
        from services.event_languages import label
        return label(self.spoken()) or "Not set · Preview → Game & Language"

    def cohost_text(self):
        hosts = list(getattr(self, "cohosts", None) or ())
        return f"**👥 Co-hosts:** {', '.join(f'<@{h}>' for h in hosts)}\n" if hosts else ""

    def reminders_enabled(self):
        return self.draft.get("remindersEnabled", self.draft.get("voiceEnabled", False))

    def rebuild(self):
        self.reviewed = None
        self.clear_items()
        for control in (DateSelect(self), TimeSelect(self), PlayersSelect(self), RecurrenceSelect(self)):
            self.add_item(control)
        self.ampm_button.label = self.period
        self.voice_lead.label = f"{self.draft.get('voiceLeadMinutes', 15)}m" if self.reminders_enabled() else (
            "Reminder off" if any(f.config_path == "remindersEnabled" for f in self.fields) else "Voice off")
        self.visibility_button.label = "Public" if self.draft.get("visibility") == "public" else "Private"
        self.visibility_button.emoji = "🌐" if self.draft.get("visibility") == "public" else "🔒"
        for button in (self.edit_title, self.ampm_button, self.voice_lead, self.visibility_button, self.preview):
            self.add_item(button)

    _rebuild = rebuild

    def content(self):
        date = datetime.fromisoformat(self.date).strftime("%A, %d %B %Y") if self.date else "Not selected"
        lead = f"{self.draft.get('voiceLeadMinutes', 15)} min before" if self.reminders_enabled() else "Off"
        return (f"# 📅 {'Edit' if self.event_id else 'Create'} GamerHQ Event\n\n"
            f"**📝 Title:** {safe(self.title, 100)}\n"
            + ("🏆 **Official GamerHQ Event**\n" if self.draft.get("official") is True else "")
            + f"**🎮 Game:** {self.game_text()}\n**💬 Language:** {self.language_text()}\n"
            + (f"{safe(self.draft['description'], 180)}\n" if self.draft.get("description") else "")
            + f"**📅 Date:** {safe(date)}\n**🕐 Time:** {self._display_time()} · {safe(self.timezone_name)}\n"
            f"**👥 Players:** {self.max_players}\n**🔁 Repeat:** {self.recurrence_label()}\n"
            f"**🔔 Reminder:** {lead}\n**🔊 Event voice:** {self.voice_text()}\n{self.cohost_text()}**👁️ Visibility:** {'🌐 Public' if self.draft.get('visibility') == 'public' else '🔒 Private · Invite only'}\n"
            "Discord will display the final event in each member's local time.")

    async def interaction_check(self, interaction):
        if (interaction.user.id != self.actor_id or
                (self.guild_id is not None and getattr(interaction.guild, "id", None) != self.guild_id)):
            await interaction.response.send_message("This editor belongs to another member or server.", ephemeral=True)
            return False
        if self.submitted:
            await interaction.response.send_message("This draft has already been saved or discarded. Open /lfg manage.", ephemeral=True)
            return False
        if self.saving.locked():
            await interaction.response.send_message("Saving this draft. Please wait for the result.", ephemeral=True)
            return False
        if self.event_id:
            from cogs.event_manager import can_manage
            state = (await api(interaction, "get", {"eventId": self.event_id}))["state"]
            if not can_manage(interaction.user, state):
                await interaction.response.send_message("Your event management permission changed.", ephemeral=True)
                return False
        return True

    def payload(self):
        return {**self.draft, **({"directMembers": True} if self.direct_members else {}), **({"eventId": self.event_id, "revision": self.revision} if self.event_id else
            {"requestId": self.request_id, "ownerId": str(self.actor_id)})}

    @discord.ui.button(label="Title & Details", emoji="✏️", style=discord.ButtonStyle.secondary, row=4)
    async def edit_title(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.send_modal(DetailsModal(self))

    @discord.ui.button(label="PM", emoji="🌓", style=discord.ButtonStyle.secondary, row=4)
    async def ampm_button(self, interaction, button):
        if await self.interaction_check(interaction):
            self.set_time(self.time_12h, "AM" if self.period == "PM" else "PM")
            self.rebuild()
            await interaction.response.edit_message(content=self.content(), view=self)

    @discord.ui.button(label="Voice off", emoji="🔔", style=discord.ButtonStyle.secondary, row=4)
    async def voice_lead(self, interaction, button):
        if await self.interaction_check(interaction):
            values = [None, 5, 15, 30, 45]
            current = self.draft.get("voiceLeadMinutes", 15) if self.reminders_enabled() else None
            lead = values[(values.index(current) + 1) % len(values)] if current in values else None
            field = "remindersEnabled" if any(f.config_path == "remindersEnabled" for f in self.fields) else "voiceEnabled"
            if any(f.config_path == "voiceOpenLeadMinutes" for f in self.fields):
                self.draft.setdefault("voiceOpenLeadMinutes", self.draft.get("voiceLeadMinutes", 15))
            self.draft[field] = lead is not None
            if lead is not None:
                self.draft["voiceLeadMinutes"] = lead
            self.rebuild()
            await interaction.response.edit_message(content=self.content(), view=self)

    @discord.ui.button(label="Private", emoji="🔒", style=discord.ButtonStyle.secondary, row=4)
    async def visibility_button(self, interaction, button):
        if await self.interaction_check(interaction):
            self.draft["visibility"] = "private" if self.draft.get("visibility") == "public" else "public"
            self.rebuild()
            await interaction.response.edit_message(content=self.content(), view=self)

    @discord.ui.button(label="Preview", emoji="👁️", style=discord.ButtonStyle.success, row=4)
    async def preview(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        draft = json.dumps(self.draft, sort_keys=True)
        try:
            result = await api(interaction, "validate", self.payload())
            if draft != json.dumps(self.draft, sort_keys=True):
                return await interaction.followup.send("The draft changed. Preview it again.", ephemeral=True)
            self.reviewed = draft
            schedule = result
            if self.event_id and self.legacy_schedule and not self.draft.get("convertLegacySchedule"):
                # The Skill's retained finite schedule, never a Host recurrence calculation.
                existing = await api(interaction, "get", {"eventId": self.event_id})
                schedule = existing["state"]
            next_at = schedule.get("nextOccurrence")
            content = self.content().replace("Create GamerHQ Event", "Event Preview").replace("Edit GamerHQ Event", "Event Preview")
            first = schedule.get("firstOccurrence")
            if first is not None:
                content += f"\n\n**First event:** <t:{first}:F>"
            content += (f"\n**Next session:** <t:{next_at}:F>" if next_at else "\nNo future occurrence.")
            upcoming = schedule.get("upcomingOccurrences", [])[:3]
            if len(upcoming) > 1:
                content += "\n**Upcoming:** " + " · ".join(f"<t:{stamp}:f>" for stamp in upcoming)
            content += f"\n**Event players:** {len(selected_ids(self.draft.get('members', '')))} · **Invited:** {len(selected_ids(self.draft.get('invited', '')))}"
            content += (f"\n**Duration:** {self.draft.get('durationMinutes', 120)} min"
                f" · **Event chat:** {'On' if self.draft.get('chatEnabled', True) else 'Off'}")
            if self.draft.get("participationMode") == "application_required":
                content += "\n**Participation:** Application Required"
                for index, question in enumerate(self.draft.get("applicationQuestions", [])):
                    content += f"\n{index + 1}. {safe(question['label'], 90)} ({'Required' if question['required'] else 'Optional'})"
            if self.legacy_schedule and not self.draft.get("convertLegacySchedule"):
                content += "\nImported schedule and existing end condition retained."
            if self.draft.get("convertLegacySchedule"):
                content += "\n⚠️ This save replaces the imported schedule and its existing end condition."
            content += "\n\nNothing has been saved yet. Confirm below, or edit players and event settings."
            await interaction.edit_original_response(content=content, view=EventPreviewView(self), allowed_mentions=discord.AllowedMentions.none())
        except (ValueError, PermissionError, RuntimeError) as error:
            self.reviewed = None
            await interaction.edit_original_response(content=self.content() + "\n\n" + safe(error, 700) +
                "\nEdit the draft, then preview again before confirming.", view=EventPreviewView(self),
                allowed_mentions=discord.AllowedMentions.none())

    async def save(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if self.reviewed != json.dumps(self.draft, sort_keys=True):
            return await interaction.response.send_message("Preview the current draft before confirming.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        async with self.saving:
            if self.submitted:
                return await interaction.followup.send("This draft has already been saved. Open /lfg manage.", ephemeral=True)
            if self.reviewed != json.dumps(self.draft, sort_keys=True):
                return await interaction.followup.send("The draft changed. Preview it again.", ephemeral=True)
            try:
                result = await api(interaction, "update" if self.event_id else "create", self.payload())
                self.submitted = True
                event = result["event"]
                if self.voice_place != self.original_voice_place and getattr(interaction, "guild", None) is not None:
                    from services import event_voice_place
                    event_voice_place.set_place(interaction.guild.id, event["id"], self.voice_place)
                if self.cohosts != self.original_cohosts and getattr(interaction, "guild", None) is not None:
                    from services import event_cohosts
                    event_cohosts.set_hosts(interaction.guild.id, event["id"], self.cohosts)
                if self.game_role != self.original_game_role and getattr(interaction, "guild", None) is not None:
                    from services import event_game_link
                    event_game_link.set_role(interaction.guild.id, event["id"], self.game_role)
                if self.languages != self.original_languages and getattr(interaction, "guild", None) is not None:
                    from services import event_languages
                    event_languages.set_languages(interaction.guild.id, event["id"], self.languages)
                note = ""
                if self.request and not self.event_id:
                    from cogs.event_requests import finish_request
                    event, note = await finish_request(interaction, event, self.request)
                synchronized = False
                try:
                    synced = await api(interaction, "reconcile", {"eventId": event["id"]})
                    synchronized = True
                    message = "Event saved and its persistent area synchronized." if event.get("config", {}).get("chatEnabled", True) else "Event saved. Event chat is off."
                    if synced and synced.get("publicCard") == "PUBLISHED":
                        message += " The public event card is up to date in the events channel."
                    elif synced and synced.get("publicCard") == "NO_OPEN_OCCURRENCE":
                        message += " No upcoming public occurrence to publish."
                except Exception as error:
                    import logging
                    from services.public_event_cards import PublicCardSyncBlocked
                    logging.getLogger(__name__).warning("Saved event Discord sync pending guild=%s error=%s",
                        interaction.guild.id, type(error).__name__)
                    reason = str(error) if isinstance(error, PublicCardSyncBlocked) else "Review Event Manager Skill health and the managed category."
                    message = "Event saved. Discord synchronization is pending. " + reason + " Open /lfg manage → Sync Event. Do not create another event."
                await interaction.edit_original_response(content=message + note, view=None)
                self.stop()
                if self.direct_members:
                    from cogs.event_manager import notify_added_members
                    added = set(event.get("members", ())) - self.original_members - {self.owner_id}
                    if added:
                        counts = await notify_added_members(interaction.guild, event, added)
                        await interaction.followup.send(
                            f"Added {len(added)} player{'s' if len(added) != 1 else ''} to the event. "
                            f"{counts['delivered']} got a private message; the others see it under My Events.",
                            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
                if "invited" in event:
                    from cogs.event_manager import invitation_delivery_message, notify_saved_invites
                    recipients = set(event["invited"]) - self.original_invites
                    if recipients:
                        delivery = await notify_saved_invites(interaction, event, recipients, synchronized=synchronized)
                        await interaction.followup.send(
                            invitation_delivery_message(delivery),
                            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            except (ValueError, RuntimeError) as error:
                await interaction.followup.send(str(error)[:1500], ephemeral=True)
