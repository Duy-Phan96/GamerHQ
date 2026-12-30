"""Admin switch: freeze all member leaderboards or turn them on again (owner 2026-12-30)."""
import logging

import discord

from cogs.server_management import Menu
from services import progression_legends

log = logging.getLogger(__name__)


def _text(guild):
    if progression_legends.is_open(guild.id):
        return ("# Freeze the leaderboards?\n"
                "Members no longer see **Top 100 Legends** in `#xp-progression`, **My Progression** and `#faq`, "
                "and nobody new is asked to appear on the website leaderboard. "
                "XP, levels and ranks keep counting. You can turn them on again here.")
    return ("# Turn the leaderboards on?\n"
            "They are frozen until more members are here. Members see **Top 100 Legends** again in "
            "`#xp-progression`, **My Progression** and `#faq`, with everyone's current XP. "
            "The website has its own switch.")


async def open_freeze(interaction, guild, actor_id, config):
    await interaction.response.edit_message(content=_text(guild), view=FreezeView(guild, actor_id, config),
        allowed_mentions=discord.AllowedMentions.none())


class FreezeView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config, self.target = dict(config), not progression_legends.is_open(guild.id)
        self.action("Turn On Leaderboards" if self.target else "Freeze Leaderboards", self.confirm,
                    style=discord.ButtonStyle.success if self.target else discord.ButtonStyle.danger)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        await interaction.response.defer()
        progression_legends.set_open(self.guild.id, self.target)
        note = "✅ Leaderboards are on." if self.target else "✅ Leaderboards are frozen."
        from services import faq_channel, progression_structure
        try:
            await progression_structure.refresh_texts(self.guild, interaction.client)
            await faq_channel.publish(self.guild)
        except Exception:
            # The switch itself is saved; the texts follow at the next start.
            log.warning("Leaderboard texts could not be refreshed guild=%s", self.guild.id, exc_info=True)
            note += " The channel texts could not be updated; run **Apply Template**."
        await self._back(interaction, note)

    async def cancel(self, interaction):
        await interaction.response.defer()
        await self._back(interaction)

    async def _back(self, interaction, note=""):
        from cogs.server_management import ProgressionView, _progression_overview
        await interaction.edit_original_response(
            content=(f"{note}\n\n" if note else "") + _progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config),
            allowed_mentions=discord.AllowedMentions.none())
