"""Private, actor-bound Official Events dashboard and organizer review."""
import discord

from cogs.event_navigation import EventPicker, EventView
from skill_runtime import ManagementConflictError
from skill_runtime.runtime.management_router import SkillManagementConflictError


async def open_team(view, interaction):
    from cogs.event_manager import call, official_policy
    if not await view.interaction_check(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        if not await official_policy(interaction):
            raise PermissionError("Current Event Manager authorization required.")
        summary = await call(interaction, "official-mine", {})
        allowed = {row["eventId"] for row in summary["events"]}
        snapshot = await call(interaction, "list", {})
        events = [event for event in snapshot["events"] if event["id"] in allowed
                  and event.get("official") is True and event.get("canManageOfficial") is True]
        if not events:
            return await interaction.followup.send("No official events assigned to you.", ephemeral=True)
        counts = {}
        for row in sorted(snapshot.get("occurrences", ()), key=lambda row: row["startAt"]):
            if row["eventId"] in allowed and row["status"] in ("scheduled", "active"):
                counts.setdefault(row["eventId"], len(row["participants"]))
        picker = EventPicker(view.cog, interaction, events, counts, "manage", "Official Events")
        await interaction.followup.send(picker.content(), view=picker, ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())
    except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
        await interaction.followup.send(str(error)[:300], ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())


def add_team_button(view, *, row=0):
    button = discord.ui.Button(label="Official Events", emoji="🏆", row=row,
                               style=discord.ButtonStyle.secondary)
    async def clicked(interaction):
        await open_team(view, interaction)
    button.callback = clicked
    view.add_item(button)


class OfficialTeamEntry(EventView):
    def __init__(self, cog, interaction):
        super().__init__(cog, interaction)
        add_team_button(self)


def _member_problem(member):
    """Why this account cannot organize official events, or None. The Skill decides; this only explains."""
    from cogs.event_manager import is_event_manager
    from services import rank_perks
    from services.streamer_area import role_id
    if getattr(member, "bot", False):
        return "Bots cannot organize events."
    permissions = getattr(member, "guild_permissions", None)
    if permissions is None:
        return "This player is not on the server."
    streamer = role_id(member.guild)
    if not (permissions.administrator or member.id == getattr(member.guild, "owner_id", None)
            or is_event_manager(member) or any(role.id == streamer for role in getattr(member, "roles", ()))
            or rank_perks.event_limit(member)):
        return "This player needs the rank Silver, the Event Manager or Streamer role, or administrator permissions."
    return None


async def assignment_problem(interaction, event_id, member, error):
    """Say in plain words why the Skill refused an organizer; never show its internal error."""
    from cogs.event_manager import call
    if isinstance(error, (ManagementConflictError, SkillManagementConflictError)):
        return "The event changed. Open **Assign Organizer** again."
    try:
        state = (await call(interaction, "get", {"eventId": event_id}))["state"]
    except (ValueError, PermissionError, RuntimeError, ManagementConflictError):
        return "This event is unavailable. Open **My Events** and try again."
    if state.get("official") is not True or state.get("status") == "deleted":
        return "This event has ended or is not an official event."
    if state.get("canReassignOfficial") is not True:
        return "Only an administrator or Event Manager can assign an organizer."
    if str(member.id) not in state.get("members", ()):
        return "This player is not an event member."
    return _member_problem(member) or "The organizer could not be assigned. Open **Assign Organizer** again."


class OrganizerPicker(EventView):
    def __init__(self, cog, interaction, state):
        super().__init__(cog, interaction)
        self.event_id, self.revision = state["id"], state["revision"]
        select = discord.ui.UserSelect(placeholder="Choose an eligible event member", min_values=1, max_values=1)

        async def selected(interaction):
            from cogs.event_manager import call
            if not await self.interaction_check(interaction):
                return
            await interaction.response.defer(ephemeral=True)
            member = select.values[0]
            try:
                payload = {"eventId": self.event_id, "revision": self.revision, "organizerId": str(member.id)}
                proof = await call(interaction, "official-reassign-preview", payload)
                review = OrganizerConfirm(self.cog, interaction, payload, proof, member)
                await interaction.followup.send(review.content(), view=review, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
                self.stop()
            except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
                await interaction.followup.send(await assignment_problem(interaction, self.event_id, member, error),
                                                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        select.callback = selected
        self.add_item(select)

    def content(self):
        return "# Assign Organizer\nChoose a member from Silver, a streamer, Event Manager or administrator who is already an event member. No membership or role is granted."


class OrganizerConfirm(EventView):
    def __init__(self, cog, interaction, payload, proof, member):
        super().__init__(cog, interaction)
        self.member = member
        self.payload = dict(payload)
        self.proof = dict(proof)
        self.used = False

    def content(self):
        return ("# Review Organizer Change\n"
                f"Current: <@{self.proof['currentOrganizerId']}>\n"
                f"New: <@{self.proof['organizerId']}>\n"
                "Event membership, schedule and history stay unchanged.")

    @discord.ui.button(label="Confirm Organizer", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        from cogs.event_manager import call
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        if self.used:
            return await interaction.followup.send("This review was already used.", ephemeral=True)
        self.used = True
        try:
            try:
                if await call(interaction, "official-reassign-preview", self.payload) != self.proof:
                    raise ManagementConflictError("The event or organizer changed.")
                await call(interaction, "official-reassign", self.payload)
            except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
                return await interaction.followup.send(
                    await assignment_problem(interaction, self.payload["eventId"], self.member, error),
                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            await self.cog.finish(interaction, self.payload["eventId"], "Official organizer assigned.")
            self.stop()
        except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
            await interaction.followup.send(str(error)[:300], ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            self.used = True
            self.stop()
            await interaction.response.edit_message(content="No changes saved.", view=None)
