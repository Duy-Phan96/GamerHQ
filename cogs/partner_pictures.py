"""Schedule and settings screen of the official partner pictures (services/partner_pictures.py)."""
import logging

import discord
from discord.ext import commands, tasks

from cogs.server_management import Menu, check_admin
from services import partner_pictures as pictures
from services.server_service import ServerMessageError
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


def screen(guild, actor_id, notice=''):
    content = ((notice + '\n\n') if notice else '') + pictures.status_text(guild)
    return dict(content=content[:2000], view=SettingsView(guild, actor_id),
                allowed_mentions=discord.AllowedMentions.none())


async def open_settings(interaction, guild, actor_id):
    await interaction.response.edit_message(**screen(guild, actor_id))


class SettingsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        if pictures.config(guild)['enabled']:
            self.action('Turn Off', self.turn_off, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, style=discord.ButtonStyle.success)
        self.action('Preview', self.preview)
        self.action('Back to Management', self.back)

    async def turn_on(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer()
        try:
            failed = await pictures.turn_on(self.guild, pictures.now())
            notice = '✅ The pictures are on and posted.'
            if failed:
                notice = ('⚠️ The pictures are on, but nothing was posted for: ' + ', '.join(failed)
                          + '. Check that the channel exists and GamerHQ may post there.')
        except ServerMessageError as error:
            notice = f'❌ {error}'
        await interaction.edit_original_response(**screen(self.guild, self.admin_id, notice))

    async def turn_off(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer()
        await pictures.turn_off(self.guild)
        await interaction.edit_original_response(
            **screen(self.guild, self.admin_id, '✅ The pictures are off and removed.'))

    async def preview(self, interaction):
        if await check_admin(interaction, self.guild):
            await interaction.response.send_message(ephemeral=True, **pictures.preview(self.guild))

    async def back(self, interaction):
        from cogs.server_management import ManagementView, manage_text
        await interaction.response.edit_message(content=manage_text(self.guild),
                                                view=ManagementView(self.guild, self.admin_id))


class PartnerPictures(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @tasks.loop(minutes=10)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                await pictures.send_due(guild, pictures.now())
            except Exception as error:
                log.warning('Partner pictures skipped guild=%s error=%s', guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(PartnerPictures(bot))
