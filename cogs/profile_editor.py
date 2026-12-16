"""Private, member-bound Profile V2 editor and explicit publication consent."""
from __future__ import annotations

import logging
import sqlite3

import discord

from database.member_profiles import ProfileConflict, LIMITS
from services import profile_directory_service as directory
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
ERRORS = (ValueError, PermissionError, discord.HTTPException, sqlite3.Error, ServerMessageError)
CHOICES = (("Games", "games"), ("Platforms", "platforms"), ("Member since", "member_since"))


def _error(exc):
    if isinstance(exc, (directory.DirectoryError, ProfileConflict)):
        return str(exc)
    log.warning("Profile editor unavailable (%s)", type(exc).__name__)
    return "Profile settings are unavailable. Please try again later or ask staff for help."


async def _reply(interaction, text, **kwargs):
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True, **kwargs)
    else:
        await interaction.response.send_message(text, ephemeral=True, **kwargs)


async def _check(interaction, guild_id, member_id):
    try:
        guild, actor_id = directory.actor(interaction)
        if guild.id != guild_id or actor_id != member_id:
            raise directory.DirectoryError("This editor belongs to another member.")
        return True
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
        return False


def _hub_text(record):
    state = record["state"]
    if state == "published":
        status = "A profile is published. Draft edits are private until you confirm a new preview."
    elif state == "draft":
        status = "No profile is published. Everything here is private until you confirm publication."
    else:
        status = "A prior directory operation needs staff review. Do not retry publication."
    return ("**Update Profile**\n" + status
            + "\nChoose what to share; never include private contact details or sensitive information.")


async def _show_hub(interaction, record, notice=None):
    text = _hub_text(record)
    if notice:
        text = f"{notice}\n\n{text}"
    await _reply(interaction, text, view=ProfileHub(record))


class OwnedView(discord.ui.View):
    def __init__(self, record, *, timeout=300):
        super().__init__(timeout=timeout)
        self.record = dict(record)

    async def interaction_check(self, interaction):
        if self.is_finished():
            await _reply(interaction, "This editor has expired. Reopen Update Profile.")
            return False
        return await _check(interaction, self.record["guild_id"], self.record["member_id"])


class AboutModal(discord.ui.Modal, title="About Me"):
    def __init__(self, record):
        super().__init__(timeout=300)
        self.record = dict(record)
        self.inputs = {}
        for key, label in (
            ("about", "About me"),
            ("interests", "What are your hobbies and interests?"),
            ("looking_for", "What are you looking for on GamerHQ?"),
        ):
            item = discord.ui.TextInput(label=label, style=discord.TextStyle.paragraph,
                                        default=record[key], required=False, max_length=LIMITS[key])
            self.inputs[key] = item
            self.add_item(item)

    async def interaction_check(self, interaction):
        return await _check(interaction, self.record["guild_id"], self.record["member_id"])

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            values = {key: item.value for key, item in self.inputs.items()}
            record = await directory.save_text(interaction, self.record, values)
            await _show_hub(interaction, record, "Private draft saved.")
        except ERRORS as exc:
            await _reply(interaction, _error(exc))


class PublicFields(discord.ui.Select):
    def __init__(self, record):
        self.record = dict(record)
        selected = set(record["public_fields"].split(","))
        super().__init__(placeholder="Choose optional public fields", min_values=0, max_values=3, row=2,
                         options=[discord.SelectOption(label=label, value=key, default=key in selected)
                                  for label, key in CHOICES])

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            record = await directory.save_fields(interaction, self.record, self.values)
            self.view.stop()
            await _show_hub(interaction, record, "Private field choices saved. Nothing published.")
        except ERRORS as exc:
            await _reply(interaction, _error(exc))


class ConfirmAction(OwnedView):
    def __init__(self, record, action, *, channel_id=None, approved_digest=None):
        super().__init__(record)
        self.action = action
        self.channel_id = channel_id
        self.approved_digest = approved_digest
        button = discord.ui.Button(
            label={"publish": "Publish Profile", "withdraw": "Withdraw Profile",
                   "delete": "Delete Private Draft"}[action],
            style=discord.ButtonStyle.primary if action == "publish" else discord.ButtonStyle.danger,
        )
        button.callback = self.confirm
        self.add_item(button)

    async def confirm(self, interaction):
        # The durable revision check is the authoritative double-click guard.
        self.stop()
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if self.action == "publish":
                await directory.publish(interaction, self.record, self.channel_id, self.approved_digest)
                await _reply(interaction, "Your confirmed profile is published in Introductions.")
            elif self.action == "withdraw":
                await directory.withdraw(interaction, self.record)
                await _reply(interaction, "Profile withdrawn. Your private draft remains available.")
            else:
                record = await directory.delete_draft(interaction, self.record)
                await _show_hub(interaction, record,
                                "Private draft deleted. Any published card is unchanged; withdraw it separately.")
        except ERRORS as exc:
            await _reply(interaction, _error(exc))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        self.stop()
        await interaction.response.edit_message(content="Cancelled. Nothing changed.", embed=None, view=None)


class ProfileHub(OwnedView):
    def __init__(self, record):
        super().__init__(record)
        self.add_item(PublicFields(record))
        self.preview_button.disabled = record["state"] not in ("draft", "published")
        self.withdraw_button.disabled = record["message_id"] is None
        if record["state"] in ("publishing", "withdrawing"):
            self.about_button.disabled = True
            for item in self.children:
                if isinstance(item, PublicFields):
                    item.disabled = True

    @discord.ui.button(label="About Me", style=discord.ButtonStyle.primary, row=0)
    async def about_button(self, interaction, button):
        await interaction.response.send_modal(AboutModal(self.record))

    @discord.ui.button(label="Gaming Setup", row=0)
    async def gaming_button(self, interaction, button):
        from cogs.games import open_game_selector
        await open_game_selector(interaction)

    @discord.ui.button(label="Roles & Preferences", row=0)
    async def roles_button(self, interaction, button):
        from cogs.roles import open_roles_preferences
        await open_roles_preferences(interaction)

    @discord.ui.button(label="Preview Profile", style=discord.ButtonStyle.primary, row=1)
    async def preview_button(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            embed, cid, approved_digest = await directory.preview(interaction, self.record)
            await _reply(interaction,
                         f"**Private preview** · Destination: <#{cid}>\n"
                         "Confirm to make exactly this card visible to members who can read Introductions. "
                         "Cancel leaves any existing public card unchanged.",
                         embed=embed, allowed_mentions=directory.NO_MENTIONS,
                         view=ConfirmAction(self.record, "publish", channel_id=cid,
                                            approved_digest=approved_digest))
        except ERRORS as exc:
            await _reply(interaction, _error(exc))

    @discord.ui.button(label="Withdraw Profile", row=3, style=discord.ButtonStyle.danger)
    async def withdraw_button(self, interaction, button):
        await _reply(interaction, "Remove your published card? Your private draft remains.",
                     view=ConfirmAction(self.record, "withdraw"))

    @discord.ui.button(label="Delete Private Draft", row=3, style=discord.ButtonStyle.danger)
    async def delete_button(self, interaction, button):
        await _reply(interaction, "Delete your private text and field choices? "
                     "This does not remove a published card; withdraw that separately.",
                     view=ConfirmAction(self.record, "delete"))


async def open_editor(interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        record = await directory.open_draft(interaction)
        await _show_hub(interaction, record)
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
