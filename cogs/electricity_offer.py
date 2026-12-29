"""Schedule and settings screen of the weekly electricity offer (services/electricity_offer.py)."""
import logging

import discord
from discord.ext import commands, tasks

from cogs.server_management import Menu, check_admin
from services import electricity_offer as offer
from services.server_service import ServerMessageError
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


def screen(guild, actor_id, notice=''):
    content = ((notice + '\n\n') if notice else '') + offer.status_text(guild)
    return dict(content=content[:2000], view=SettingsView(guild, actor_id),
                allowed_mentions=discord.AllowedMentions.none())


async def open_settings(interaction, guild, actor_id):
    await interaction.response.edit_message(**screen(guild, actor_id))


class SettingsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        current = offer.config(guild)
        self.day = discord.ui.Select(placeholder='Choose the day', row=0, options=[
            discord.SelectOption(label=name, value=str(index), default=index == current['weekday'])
            for index, name in enumerate(offer.WEEKDAYS)])
        self.day.callback = self.choose_day
        self.add_item(self.day)
        if current['enabled']:
            self.action('Post Now', self.post_now, row=1)
            self.action('Turn Off', self.turn_off, row=1, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, row=1, style=discord.ButtonStyle.success)
        self.action('Preview', self.preview, row=1)
        self.action('Back to Management', self.back, row=1)

    async def _change(self, interaction, notice, change):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer()
        try:
            await change()
        except ServerMessageError as error:
            notice = f'❌ {error}'
        except discord.HTTPException:
            notice = '❌ Discord refused this. Check that GamerHQ may post in the channel.'
        await interaction.edit_original_response(**screen(self.guild, self.admin_id, notice))

    async def choose_day(self, interaction):
        async def change():
            offer.save(self.guild, weekday=int(self.day.values[0]))
        await self._change(interaction, '✅ Day saved.', change)

    async def turn_on(self, interaction):
        await self._change(interaction, '✅ The offer is on and posted.', lambda: offer.turn_on(self.guild, offer.now()))

    async def turn_off(self, interaction):
        await self._change(interaction, '✅ The offer is off and its card is removed.',
                           lambda: offer.turn_off(self.guild))

    async def post_now(self, interaction):
        await self._change(interaction, '✅ Posted.', lambda: offer.post(self.guild, offer.now()))

    async def preview(self, interaction):
        if await check_admin(interaction, self.guild):
            await interaction.response.send_message(ephemeral=True, **offer.message())

    async def back(self, interaction):
        from cogs.server_management import ManagementView, manage_text
        await interaction.response.edit_message(content=manage_text(self.guild),
                                                view=ManagementView(self.guild, self.admin_id))


class ElectricityOffer(commands.Cog):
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
                await offer.send_due(guild, offer.now())
            except Exception as error:
                log.warning('Electricity offer skipped guild=%s error=%s', guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(ElectricityOffer(bot))
