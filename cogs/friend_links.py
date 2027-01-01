"""``/server manage`` → Members → **Friend Links**: switch of services/friend_invites.py."""
import logging
import time

import discord

from cogs.server_management import ManagementView, Menu, check_admin, manage_text
from services import friend_invites, progression_structure, streamer_invites as invites

log = logging.getLogger(__name__)


def settings_text(guild):
    state = '✅ On' if friend_invites.is_enabled(guild.id) else '⏸️ Off'
    count = friend_invites.links(guild)
    rows = invites.totals(guild, kind=invites.FRIEND).values()
    return (f'# 🤝 Friend Links\n**Own invite link for every member:** {state}\n'
            'Members get theirs with **Invite Friends** in `/profile` or on the website, and see how many friends '
            'joined and stayed. Nobody sees names.\n\n'
            f'**{count}** {"link" if count == 1 else "links"} · **{sum(row["joined"] for row in rows)}** joined · '
            f'**{sum(row["stayed"] for row in rows)}** still here after 7 days\n\n'
            f'-# Discord allows 1,000 invites per server. Friend links stop at {friend_invites.LIMIT} invites in total. '
            'Turn it on only after the privacy text on the website mentions it. Turning it off keeps the links working, '
            'stops counting and deletes the stored IDs of new members.')


async def open_settings(interaction, guild, actor_id, notice=''):
    content = (f'{notice}\n\n' if notice else '') + settings_text(guild)
    edit = interaction.edit_original_response if interaction.response.is_done() else interaction.response.edit_message
    await edit(content=content, view=FriendLinksView(guild, actor_id))


class FriendLinksView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        if friend_invites.is_enabled(guild.id):
            self.action('Turn Off', self.turn_off, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, style=discord.ButtonStyle.success)
        self.action('Back to Management', self.back)

    async def turn_on(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer()
        try:
            await invites.set_enabled(self.guild, True, time.time(), invites.FRIEND)
        except discord.HTTPException as error:
            log.warning('Friend links switch failed guild=%s (%s)', self.guild.id, type(error).__name__)
            return await open_settings(interaction, self.guild, self.admin_id,
                                       '❌ Not turned on. Check that GamerHQ has **Manage Server**, then try again.')
        notice = '✅ Friend links are on.'
        try:
            await progression_structure.add_missing_achievements(
                getattr(interaction.client, 'skill_runtime', None), self.guild)
            await progression_structure.refresh_texts(self.guild, interaction.client)
        except Exception as error:
            log.warning('Friend achievement not added guild=%s (%s)', self.guild.id, type(error).__name__)
            notice += ' The achievement is still missing: run **Update Server** → **Apply Template**.'
        await open_settings(interaction, self.guild, self.admin_id, notice)

    async def turn_off(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer()
        await invites.set_enabled(self.guild, False, time.time(), invites.FRIEND)
        await open_settings(interaction, self.guild, self.admin_id, '✅ Friend links are off.')

    async def back(self, interaction):
        await interaction.response.edit_message(content=manage_text(self.guild),
                                                view=ManagementView(self.guild, self.admin_id))
