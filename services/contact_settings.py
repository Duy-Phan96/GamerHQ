"""Private switches of a member: Say Hi messages and **Let members follow me**.

Opened from Follow on the own card; while member cards are not frozen also from
**Preview member card** and Say Hi.
"""
import logging

import discord

from services import contact_switch, member_follows, say_hi

log = logging.getLogger(__name__)


def forget(guild_id, member_id):
    """The member left: they follow nobody, nobody follows them, and their Say Hi switch is gone."""
    member_follows.forget(guild_id, member_id)
    say_hi.forget(guild_id, member_id)


async def forget_departed(guild):
    """Members who left while the bot was offline, also if they are back by now."""
    present = {}
    for who in member_follows.people(guild.id) | say_hi.switched_off(guild.id):
        try:
            member = guild.get_member(int(who)) or await guild.fetch_member(int(who))
        except discord.NotFound as exc:
            if exc.code != 10007:  # only "Unknown Member" counts as a departure
                raise
            forget(guild.id, who)
            continue
        present[who] = int(member.joined_at.timestamp()) if member.joined_at else 0
    for who in member_follows.ended(guild.id, present):
        forget(guild.id, who)


class ContactSettingsView(discord.ui.View):
    def __init__(self, guild_id, member_id):
        super().__init__(timeout=600)
        self.guild_id, self.member_id = guild_id, member_id
        if not contact_switch.on_member_cards(guild_id):
            self.remove_item(self.hi)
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
        text = f"{text}\n" if contact_switch.on_member_cards(self.guild_id) else ""
        return (f"{text}⭐ **Let members follow me:** {follow} "
                "Followers get a private message when you join or host a public event.")

    async def interaction_check(self, interaction):
        if contact_switch.available(self.guild_id):
            return True
        await interaction.response.edit_message(content="This is not enabled on this server.", view=None)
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
        from services import streamer_area
        from services.profile_directory_service import sync_card
        try:  # shows or removes Follow
            await sync_card(interaction.guild, self.member_id)
            await streamer_area.refresh_cards(interaction.guild)
        except Exception as exc:
            log.warning("Card refresh after Follow switch pending guild=%s error=%s", self.guild_id, type(exc).__name__)
        try:
            from services.streamer_area import refresh_cards
            await refresh_cards(interaction.guild)  # the same button on the Streamer Card
        except Exception as exc:
            log.warning("Streamer card refresh after Follow switch pending guild=%s error=%s", self.guild_id, type(exc).__name__)
