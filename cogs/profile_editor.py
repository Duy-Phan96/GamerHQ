"""Profile V2 member cards (owner decision 2026-12-16: automatic for every member).

Profile Settings board:
- **Update Profile** opens the About Me form; submitting saves it and
  refreshes the member's card in #membercards. Nothing else to confirm.
- **Preview member card** privately shows the member's current card with the
  switches for Say Hi and Follow.
Cards for all non-bot members are created and kept current by the Profile cog.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3

import discord

from database.member_profiles import ProfileConflict, LIMITS
from services import contact_switch, profile_directory_service as directory
from services.contact_settings import ContactSettingsView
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
            await directory.save_text(interaction, self.record, values)
        except ERRORS as exc:
            await _reply(interaction, _error(exc))
            return
        try:
            await directory.sync_card(interaction.guild, interaction.user.id)
            await _reply(interaction, "✅ Saved. Your member card in #membercards is up to date.")
        except ERRORS as exc:
            await _reply(interaction, "✅ Saved. " + _error(exc))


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
    """Preview member card: refresh if needed, then show the member's own card privately."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        guild, member_id = directory.actor(interaction)
        await directory.sync_card(guild, member_id)
        member = await directory.fresh_member(guild, member_id)
        record = directory.store.get(guild.id, member_id)
        embed = directory.render(member, record)
        link = await directory.card_link(guild, member_id)
        text = (f"**Your member card** · [open in #membercards]({link})" if link
                else "**Your member card** (not posted yet)")
        if not any(record[key] for key in LIMITS):
            text += "\nTip: press **Update Profile** to add a few lines about you."
        kwargs = {}
        if contact_switch.available(guild.id):
            kwargs["view"] = ContactSettingsView(guild.id, member_id)
            text += "\n\n" + kwargs["view"].text()
        await _reply(interaction, text, embed=embed, **kwargs, allowed_mentions=directory.NO_MENTIONS)
    except ERRORS as exc:
        await _reply(interaction, _error(exc))
