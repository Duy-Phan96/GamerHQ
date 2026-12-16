"""Admin flow for the public Progression board: choose channel → preview → publish."""
import discord

from services import progression_board as board
from services.server_service import ServerMessageError
from cogs.server_management import Menu


def _runtime(interaction):
    runtime = getattr(interaction.client, "skill_runtime", None)
    if runtime is None:
        raise ValueError("Skill Runtime is unavailable.")
    return runtime


def _intro(guild):
    stored = board.stored_channel_id()
    where = f"Published in <#{stored}>." if stored else "Not published yet."
    return ("# 🏆 Public Progression Board\n"
            "One pinned message with how to earn XP, the ranks and the opt-in leaderboard. "
            "Only members who joined the leaderboard in My Progression are listed.\n\n"
            f"{where}\nChoose a channel, then preview. Nothing is posted until you confirm.")


async def open_board(interaction, guild, actor_id, config):
    await interaction.response.edit_message(content=_intro(guild), view=BoardView(guild, actor_id, config),
        allowed_mentions=discord.AllowedMentions.none())


class BoardChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder="Choose the board channel", channel_types=[discord.ChannelType.text],
                         min_values=1, max_values=1)

    async def callback(self, interaction):
        view = self.view
        channel = view.guild.get_channel(self.values[0].id)
        try:
            board.check_channel(view.guild, channel)
            await interaction.response.defer()
            content = await board.build(_runtime(interaction), view.guild, interaction.user.id)
        except Exception as error:
            text = str(error) if isinstance(error, ValueError) else "The board could not be prepared. Try again."
            if interaction.response.is_done():
                return await interaction.followup.send(text, ephemeral=True)
            return await interaction.response.send_message(text, ephemeral=True)
        await interaction.edit_original_response(
            content=f"**Preview for <#{channel.id}>**\n\n{content}"[:2000],
            view=BoardConfirmView(view.guild, view.admin_id, view.config, channel.id),
            allowed_mentions=discord.AllowedMentions.none())


class BoardView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        self.add_item(BoardChannelSelect())
        if board.stored_channel_id():
            self.action("Refresh Board", self.refresh, row=1, style=discord.ButtonStyle.primary)
            self.action("Clear Board Link", self.clear, row=1)
        self.action("Back", self.back, row=2)

    async def refresh(self, interaction):
        channel = self.guild.get_channel(board.stored_channel_id() or 0)
        await interaction.response.defer()
        await _publish(interaction, self.guild, channel, self)

    async def clear(self, interaction):
        await interaction.response.edit_message(
            content=("# Clear board link?\nGamerHQ forgets where the board is. The message itself stays; "
                     "remove it in Discord yourself if you want. Nothing changes until you confirm."),
            view=BoardClearView(self.guild, self.admin_id, self.config))

    async def back(self, interaction):
        from cogs.server_management import ProgressionView, _progression_overview
        await interaction.response.edit_message(content=_progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config))


class BoardConfirmView(Menu):
    def __init__(self, guild, actor_id, config, channel_id):
        super().__init__(guild, actor_id)
        self.config, self.channel_id = dict(config), channel_id
        self.action("Publish Board", self.confirm, style=discord.ButtonStyle.success)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        await interaction.response.defer()
        await _publish(interaction, self.guild, self.guild.get_channel(self.channel_id), self)

    async def cancel(self, interaction):
        await open_board(interaction, self.guild, self.admin_id, self.config)


class BoardClearView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = dict(config)
        self.action("Confirm Clear", self.confirm, style=discord.ButtonStyle.danger)
        self.action("Cancel", self.cancel)

    async def confirm(self, interaction):
        board.clear_mapping()
        await open_board(interaction, self.guild, self.admin_id, self.config)

    async def cancel(self, interaction):
        await open_board(interaction, self.guild, self.admin_id, self.config)


async def _publish(interaction, guild, channel, source):
    try:
        board.check_channel(guild, channel)
        # Re-render at confirmation so stale previews never become public.
        content = await board.build(_runtime(interaction), guild, interaction.user.id)
        message = await board.publish(guild, channel, content)
    except (ValueError, ServerMessageError) as error:
        return await interaction.followup.send(str(error)[:1900], ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        return await interaction.followup.send("The board could not be published. Check permissions and retry.",
            ephemeral=True)
    await interaction.edit_original_response(
        content=f"✅ Progression board published in <#{channel.id}>: {message.jump_url}",
        view=BoardView(guild, source.admin_id, source.config), allowed_mentions=discord.AllowedMentions.none())
