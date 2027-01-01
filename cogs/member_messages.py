"""Schedule and settings screen of the private messages by topic (services/member_messages.py)."""
import logging
import time

import discord
from discord.ext import commands, tasks

from cogs.server_management import Menu, check_admin
from services import contact_settings, member_messages as messages
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


def screen(guild, actor_id, notice=''):
    return dict(content=((notice + '\n\n') if notice else '') + messages.status_text(guild),
                view=SettingsView(guild, actor_id), allowed_mentions=discord.AllowedMentions.none())


async def open_settings(interaction, guild, actor_id):
    await interaction.response.edit_message(**screen(guild, actor_id))


class SettingsView(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        options = [discord.SelectOption(label=topic.label, value=key, emoji=topic.emoji)
                   for key, topic in messages.TOPICS.items()]
        self.switch = discord.ui.Select(placeholder='Turn a topic on or off', row=0, options=options)
        self.switch.callback = self.toggle
        self.add_item(self.switch)
        self.shown = discord.ui.Select(placeholder='Preview a message', row=1, options=options)
        self.shown.callback = self.preview
        self.add_item(self.shown)
        self.action('Back to Management', self.back, row=2)

    async def toggle(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        key = self.switch.values[0]
        value = not messages.offered(self.guild.id, key)
        messages.offer(self.guild.id, key, value)
        notice = f"✅ {messages.TOPICS[key].label} is {'on' if value else 'off'}."
        await interaction.response.edit_message(**screen(self.guild, self.admin_id, notice))

    async def preview(self, interaction):
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            found = await messages.preview(interaction.client.skill_runtime, self.guild, self.shown.values[0], time.time())
        except Exception as error:
            log.warning('Private message preview failed guild=%s error=%s', self.guild.id, type(error).__name__)
            return await interaction.followup.send('❌ The preview could not be read. Please try again.', ephemeral=True)
        if found is None:
            return await interaction.followup.send('Nothing to show: there is no current content for this topic.',
                                                   ephemeral=True)
        text, view = found
        await interaction.followup.send(text, view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def back(self, interaction):
        from cogs.server_management import ManagementView, manage_text
        await interaction.response.edit_message(content=manage_text(self.guild),
                                                view=ManagementView(self.guild, self.admin_id))


class MemberMessages(commands.Cog):
    def __init__(self, bot):
        self.bot, self._checked = bot, set()

    async def cog_load(self):
        self.cycle.start()

    async def cog_unload(self):
        self.cycle.cancel()

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                if guild.id not in self._checked and not guild.unavailable:
                    await messages.forget_departed(guild)
                    await contact_settings.forget_departed(guild)
                    self._checked.add(guild.id)
                await messages.sync(self.bot.skill_runtime, guild)
            except Exception as error:
                log.warning('Private messages skipped guild=%s error=%s', guild.id, type(error).__name__)

    @commands.Cog.listener()
    async def on_ready(self):
        self._checked.clear()  # a new Discord session may have missed departures

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(MemberMessages(bot))
