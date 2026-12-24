"""Say Thanks in event voice chats, fixed meeting places and event chats (#511 R3/R4).

One persistent entry message per event voice channel; the flow is private
(ephemeral) for the member who presses it. No public thank-you posts.
"""
import logging

import discord
from discord.ext import commands, tasks

from services import progression_appreciation as bridge, progression_board
from services.progression_event_voice import EventVoiceTracker
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)


def _event_for(interaction):
    """Temporary event voice by channel; fixed places and event chats by entry message."""
    from hosts.gamerhq.skill_resources import event_voice_departure_identity
    identity = event_voice_departure_identity(interaction.channel, guild_id=interaction.guild.id)
    if identity:
        return identity[0]
    message = getattr(interaction, "message", None)
    if message is None or getattr(getattr(message, "author", None), "id", None) != interaction.client.user.id:
        return None
    return bridge.entry_event(interaction.guild.id, message.id)


def _minutes(seconds):
    return max(0, int(seconds) // 60)


class RecipientSelect(discord.ui.Select):
    def __init__(self, options):
        super().__init__(placeholder="Choose who you want to thank", min_values=1,
                         max_values=len(options), options=options)

    async def callback(self, interaction):
        self.view.selected = list(self.values)
        await interaction.response.defer()


class SayThanksFlow(discord.ui.View):
    def __init__(self, *, giver_id, event_id, start_at, options):
        super().__init__(timeout=300)
        self.giver_id, self.event_id, self.start_at = giver_id, event_id, start_at
        self.selected = []
        self.add_item(RecipientSelect(options))

    async def interaction_check(self, interaction):
        return interaction.user.id == self.giver_id

    @discord.ui.button(label="Send thanks", style=discord.ButtonStyle.success, row=1)
    async def send(self, interaction, _button):
        if not self.selected:
            await interaction.response.send_message("Choose at least one member first.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await bridge.accept(interaction.client, interaction.guild, self.event_id,
                                         self.start_at, self.giver_id, [int(v) for v in self.selected])
        except Exception as exc:
            log.warning("Say Thanks failed guild=%s error=%s", interaction.guild.id, type(exc).__name__)
            await interaction.followup.send("Say Thanks is unavailable right now. Please try again.", ephemeral=True)
            return
        lines = []
        for row in (result or {}).get("results", ()):
            mention = f"<@{row.get('recipientId')}>"
            if row.get("accepted"):
                lines.append(f"✅ Thanks sent to {mention}.")
            elif row.get("duplicate"):
                lines.append(f"☑️ You already thanked {mention} for this session.")
            else:
                lines.append(f"⚠️ {mention}: {row.get('error') or 'not possible'}")
        self.stop()
        await interaction.followup.send("\n".join(lines) or "Nothing was sent.", ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())


class SayThanksEntry(discord.ui.View):
    """Persistent; the channel identifies the event, never the custom ID."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Say Thanks", emoji="🙏", style=discord.ButtonStyle.primary,
                       custom_id=bridge.ENTRY_CUSTOM_ID)
    async def open(self, interaction, _button):
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member) or interaction.user.bot:
            await interaction.response.send_message("Use Say Thanks on the server.", ephemeral=True)
            return
        event_id = _event_for(interaction)
        if event_id is None:
            await interaction.response.send_message("This channel is not an active event channel.",
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            _epoch, data = await bridge.candidates(interaction.client, guild, event_id, interaction.user.id)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except Exception as exc:
            log.warning("Say Thanks candidates failed guild=%s error=%s", guild.id, type(exc).__name__)
            await interaction.followup.send("Say Thanks is unavailable right now. Please try again.", ephemeral=True)
            return
        if data.get("reason") == "no-session":
            await interaction.followup.send("There is no session open for thanks right now. Say Thanks opens "
                                            "during a scheduled session and closes 2 hours after it ends.",
                                            ephemeral=True)
            return
        if not data.get("available"):
            have, need = _minutes(data.get("giverSeconds", 0)), _minutes(data.get("requiredSeconds", 3600))
            await interaction.followup.send(f"You can say thanks after {need} minutes in this session's voice "
                                            f"channel. You have {have} so far.", ephemeral=True)
            return
        options = []
        for row in data.get("recipients", ()):
            if row.get("thanked"):
                continue
            member = guild.get_member(int(row["memberId"]))
            if member is None or member.bot:
                continue
            options.append(discord.SelectOption(label=member.display_name[:100], value=str(member.id)))
            if len(options) == 25:
                break
        if not options:
            await interaction.followup.send("Everyone from this session has already been thanked by you, "
                                            "or nobody else was in voice.", ephemeral=True)
            return
        view = SayThanksFlow(giver_id=interaction.user.id, event_id=event_id,
                             start_at=data["startAt"], options=options)
        await interaction.followup.send("Who made this session great? Pick one or more members, then press "
                                        "**Send thanks**. Thanks are private: only they see it in their stats.",
                                        view=view, ephemeral=True)


class ProgressionAppreciation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.sampler = bridge.PresenceSampler()
        self.cursors = {}
        self.event_voice = EventVoiceTracker()
        bot.add_view(SayThanksEntry())
        self.presence_cycle.start()

    def cog_unload(self):
        self.presence_cycle.cancel()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        self.sampler.voice_transition(member, before, after)

    @commands.Cog.listener()
    async def on_disconnect(self):
        self.sampler.clear()

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def presence_cycle(self):
        from database import tenants
        for guild in tuple(self.bot.guilds):
            try:
                tenants.require_guild(guild.id)
            except Exception:
                continue
            try:
                await bridge.cycle(self.bot, guild, self.sampler, self.cursors, event_voice=self.event_voice)
            except Exception as exc:
                self.sampler.clear(guild.id)
                log.warning("Say Thanks cycle skipped guild=%s error=%s", guild.id, type(exc).__name__)

    @presence_cycle.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    from services import profile_thanks
    await bot.add_cog(ProgressionAppreciation(bot))
    bot.add_dynamic_items(profile_thanks.ProfileThanksButton)


# ---------------------------------------------------------------- admin

def admin_text(state):
    lines = ["# 🙏 Say Thanks",
             "Members thank each other after playing at least 60 minutes together in an event voice "
             "channel or meeting place. The button appears in the event voice chat and in the event "
             "chat.",
             "Every member card and `/profile` of another member also has the button: once a day per "
             "member, without an event. Cards get or lose it within a few passes of 10 minutes.",
             "Thanks stay private: members see them in My Progress, nobody gets a public post."]
    if not state.get("supported"):
        lines.append("\n**Not available:** this server needs Event Manager 0.1.13 and Progression 0.4.0 "
                     "enabled.")
        return "\n".join(lines)
    lines.append(f"\n**Status:** {'On' if state.get('enabled') else 'Off'}")
    lines.append(f"**XP for the giver:** {state.get('xp', 5)} per thanks, {progression_board.limit_text(state)}. "
                 "The thanked member gets no XP but counts toward private achievements.")
    lines.append("Turning on starts counting from now (nothing earlier counts). Turning off keeps all "
                 "earned thanks and achievements.")
    return "\n".join(lines)


async def open_admin(interaction, guild, actor_id, config):
    state = await bridge.status(interaction.client, guild.id)
    await interaction.response.edit_message(content=admin_text(state),
                                            view=SayThanksAdminView(guild, actor_id, config, state),
                                            allowed_mentions=discord.AllowedMentions.none())


def _admin_view_base():
    from cogs.server_management import Menu
    return Menu


class SayThanksAdminView(_admin_view_base()):
    def __init__(self, guild, actor_id, config, state):
        super().__init__(guild, actor_id)
        self.config, self.state = config, state
        if state.get("supported"):
            if state.get("enabled"):
                self.action("Turn Say Thanks off", self.turn_off, style=discord.ButtonStyle.danger)
            else:
                self.action("Turn Say Thanks on", self.turn_on, style=discord.ButtonStyle.success)
        self.action("Back", self.back)

    async def _switch(self, interaction, enabled):
        from services.response_service import check_admin
        if interaction.user.id != self.admin_id or not await check_admin(interaction, self.guild):
            return
        try:
            await bridge.set_enabled(interaction.client, self.guild.id, enabled)
        except Exception as exc:
            log.warning("Say Thanks switch failed guild=%s error=%s", self.guild.id, type(exc).__name__)
            return await interaction.response.send_message("Say Thanks could not be changed. Reopen the panel "
                                                           "and try again.", ephemeral=True)
        state = await bridge.status(interaction.client, self.guild.id)
        await interaction.response.edit_message(content=admin_text(state),
                                                view=SayThanksAdminView(self.guild, self.admin_id, self.config, state))

    async def turn_on(self, interaction):
        await self._switch(interaction, True)

    async def turn_off(self, interaction):
        await self._switch(interaction, False)

    async def back(self, interaction):
        from cogs.server_management import ProgressionView, _progression_overview
        await interaction.response.edit_message(content=_progression_overview(self.config),
                                                view=ProgressionView(self.guild, self.admin_id, self.config))
