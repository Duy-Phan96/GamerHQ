"""Private, actor-bound Official Events dashboard and organizer review."""
import discord

from cogs.event_navigation import EventPicker, EventView
from skill_runtime import ManagementConflictError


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
            try:
                payload = {"eventId": self.event_id, "revision": self.revision,
                           "organizerId": str(select.values[0].id)}
                proof = await call(interaction, "official-reassign-preview", payload)
                review = OrganizerConfirm(self.cog, interaction, payload, proof)
                await interaction.followup.send(review.content(), view=review, ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
                self.stop()
            except (ValueError, PermissionError, RuntimeError, ManagementConflictError) as error:
                await interaction.followup.send(str(error)[:300], ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())
        select.callback = selected
        self.add_item(select)

    def content(self):
        return "# Assign Organizer\nChoose a streamer, Event Manager or administrator who is already an event member. No membership or role is granted."


class OrganizerConfirm(EventView):
    def __init__(self, cog, interaction, payload, proof):
        super().__init__(cog, interaction)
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
            if await call(interaction, "official-reassign-preview", self.payload) != self.proof:
                raise ValueError("The event or organizer changed. Open a fresh review.")
            await call(interaction, "official-reassign", self.payload)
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
