"""Join as a Streamer: the form for members and the message for the team."""
import logging

import discord
from discord.ext import commands, tasks

from services import streamer_area as area, streamer_join as streamers
from services.server_service import ServerMessageError
from services.tenant_routing import add_shared_entry_view, tenant_cycle

log = logging.getLogger(__name__)
SETUP_HINT = 'Something is not set up yet. Please tell the team in need-support.'


async def open_join(interaction):
    """Used by Update Profile and #applications."""
    guild, member = interaction.guild, interaction.user
    if guild is None or not isinstance(member, discord.Member):
        return await interaction.response.send_message('Use this on the server.', ephemeral=True)
    try:
        if area.is_streamer(member):
            return await interaction.response.send_message(
                f'🎥 You are a streamer already. Your next step: {area._at(guild, area.SETUP)}', ephemeral=True)
        streamers.check(guild, member)
    except ValueError as error:
        return await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
    await interaction.response.send_modal(JoinModal())


class JoinModal(discord.ui.Modal, title='Join as a Streamer'):
    link = discord.ui.TextInput(label='Link to your channel', placeholder='https://twitch.tv/yourname', max_length=200)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        try:
            result = await streamers.join(guild, interaction.user, str(self.link))
        except ValueError as error:
            return await interaction.followup.send(f'⚠️ {error}', ephemeral=True)
        except (ServerMessageError, discord.HTTPException) as error:
            log.warning('Join as a Streamer failed guild=%s (%s: %s)', guild.id, type(error).__name__, str(error)[:200])
            return await interaction.followup.send(f'⚠️ {SETUP_HINT}', ephemeral=True)
        head = '🎥 Welcome, you are a streamer now!' if result == streamers.JOINED else '🎥 You are a streamer already.'
        await interaction.followup.send(
            f'{head}\nSet up your Streamer Card in {area._at(guild, area.SETUP)}. '
            f'Everything else is in {area._at(guild, area.GUIDE)}.', ephemeral=True)


class NoticeView(discord.ui.View):
    """Persistent buttons under the team message; which member it is comes from the stored message ID."""

    def __init__(self, *, removed=None):
        super().__init__(timeout=None)
        if removed is not None:
            self.remove_item(self.allow if not removed else self.take)

    async def _decide(self, interaction, remove):
        await interaction.response.defer()
        try:
            text = await streamers.decide(interaction.guild, interaction.user, interaction.message.id, remove)
        except (ValueError, PermissionError) as error:
            return await interaction.followup.send(f'❌ {error}', ephemeral=True)
        except discord.HTTPException as error:
            log.warning('Streamer role not changed guild=%s (%s)', interaction.guild.id, type(error).__name__)
            return await interaction.followup.send('❌ Discord did not accept the change. Check the bot role order.',
                                                   ephemeral=True)
        await interaction.message.edit(content=text, view=NoticeView(removed=remove), suppress=True,
                                       allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Remove Role', style=discord.ButtonStyle.danger, custom_id='gamerhq:streamer-join:remove')
    async def take(self, interaction, _button):
        await self._decide(interaction, True)

    @discord.ui.button(label='Allow Again', style=discord.ButtonStyle.secondary, custom_id='gamerhq:streamer-join:allow')
    async def allow(self, interaction, _button):
        await self._decide(interaction, False)


class StreamerJoin(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        add_shared_entry_view(self.bot, NoticeView())
        self.cycle.start()

    def cog_unload(self):
        self.cycle.cancel()

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        try:
            if member.id in streamers.stored_members(member.guild.id):
                await streamers.forget(member.guild, member.id)
        except (discord.HTTPException, ServerMessageError) as error:  # The hourly check tries again.
            log.warning('Data of a departed streamer waits guild=%s (%s)', member.guild.id, type(error).__name__)

    @tasks.loop(hours=1)
    @tenant_cycle
    async def cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
                await streamers.sweep(guild)
            except Exception as error:
                log.warning('Departed streamer check skipped guild=%s (%s)', guild.id, type(error).__name__)

    @cycle.before_loop
    async def before_cycle(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(StreamerJoin(bot))
