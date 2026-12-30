"""Private switches of a member: Say Hi messages and **Let members follow me**.

Opened from **Preview member card** and from Say Hi or Follow on the own card.
"""
import logging

import discord

from services import contact_switch, member_follows, say_hi

log = logging.getLogger(__name__)


class ContactSettingsView(discord.ui.View):
    def __init__(self, guild_id, member_id):
        super().__init__(timeout=600)
        self.guild_id, self.member_id = guild_id, member_id
        self._labels()

    def _labels(self):
        self.hi.label = "Turn Say Hi Off" if say_hi.enabled(self.guild_id, self.member_id) else "Turn Say Hi On"
        self.follow.label = ("Stop Letting Members Follow Me" if member_follows.allowed(self.guild_id, self.member_id)
                             else "Let Members Follow Me")

    def text(self):
        hi = "on" if say_hi.enabled(self.guild_id, self.member_id) else "off"
        text = f"👋 **Say Hi:** **{hi}**. Members can say hi once a day; you get a private message with their profile."
        if member_follows.allowed(self.guild_id, self.member_id):
            followers = member_follows.count(self.guild_id, self.member_id)
            follow = f"**on** · {followers} follower{'' if followers == 1 else 's'}. Turning it off removes them."
        else:
            follow = "**off**"
        return (f"{text}\n⭐ **Let members follow me:** {follow} Followers get a private message when you join or host a public event.")

    async def interaction_check(self, interaction):
        if contact_switch.available(self.guild_id):
            return True
        await interaction.response.edit_message(content="Say Hi and Follow are not enabled on this server.", view=None)
        return False

    async def _show(self, interaction):
        self._labels()
        await interaction.response.edit_message(content=self.text(), view=self)

    @discord.ui.button(emoji="👋", style=discord.ButtonStyle.secondary)
    async def hi(self, interaction, _button):
        say_hi.set_enabled(self.guild_id, self.member_id, not say_hi.enabled(self.guild_id, self.member_id))
        await self._show(interaction)

    @discord.ui.button(emoji="⭐", style=discord.ButtonStyle.secondary)
    async def follow(self, interaction, _button):
        member_follows.set_allowed(self.guild_id, self.member_id,
                                   not member_follows.allowed(self.guild_id, self.member_id))
        await self._show(interaction)
        from services.profile_directory_service import sync_card
        try:
            await sync_card(interaction.guild, self.member_id)  # shows or removes Follow on the card
        except Exception as exc:
            log.warning("Card refresh after Follow switch pending guild=%s error=%s", self.guild_id, type(exc).__name__)
        try:
            from services.streamer_area import refresh_cards
            await refresh_cards(interaction.guild)  # the same button on the Streamer Card
        except Exception as exc:
            log.warning("Streamer card refresh after Follow switch pending guild=%s error=%s", self.guild_id, type(exc).__name__)
