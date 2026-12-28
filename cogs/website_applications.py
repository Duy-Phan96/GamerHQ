"""Owner switch, Delete button and automatic deletion for applications from the website."""
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.tickets import reply_error
from database import tenants
from services import ticket_service as tickets, website_applications as website
from services.response_service import SafeView
from services.tenant_routing import add_shared_entry_view, tenant_cycle

log = logging.getLogger(__name__)


async def _staff_message(interaction, message):
    member = interaction.guild.get_member(interaction.user.id) if interaction.guild else None
    if member is None or not (tickets.staff(member) or member.guild_permissions.administrator):
        raise ValueError('Staff only.')
    if not website.owns(interaction.guild, message):
        raise ValueError('This application is no longer available.')


class DeleteConfirm(SafeView):
    def __init__(self, actor_id, message):
        super().__init__(timeout=120)
        self.actor_id, self.message = actor_id, message

    @discord.ui.button(label='Delete for good', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            if interaction.user.id != self.actor_id:
                raise ValueError('This confirmation belongs to another member.')
            await _staff_message(interaction, self.message)
            try:
                await self.message.delete()
            except discord.NotFound:
                pass  # Already gone, which is what was asked for.
            self.stop()
            await interaction.edit_original_response(content='✅ Application and contact details deleted.', view=None)
        except Exception as error:
            await reply_error(interaction, error)


class WebsiteApplicationActions(SafeView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Delete', emoji='🗑️', style=discord.ButtonStyle.secondary,
                       custom_id='gamerhq:website-application:delete')
    async def delete(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            await _staff_message(interaction, interaction.message)
            await interaction.followup.send(
                'Delete this application with its contact details? This cannot be undone.',
                view=DeleteConfirm(interaction.user.id, interaction.message), ephemeral=True)
        except Exception as error:
            await reply_error(interaction, error)


class SwitchConfirm(SafeView):
    def __init__(self, guild_id, actor_id, on, days):
        super().__init__(timeout=120)
        self.guild_id, self.actor_id, self.on, self.days = guild_id, actor_id, on, days

    @discord.ui.button(label='Confirm website applications', style=discord.ButtonStyle.primary)
    async def confirm(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
                raise ValueError('This confirmation belongs to another session.')
            await website.configure(interaction.guild, interaction.user, self.on, self.days)
            self.stop()
            channel = website.saved_channel(interaction.guild)
            await interaction.edit_original_response(content=(
                f'✅ Website applications are on. New ones arrive in {channel.mention} and ping you.' if self.on else
                '✅ Website applications are off. Existing ones are still deleted in time.'), view=None)
        except Exception as error:
            await reply_error(interaction, error)


class WebsiteApplications(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        add_shared_entry_view(self.bot, WebsiteApplicationActions())

    def cog_unload(self):
        self.expiry.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.expiry.is_running():
            self.expiry.start()

    @tasks.loop(hours=1)
    @tenant_cycle
    async def expiry(self):
        binding = tenants.current()
        for guild in self.bot.guilds:
            if binding is not None and binding.guild_id != guild.id:
                continue
            try:
                await website.delete_expired(guild)
            except Exception as error:
                log.warning('Website application expiry failed guild=%s (%s)', guild.id, type(error).__name__)


async def show_switch(interaction, on, days):
    """``/applications website``: preview first, nothing changes before the confirmation."""
    await interaction.response.defer(ephemeral=True)
    try:
        tickets.recruitment_owner(interaction.guild, interaction.user)
        now = 'On' if website.enabled(interaction.guild) else 'Off'
        await interaction.followup.send(
            f'Applications from the website without Discord membership: {now} → {"On" if on else "Off"}.\n'
            f'Each application is deleted automatically after {days} days.\n\n'
            'Visitors leave an e-mail address or their Discord account. Only Staff sees it, in a private '
            'channel under SUPPORT TICKETS.'
            + ('\n⚠️ Turn this on only when the privacy text of the website names this and the same number of days.'
               if on else ''),
            view=SwitchConfirm(interaction.guild_id, interaction.user.id, on, days), ephemeral=True)
    except Exception as error:
        await reply_error(interaction, error)


async def setup(bot):
    await bot.add_cog(WebsiteApplications(bot))
