"""Ephemeral manual publisher; no persistent menus or scheduled jobs."""
import time

import discord

from services import community_publishing as posts
from services.response_service import SafeView
from services.server_service import ServerMessageError


def _matches(interaction, guild_id, actor_id):
    return (interaction.guild_id == guild_id and interaction.user.id == actor_id
            and posts.can_open(interaction.guild, interaction.user))


async def open_post(interaction, forum=None, *, poll=False, multiple=False):
    channel = forum if forum is not None else interaction.channel
    if not posts.can_open(interaction.guild, interaction.user):
        return await interaction.response.send_message('Moderator access required.', ephemeral=True)
    if channel is None or getattr(getattr(channel, 'guild', None), 'id', None) != interaction.guild_id:
        return await interaction.response.send_message('Choose a destination in this server.', ephemeral=True)
    if forum is not None:
        try:
            posts._mapping(interaction.guild, channel.id)
        except ServerMessageError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
    elif not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return await interaction.response.send_message('Use this command in a text chat or an open public thread. For a new topic, use /community forum-post.', ephemeral=True)
    if poll:
        modal = PollModal(interaction.guild_id, interaction.user.id, channel.id, multiple)
    else:
        modal = PostModal(interaction.guild_id, interaction.user.id, channel.id, forum is not None)
    await interaction.response.send_modal(modal)


