"""Right-click a message -> Apps -> Move Conversation. Moderators only (#658)."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from services import community_publishing as posts
from services import move_conversation as moving
from services.response_service import SafeView
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
NAME = 'Move Conversation'
NO_PINGS = discord.AllowedMentions.none()


def _allowed(interaction, guild_id, actor_id):
    return (interaction.guild_id == guild_id and interaction.user.id == actor_id
            and posts.can_open(interaction.guild, interaction.user))


async def open_move(interaction, message):
    if not posts.can_open(interaction.guild, interaction.user):
        return await interaction.response.send_message('Moderator access required.', ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        listing = await moving.candidates(interaction.guild, interaction.user.id, message.channel.id, message.id)
    except ServerMessageError as error:
        return await interaction.edit_original_response(content=str(error))
    view = MoveView(interaction, message.channel, listing)
    await interaction.edit_original_response(content=view.content(), view=view, allowed_mentions=NO_PINGS)


class MessageSelect(discord.ui.Select):
    def __init__(self, owner):
        super().__init__(placeholder='Messages to move', row=0, max_values=len(owner.listing.messages))
        for message in owner.listing.messages:
            text = ' '.join(message.content.split()) or 'File'
            files = f' · {len(message.attachments)} file(s)' if message.attachments else ''
            self.add_option(label=f'{message.author.display_name[:30]}: {text}'[:100], value=str(message.id),
                            description=f'{message.created_at:%d %b %H:%M} UTC{files}', default=message.id in owner.chosen)

    async def callback(self, interaction):
        self.view.chosen = {int(value) for value in self.values}
        await self.view.show(interaction)


class DestinationSelect(discord.ui.ChannelSelect):
    def __init__(self, owner):
        types = [discord.ChannelType.text, discord.ChannelType.forum, discord.ChannelType.public_thread]
        super().__init__(placeholder='Move to: channel, forum or topic', row=1, channel_types=types,
                         default_values=[discord.Object(owner.target.channel.id)] if owner.target else [])

    async def callback(self, interaction):
        view = self.view
        await interaction.response.defer()
        view.problem = ''
        view.target, view.tag_ids = None, ()
        try:
            origin = await moving.source(interaction.guild, view.actor_id, view.channel.id)
            view.target = await moving.target(interaction.guild, view.actor_id, origin, self.values[0].id)
        except ServerMessageError as error:
            view.problem = str(error)
        await view.show(interaction)


class TagSelect(discord.ui.Select):
    def __init__(self, owner):
        tags = owner.target.tags[:25]
        super().__init__(placeholder='Forum tags', row=2, min_values=1 if owner.target.require_tag else 0,
                         max_values=min(5, len(tags)))
        for tag in tags:
            self.add_option(label=tag.name, value=str(tag.id), default=tag.id in owner.tag_ids)

    async def callback(self, interaction):
        self.view.tag_ids = tuple(int(value) for value in self.values)
        await self.view.show(interaction)


class TitleModal(discord.ui.Modal, title='New forum topic'):
    topic = discord.ui.TextInput(label='Topic title', placeholder='e.g. Anime Discussion', max_length=100)

    def __init__(self, view):
        super().__init__(timeout=300)
        self.view = view
        self.topic.default = view.topic or None

    async def on_submit(self, interaction):
        if await self.view.interaction_check(interaction):
            self.view.topic = self.topic.value.strip()
            await self.view.show(interaction)


class MoveView(SafeView):
    def __init__(self, interaction, channel, listing):
        super().__init__(timeout=600)
        self.guild_id, self.actor_id, self.operation_id = interaction.guild_id, interaction.user.id, interaction.id
        self.channel, self.listing = channel, listing
        self.chosen = {listing.messages[0].id}
        self.target, self.topic, self.tag_ids, self.problem = None, '', (), ''
        self.finished = False
        self.rebuild()

    async def interaction_check(self, interaction):
        if self.finished or self.is_finished() or not _allowed(interaction, self.guild_id, self.actor_id):
            await interaction.response.send_message('This panel is closed or your access changed. Start again from the message.',
                                                    ephemeral=True)
            return False
        return True

    def missing(self):
        """The next thing to choose, or an empty string when everything is ready."""
        if self.target is None:
            return 'Choose where the messages go.'
        if self.target.forum and not self.topic:
            return 'Enter a **Topic Title**.'
        if self.target.forum and self.target.require_tag and not self.tag_ids:
            return 'Choose at least one forum tag.'
        return ''

    def content(self):
        lines = ['# Move Conversation', f'**From:** <#{self.channel.id}> · {len(self.chosen)} message(s)']
        if self.target:
            lines.append(f'**To:** <#{self.target.channel.id}>' + (
                f' · new topic *{discord.utils.escape_markdown(self.topic)}*' if self.target.forum and self.topic else ''))
        if self.listing.skipped:
            lines.append('Not in the list: ' + ', '.join(f'{count}× {reason}' for reason, count in self.listing.skipped.items()) + '.')
        if self.listing.more:
            lines.append(f'The list ends after {moving.LIMIT} messages. For later ones, start again further down.')
        lines += ['', 'GamerHQ posts copies with the name, picture and time of the writers. Reactions are lost, and members '
                  'cannot edit the copies. The originals are deleted once all copies are checked.', '',
                  '⚠️ ' + self.problem if self.problem else self.missing() or 'Ready. Nothing happens before you press the green button.']
        return '\n'.join(lines)

    def rebuild(self):
        self.clear_items()
        self.add_item(MessageSelect(self))
        self.add_item(DestinationSelect(self))
        if self.target and self.target.forum and self.target.tags:
            self.add_item(TagSelect(self))
        if len(self.listing.messages) > 1:
            self.add_item(self.select_all)
        if self.target and self.target.forum:
            self.add_item(self.topic_title)
        self.confirm.label = f'Move {len(self.chosen)} Message' + ('s' if len(self.chosen) != 1 else '')
        self.confirm.disabled = bool(self.missing())
        self.add_item(self.confirm)
        self.add_item(self.cancel)

    async def show(self, interaction):
        self.rebuild()
        edit = interaction.edit_original_response if interaction.response.is_done() else interaction.response.edit_message
        await edit(content=self.content(), view=self, allowed_mentions=NO_PINGS)

    @discord.ui.button(label='Select All', row=3)
    async def select_all(self, interaction, button):
        self.chosen = {message.id for message in self.listing.messages}
        await self.show(interaction)

    @discord.ui.button(label='Topic Title', row=3)
    async def topic_title(self, interaction, button):
        await interaction.response.send_modal(TitleModal(self))

    @discord.ui.button(label='Move', style=discord.ButtonStyle.success, row=3)
    async def confirm(self, interaction, button):
        if self.missing():
            return await interaction.response.send_message(self.missing(), ephemeral=True)
        self.finished = True
        await interaction.response.edit_message(content=f'⏳ Moving {len(self.chosen)} message(s). Please wait.', view=None)
        chosen = [message for message in self.listing.messages if message.id in self.chosen]
        try:
            result = await moving.move(interaction.guild, self.actor_id, self.channel.id, chosen, self.target.channel.id,
                self.operation_id, title=self.topic if self.target.forum else '', tag_ids=self.tag_ids)
            text = f'✅ {result.moved} message(s) moved. [Open the conversation]({result.link})'
            if result.remaining:
                text += ('\n⚠️ These originals could not be deleted. Please delete them by hand:\n'
                         + '\n'.join(result.remaining))[:1700]
            if not result.notice:
                text += '\nThe short notice in the old channel could not be posted.'
        except ServerMessageError as error:
            text = f'❌ {error}'
        finally:
            self.stop()
        await interaction.edit_original_response(content=text, allowed_mentions=NO_PINGS)

    @discord.ui.button(label='Cancel', row=3)
    async def cancel(self, interaction, button):
        self.finished = True
        self.stop()
        await interaction.response.edit_message(content='Cancelled. Nothing was moved.', view=None)


class MoveConversation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.menu = app_commands.ContextMenu(name=NAME, callback=self.move)
        self.menu.default_permissions = discord.Permissions(manage_messages=True)
        self.menu.guild_only = True

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def move(self, interaction: discord.Interaction, message: discord.Message):
        await open_move(interaction, message)


async def setup(bot):
    await bot.add_cog(MoveConversation(bot))
