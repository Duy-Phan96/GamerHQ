"""Private actual-attendance confirmation inside existing EventActions."""
import time

import discord

from cogs.event_navigation import EventView
from services import progression_completion as bridge


def label(member, member_id):
    name = getattr(member, "display_name", None) or f"Member {member_id}"
    return discord.utils.escape_mentions(str(name))[:100]


async def completion_call(interaction, operation, payload):
    if (operation not in ("preview", "confirm") or not interaction.guild
            or not isinstance(interaction.user, discord.Member) or interaction.user.bot
            or interaction.user.guild.id != interaction.guild.id):
        raise PermissionError("Open your own event controls.")
    if bridge.cutover(interaction.guild.id) is None or not await bridge.ready(interaction.client, interaction.guild.id):
        raise ValueError("Confirmed event XP is not enabled for this server.")
    return await interaction.client.skill_runtime.call_management(guild_id=interaction.guild.id,
        skill_id="event-manager", contract_id=f"event-manager.completion-{operation}.v1",
        actor_id=interaction.user.id, payload=payload)


async def open_completion(cog, interaction, event, rows):
    eligible = bridge.eligible_rows(event, rows, interaction.user.id,
        not_before=bridge.cutover(interaction.guild.id), now=int(time.time()))
    if not eligible:
        raise ValueError("No eligible completed session. Reopen the event.")
    if len(eligible) == 1:
        return await open_attendance(cog, interaction, event, eligible[0])
    view = SessionPicker(cog, interaction, event, eligible)
    await interaction.followup.send("Choose the completed session to confirm.", view=view, ephemeral=True)


async def open_attendance(cog, interaction, event, row):
    request = {"eventId": event["id"], "startAt": row["startAt"],
        "eventRevision": event["revision"], "revision": row["revision"]}
    preview = await completion_call(interaction, "preview", request)
    if bridge.cutover(interaction.guild.id) is None or preview["completedAt"] < bridge.cutover(interaction.guild.id):
        raise ValueError("This session is outside the approved XP window.")
    if preview["alreadyConfirmed"]:
        return await interaction.followup.send("Attendance already confirmed. No additional XP will be awarded.", ephemeral=True)
    view = CompletionAttendance(cog, interaction, request, preview)
    await interaction.followup.send(view.content(), view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class SessionPicker(EventView):
    def __init__(self, cog, interaction, event, rows, page=0):
        super().__init__(cog, interaction)
        self.event, self.rows, self.page = event, rows, page
        from datetime import datetime, timezone
        options = [discord.SelectOption(label=datetime.fromtimestamp(row["startAt"],timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            value=str(i)) for i,row in enumerate(rows[page*25:(page+1)*25], start=page*25)]
        select = discord.ui.Select(placeholder="Completed session", options=options)
        async def choose(interaction):
            await interaction.response.defer(ephemeral=True)
            await open_attendance(cog, interaction, self.event, self.rows[int(select.values[0])])
            self.stop()
        select.callback = choose
        self.add_item(select)
        for delta, title in ((-1,"Previous"),(1,"Next")):
            if 0 <= page+delta < (len(rows)+24)//25:
                button = discord.ui.Button(label=title, row=1)
                async def move(interaction, change=delta):
                    await interaction.response.edit_message(view=SessionPicker(cog, interaction, event, rows,page+change))
                    self.stop()
                button.callback = move
                self.add_item(button)


class CompletionAttendance(EventView):
    def __init__(self, cog, interaction, request, preview, *, selected=(), page=0, successful=False):
        super().__init__(cog, interaction)
        self.request, self.preview, self.page = dict(request), dict(preview), page
        self.selected = set(selected)
        self.successful = successful and str(self.actor_id) in self.selected
        self.participants = tuple(preview["participants"])
        self.members = self.participants[page*25:(page+1)*25]
        if self.members:
            options = [discord.SelectOption(label=label(interaction.guild.get_member(bridge.member_id(mid)), mid),
                value=mid, default=mid in self.selected) for mid in self.members]
            select = discord.ui.Select(placeholder="Select only actual attendees", options=options,
                min_values=0, max_values=len(options), row=0)
            async def changed(interaction):
                self.selected.difference_update(self.members)
                self.selected.update(select.values)
                self.successful = self.successful and str(self.actor_id) in self.selected
                await self.replace(interaction, self.page)
            select.callback = changed
            self.add_item(select)
        for delta,title in ((-1,"Previous"),(1,"Next")):
            if 0 <= page+delta < (len(self.participants)+24)//25:
                button = discord.ui.Button(label=title,row=1)
                async def move(interaction, change=delta):
                    await self.replace(interaction, self.page+change)
                button.callback = move
                self.add_item(button)
        self.host_bonus.label = "Successful hosting: Yes" if self.successful else "Successful hosting: No"
        self.host_bonus.disabled = str(self.actor_id) not in self.selected
        self.confirm.disabled = not self.selected

    def content(self):
        return (f"# Confirm actual attendance\nSession: <t:{self.request['startAt']}:F>\n"
            f"Selected: {len(self.selected)}/{len(self.participants)} registered · page {self.page+1}/{max(1,(len(self.participants)+24)//25)}\n"
            "Select only people who really attended, not everyone who registered. "
            "Select yourself before confirming successful hosting. This confirmation is permanent.")

    async def replace(self, interaction, page):
        view = CompletionAttendance(self.cog, interaction, self.request, self.preview,
            selected=self.selected,page=page,successful=self.successful)
        await interaction.response.edit_message(content=view.content(),view=view,allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Successful hosting: No",row=2)
    async def host_bonus(self, interaction, button):
        if str(self.actor_id) not in self.selected:
            raise ValueError("Confirm your attendance first.")
        self.successful = not self.successful
        await self.replace(interaction,self.page)

    @discord.ui.button(label="Confirm Attendance",style=discord.ButtonStyle.success,row=3)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        if not self.selected or not self.selected <= set(self.participants):
            raise ValueError("Select actual attendees.")
        await interaction.response.defer(ephemeral=True)
        result = await completion_call(interaction,"confirm",{**self.request,
            "attendance":sorted(self.selected),"hostSuccessful":self.successful})
        if result.get("confirmed") is not True:
            raise ValueError("Confirmation could not be verified.")
        self.stop()
        await interaction.edit_original_response(content="Attendance confirmed. Eligible XP will be processed automatically.",view=None)

    @discord.ui.button(label="Cancel",row=3)
    async def cancel(self, interaction, button):
        self.stop()
        await interaction.response.edit_message(content="No changes saved.",view=None)
