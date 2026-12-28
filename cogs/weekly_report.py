"""Counters, schedule and settings screen of the weekly team report (services/weekly_report.py)."""
import logging

import discord
from discord.ext import commands, tasks

from cogs.server_management import Menu, check_admin
from services import weekly_report as report
from services.server_service import ServerMessageError
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


async def open_settings(interaction, guild, actor_id, notice=''):
    content = ((notice + '\n\n') if notice else '') + report.status_text(guild)
    await interaction.response.edit_message(content=content[:2000], view=SettingsView(guild, actor_id),
                                            allowed_mentions=discord.AllowedMentions.none())


class SettingsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        current = report.config(guild)
        self.channel = discord.ui.ChannelSelect(placeholder='Choose a private staff channel', row=0,
                                                channel_types=[discord.ChannelType.text])
        self.channel.callback = self.choose_channel
        self.add_item(self.channel)
        self.day = discord.ui.Select(placeholder='Choose the day', row=1, options=[
            discord.SelectOption(label=name, value=str(index), default=index == current['weekday'])
            for index, name in enumerate(report.WEEKDAYS)])
        self.day.callback = self.choose_day
        self.add_item(self.day)
        if current['enabled']:
            self.action('Turn Off', self.turn_off, row=2, style=discord.ButtonStyle.danger)
        else:
            self.action('Turn On', self.turn_on, row=2, style=discord.ButtonStyle.success)
        self.action('Preview', self.preview, row=2)
        self.action('Back to Management', self.back, row=2)

    async def _change(self, interaction, notice, change):
        if not await check_admin(interaction, self.guild):
            return
        try:
            change()
        except ServerMessageError as error:
            notice = f'❌ {error}'
        await open_settings(interaction, self.guild, self.admin_id, notice)

    async def choose_channel(self, interaction):
        chosen = self.channel.values[0].id
        await self._change(interaction, '✅ Channel saved.', lambda: report.configure(self.guild, channel=chosen))

    async def choose_day(self, interaction):
        chosen = int(self.day.values[0])
        await self._change(interaction, '✅ Day saved.', lambda: report.configure(self.guild, weekday=chosen))

    async def turn_on(self, interaction):
        await self._change(interaction, '✅ The weekly report is on. Counting starts now.',
                           lambda: report.set_enabled(self.guild, True, report.now()))

    async def turn_off(self, interaction):
        await self._change(interaction, '✅ The weekly report is off.',
                           lambda: report.set_enabled(self.guild, False, report.now()))

    async def preview(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.send_message(report.build(self.guild, report.now()), ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def back(self, interaction):
        from cogs.server_management import ManagementView, manage_text
        await interaction.response.edit_message(content=manage_text(self.guild),
                                                view=ManagementView(self.guild, self.admin_id))


class WeeklyReport(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if not member.bot and not member.flags.did_rejoin:
            report.add(member.guild, report.now(), joined=1)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if not member.bot:
            report.add(member.guild, report.now(), left=1)

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                if not report.config(guild)['enabled']:
                    continue
                now = report.now()
                if minutes := report.voice_minutes(guild):
                    report.add(guild, now, voice=minutes)
                if now - report.stats(guild)['events_checked'] >= 600 or report.due(guild, now):
                    await self._events(guild, now)
                await report.send_due(guild, now)
            except Exception as error:
                log.warning('Weekly report pass skipped guild=%s error=%s', guild.id, type(error).__name__)

    async def _events(self, guild, now):
        """Best effort: without the Event Manager the report simply has no sessions."""
        try:
            snapshot = await self.bot.skill_runtime.call_management(
                guild_id=guild.id, skill_id='event-manager', contract_id='event-manager.list.v1', payload={})
            report.count_events(guild, snapshot, now)
        except Exception as error:
            log.info('Event sessions not counted yet guild=%s error=%s', guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(WeeklyReport(bot))
