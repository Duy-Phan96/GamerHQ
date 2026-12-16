"""Simple, member-bound Profile V2 flow.

Two entry points on the Profile Settings board:
- **Update Profile** opens the private About Me form directly.
- **Show on member card** shows a private preview; one confirm posts or
  refreshes the member's card in #membercards.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3

import discord

from database.member_profiles import ProfileConflict, LIMITS
from services import profile_directory_service as directory
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
ERRORS = (ValueError, PermissionError, discord.HTTPException, sqlite3.Error, ServerMessageError)
# A modal must be the first interaction response (within Discord's 3 s).
OPEN_TIMEOUT = 2.2


def _error(exc):
    if isinstance(exc, (directory.DirectoryError, ProfileConflict)):
        return str(exc)
    if isinstance(exc, ServerMessageError):
        # Setup/permission policy refusal: staff can fix it with setup/repair.
        log.warning("Member card channel needs staff review: %s", exc)
        return "Member cards are not set up correctly yet. Ask staff to run server setup or repair."
    log.warning("Profile editor unavailable (%s: %s)", type(exc).__name__, exc)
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
            raise directory.DirectoryError("This belongs to another member.")
        return True
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
        return False


def _has_text(record):
    return any(record[key] for key in LIMITS)


class OwnedView(discord.ui.View):
    def __init__(self, record, *, timeout=300):
        super().__init__(timeout=timeout)
        self.record = dict(record)

    async def interaction_check(self, interaction):
        if self.is_finished():
            await _reply(interaction, "This has expired. Use Update Profile or Show on member card again.")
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
            if record["state"] == "published":
                text = ("✅ Saved. Your member card still shows the previous version. "
                        "Press **Update member card** to refresh it.")
            else:
                text = ("✅ Saved privately. Nobody can see it yet. "
                        "Press **Show on member card** to share it in #membercards.")
            await _reply(interaction, text, view=SavedView(record))
        except ERRORS as exc:
            await _reply(interaction, _error(exc))


class SavedView(OwnedView):
    """Single follow-up after saving: share or refresh the member card."""

    def __init__(self, record):
        super().__init__(record)
        if record["state"] == "published":
            self.share_button.label = "Update member card"
        self.share_button.disabled = record["state"] not in ("draft", "published")

    @discord.ui.button(label="Show on member card", emoji="🪪", style=discord.ButtonStyle.success)
    async def share_button(self, interaction, button):
        self.stop()
        await _preview(interaction, self.record)


class ConfirmAction(OwnedView):
    def __init__(self, record, action, *, channel_id=None, approved_digest=None):
        super().__init__(record)
        self.action = action
        self.channel_id = channel_id
        self.approved_digest = approved_digest
        if action == "publish":
            label = "Update member card" if record["state"] == "published" else "Post member card"
        else:
            label = "Remove member card"
        button = discord.ui.Button(
            label=label, row=0,
            style=discord.ButtonStyle.success if action == "publish" else discord.ButtonStyle.danger,
        )
        button.callback = self.confirm
        self.add_item(button)
        if action == "publish" and record["message_id"] is not None:
            remove = discord.ui.Button(label="Remove member card", row=0, style=discord.ButtonStyle.danger)
            remove.callback = self.ask_withdraw
            self.add_item(remove)

    async def confirm(self, interaction):
        # The durable revision check is the authoritative double-click guard.
        self.stop()
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if self.action == "publish":
                await directory.publish(interaction, self.record, self.channel_id, self.approved_digest)
                await _reply(interaction, f"✅ Your member card is now visible in <#{self.channel_id}>.")
            else:
                await directory.withdraw(interaction, self.record)
                await _reply(interaction, "Member card removed. Your About Me stays private and saved.")
        except ERRORS as exc:
            await _reply(interaction, _error(exc))

    async def ask_withdraw(self, interaction):
        self.stop()
        await _reply(interaction, "Remove your member card from #membercards?",
                     view=ConfirmAction(self.record, "withdraw"))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, row=0)
    async def cancel(self, interaction, button):
        self.stop()
        await interaction.response.edit_message(content="Cancelled. Nothing changed.", embed=None, view=None)


async def _preview(interaction, record):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        if not _has_text(record) and record["message_id"] is None:
            await _reply(interaction, "Your About Me is empty. Press **Update Profile** first.")
            return
        embed, cid, approved_digest = await directory.preview(interaction, record)
        await _reply(interaction,
                     f"**Preview** · This is exactly what members will see in <#{cid}>.",
                     embed=embed, allowed_mentions=directory.NO_MENTIONS,
                     view=ConfirmAction(record, "publish", channel_id=cid, approved_digest=approved_digest))
    except ERRORS as exc:
        await _reply(interaction, _error(exc))


async def open_editor(interaction):
    """Update Profile: open the About Me form directly."""
    try:
        record = await asyncio.wait_for(directory.open_draft(interaction), OPEN_TIMEOUT)
    except asyncio.TimeoutError:
        await _reply(interaction, "Discord was slow to respond. Please press Update Profile again.")
        return
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
        return
    await interaction.response.send_modal(AboutModal(record))


async def open_membercard(interaction):
    """Show on member card: private preview, then one confirm to post or refresh."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        record = await directory.open_draft(interaction)
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
        return
    await _preview(interaction, record)