class PostModal(discord.ui.Modal, title='Post as GamerHQ'):
    def __init__(self, guild_id, actor_id, channel_id, forum):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id, self.channel_id = guild_id, actor_id, channel_id
        self.post_title = discord.ui.TextInput(label='Forum post title', max_length=100)
        if forum:
            self.add_item(self.post_title)
        self.content = discord.ui.TextInput(label='Content', style=discord.TextStyle.paragraph, max_length=2000)
        self.add_item(self.content)
        self.forum = forum

    async def on_submit(self, interaction):
        if not _matches(interaction, self.guild_id, self.actor_id):
            return await interaction.response.send_message('Moderator access required.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            target = await posts.destination(interaction.guild, self.actor_id, self.channel_id)
            if (not self.forum and interaction.channel_id != self.channel_id) or target.forum != self.forum:
                raise ServerMessageError('Destination type changed; open a fresh command.')
            title = self.post_title.value.strip() if self.forum else ''
            content = self.content.value
            posts.validate(target, content, title, complete=False)
            view = PostReview(self.guild_id, self.actor_id, self.channel_id, interaction.id, target, content, title)
        except ServerMessageError as exc:
            return await interaction.edit_original_response(content=str(exc), embed=None, view=None)
        await interaction.edit_original_response(content=view.summary(), embed=view.preview(), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())


class PollModal(discord.ui.Modal, title='Create a Discord poll'):
    def __init__(self, guild_id, actor_id, channel_id, multiple):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id, self.channel_id = guild_id, actor_id, channel_id
        self.multiple = multiple
        self.question = discord.ui.TextInput(label='Question', max_length=300)
        self.answers = discord.ui.TextInput(label='Answers (one per line)', style=discord.TextStyle.paragraph, max_length=600)
        self.hours = discord.ui.TextInput(label='Duration in hours (1–168)', default='24', max_length=3)
        for item in (self.question, self.answers, self.hours):
            self.add_item(item)

    async def on_submit(self, interaction):
        if not _matches(interaction, self.guild_id, self.actor_id) or interaction.channel_id != self.channel_id:
            return await interaction.response.send_message('Moderator access required in the original channel.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            target = await posts.destination(interaction.guild, self.actor_id, self.channel_id)
            draft = posts.PollDraft(self.question.value.strip(),
                tuple(line.strip() for line in self.answers.value.splitlines() if line.strip()),
                int(self.hours.value), self.multiple)
            posts.native_poll(target, draft)
            view = PostReview(self.guild_id, self.actor_id, self.channel_id, interaction.id, target, '', '', poll=draft)
        except (ValueError, ServerMessageError) as exc:
            return await interaction.edit_original_response(content=str(exc) if isinstance(exc, ServerMessageError)
                else 'Enter a whole number of hours.', embed=None, view=None)
        await interaction.edit_original_response(content=view.summary(), embed=view.preview(), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())


class TagSelect(discord.ui.Select):
    def __init__(self, target):
        super().__init__(placeholder='Select forum tags', min_values=1 if target.require_tag else 0, max_values=min(5, len(target.tags)),
            options=[discord.SelectOption(label=t.name, value=str(t.id)) for t in target.tags])

    async def callback(self, interaction):
        view = self.view
        if view.finished:
            return await interaction.response.send_message('This preview is already closed.', ephemeral=True)
        view.tag_ids = tuple(int(v) for v in self.values)
        view.publish_button.disabled = False
        for option in self.options:
            option.default = option.value in self.values
        await interaction.response.edit_message(content=view.summary(), embed=view.preview(), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())


class PostReview(SafeView):
    def __init__(self, guild_id, actor_id, channel_id, intent_id, target, content, title, *, poll=None):
        super().__init__(timeout=240)
        self.guild_id, self.actor_id, self.channel_id, self.intent_id = guild_id, actor_id, channel_id, intent_id
        self.target, self.content, self.post_title = target, content, title
        self.poll = poll
        self.tag_ids = ()
        self.finished = False
        self.expires = time.monotonic() + 240
        self.publish_button.disabled = target.require_tag
        if target.forum and target.tags:
            self.add_item(TagSelect(target))

    async def interaction_check(self, interaction):
        if self.finished or time.monotonic() >= self.expires or not _matches(interaction, self.guild_id, self.actor_id) or (not self.target.forum and interaction.channel_id != self.channel_id):
            await interaction.response.send_message('This preview expired, was used, or your access changed.', ephemeral=True)
            return False
        return True

    def summary(self):
        names = [t.name for t in self.target.tags if t.id in self.tag_ids]
        tags = ', '.join(names) or ('Choose at least one tag' if self.target.require_tag else 'None')
        return f'**Preview only** · <#{self.channel_id}>' + (f'\nTags: {tags}' if self.target.forum else '')

    def preview(self):
        if self.poll is not None:
            description = '\\n'.join(f'{i}. {answer}' for i, answer in enumerate(self.poll.answers, 1))
            description += f'\\n\\nDuration: {self.poll.hours} h · ' + ('Multiple answers' if self.poll.multiple else 'Single answer')
            return discord.Embed(title='Native poll preview', description=self.poll.question + '\n\n' + description)
        return discord.Embed(title=self.post_title or 'Message preview', description=self.content)

    @discord.ui.button(label='Publish', style=discord.ButtonStyle.success)
    async def publish_button(self, interaction, button):
        if self.finished or time.monotonic() >= self.expires or not _matches(interaction, self.guild_id, self.actor_id) or (not self.target.forum and interaction.channel_id != self.channel_id):
            return await interaction.response.send_message('This preview is no longer available.', ephemeral=True)
        # Close before the first await; the service also reserves the durable intent.
        self.finished = True
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            link, audited = await posts.publish(interaction.guild, self.actor_id, self.channel_id, self.intent_id,
                self.content, self.post_title, self.tag_ids, poll=self.poll, expected_forum=self.target.forum)
            result = f'Published: {link}'
            if not audited:
                result += '\nPrivate server-log delivery unavailable; the local audit receipt was saved.'
        except ServerMessageError as exc:
            result = str(exc)
        await interaction.edit_original_response(content=result, embed=None, view=None,
                                                allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if self.finished:
            return await interaction.response.send_message('This preview is already closed.', ephemeral=True)
        self.finished = True
        await interaction.response.edit_message(content='Cancelled. Nothing was published.', embed=None, view=None)
        self.stop()
