"""/say and the buttons of the translator channel. Rules live in the Translator Skill."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from services import translator
from services.response_service import SafeView, acknowledge, report_error
from services.tenant_routing import add_shared_entry_view

log = logging.getLogger(__name__)
PICKER_SECONDS = 600


class PostView(SafeView):
    """Under every translated message. Persistent, so old messages keep working after a restart."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Translate', emoji='🌍', style=discord.ButtonStyle.primary,
                       custom_id=translator.BUTTON_ID + 'translate')
    async def translate(self, interaction, _button):
        await show_translation(interaction)

    @discord.ui.button(emoji='🗑️', style=discord.ButtonStyle.secondary, custom_id=translator.BUTTON_ID + 'delete')
    async def delete(self, interaction, _button):
        await ask_delete(interaction)


class LanguageView(SafeView):
    """Under the pinned message and under every private translation. Persistent."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='My Language', emoji='🌐', style=discord.ButtonStyle.secondary,
                       custom_id=translator.BUTTON_ID + 'language')
    async def language(self, interaction, _button):
        await choose_language(interaction)


def _stopped(view):
    """For sending only; the views registered at start answer all buttons."""
    view.stop()
    return view


# -- languages

class LanguageSelect(discord.ui.Select):
    MORE = 'more'

    def __init__(self, languages, frequent, page, current):
        # Discord shows 25 entries: 24 languages and "More languages".
        self.pages = [languages[:frequent]] + [languages[i:i + 24] for i in range(frequent, len(languages), 24)]
        self.page = page % len(self.pages)
        options = [discord.SelectOption(label=row['ownName'][:100], description=row['name'][:100], value=row['code'],
                                        default=row['code'] == current) for row in self.pages[self.page]]
        if len(self.pages) > 1:
            last = self.page == len(self.pages) - 1
            options.append(discord.SelectOption(label='More languages', value=self.MORE, emoji='🌐',
                                                description='Back to the first list' if last else 'Show the next list'))
        super().__init__(placeholder='Choose your language', options=options)

    async def callback(self, interaction):
        await self.view.chosen(interaction, self.values[0])


class FoundSelect(discord.ui.Select):
    """What a search found."""

    def __init__(self, rows):
        super().__init__(placeholder='Choose your language', options=[
            discord.SelectOption(label=row['ownName'][:100], description=row['name'][:100], value=row['code'])
            for row in rows[:25]])

    async def callback(self, interaction):
        await self.view.chosen(interaction, self.values[0])


class SearchModal(discord.ui.Modal, title='Search Language'):
    query = discord.ui.TextInput(label='Your language', placeholder='For example: Deutsch, German or de',
                                 min_length=1, max_length=40)

    def __init__(self, picker):
        super().__init__(timeout=PICKER_SECONDS)
        self.picker = picker

    async def on_submit(self, interaction):
        await self.picker.searched(interaction, self.query.value)

    async def on_error(self, interaction, error):
        await report_error(interaction, error, 'Search')


class LanguagePicker(SafeView):
    """Private list. ``then`` continues what the member wanted before the bot had to ask."""

    def __init__(self, found, then, current=None):
        super().__init__(timeout=PICKER_SECONDS)
        self.languages, self.frequent = [dict(row) for row in found['languages']], found['frequent']
        self.then, self.current = then, current
        self.show(0)

    def show(self, page):
        self.clear_items()
        self.select = LanguageSelect(self.languages, self.frequent, page, self.current)
        self.add_item(self.select)
        self.add_item(self.search)

    @discord.ui.button(label='Search', emoji='🔎', style=discord.ButtonStyle.primary, row=1)
    async def search(self, interaction, _button):
        await interaction.response.send_modal(SearchModal(self))

    @discord.ui.button(label='All Languages', style=discord.ButtonStyle.secondary, row=1)
    async def everything(self, interaction, _button):
        self.show(0)
        await interaction.response.edit_message(view=self)

    async def searched(self, interaction, query):
        rows, certain = translator.find_languages(self.languages, query)
        if not rows:
            # The list stays open, so the member can search again.
            return await interaction.response.send_message(
                f'ℹ️ No language found for **{discord.utils.escape_markdown(query.strip())}**. '
                'Write its name in English or in the language itself.',
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        if certain and len(rows) == 1:
            return await self.chosen(interaction, rows[0]['code'])
        self.clear_items()
        self.select = FoundSelect(rows)
        for item in (self.select, self.search, self.everything):
            self.add_item(item)
        await interaction.response.edit_message(view=self)

    async def chosen(self, interaction, value):
        if value == LanguageSelect.MORE:
            self.show(self.select.page + 1)
            return await interaction.response.edit_message(view=self)
        # Translating can take longer than the 3 seconds Discord allows for the first answer.
        await interaction.response.defer()
        try:
            await translator.require_enabled(interaction.client, interaction.guild_id)
            await translator.call(interaction.client, interaction.guild_id, 'set-language', {'language': value},
                                  actor_id=interaction.user.id)
        except translator.TurnedOff:
            return await interaction.edit_original_response(content=translator.SKILL_OFF, embed=None, view=None)
        self.stop()
        name = next(row['ownName'] for row in self.languages if row['code'] == value)
        await self.then(interaction, value, name)


async def _ask_language(interaction, content, then, current=None):
    found = await translator.call(interaction.client, interaction.guild_id, 'languages')
    await interaction.edit_original_response(content=content, view=LanguagePicker(found, then, current),
                                             allowed_mentions=discord.AllowedMentions.none())


async def choose_language(interaction):
    if not await acknowledge(interaction, 'My Language'):
        return

    async def saved(answer, _code, name):
        await answer.edit_original_response(
            content=f'✅ Your language is **{name}**. Change it any time with **My Language**.', view=None)

    try:
        await translator.require_enabled(interaction.client, interaction.guild_id)
        current = (await translator.call(interaction.client, interaction.guild_id, 'member',
                                         actor_id=interaction.user.id))['language']
        await _ask_language(interaction, '🌐 In which language do you want to write and read?', saved, current)
    except translator.TurnedOff:
        await interaction.edit_original_response(content=translator.SKILL_OFF)


# -- writing

async def say(interaction, text):
    if not await acknowledge(interaction, '/say'):
        return
    await _say(interaction, text)


async def _say(interaction, text):
    """Check, translate, check the English text, post. Every refusal gives the member their text back."""
    bot, guild, member = interaction.client, interaction.guild, interaction.user

    async def answer(reason):
        await interaction.edit_original_response(content=translator.with_own_text(reason, text), view=None,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def ask(name, **payload):
        return await translator.call(bot, guild.id, name, payload, actor_id=member.id)

    try:
        await translator.require_enabled(bot, guild.id)
        checked = await ask('check', channelId=str(interaction.channel_id), text=text)
        if not checked['ok']:
            return await answer(translator.refusal(checked))
        try:
            english, source = await translator.translate(text, translator.ENGLISH, hint=checked['language'])
        except translator.NotTranslated as error:
            if error.code != 'language_unclear':
                return await answer(translator.service_text(error.code))
            if checked['language']:
                return await answer('ℹ️ I did not recognize the language. Please write a little more.')

            async def again(chosen, _code, _name):
                await _say(chosen, text)

            question = '🌐 I did not recognize the language. Choose yours, and your text is posted.'
            return await _ask_language(interaction, translator.with_own_text(question, text), again)
        if len(english) > translator.MAX_ENGLISH:
            return await answer('ℹ️ Your text is too long in English. Please make it shorter.')
        approved = await ask('approve', english=english)
        if not approved['ok']:
            return await answer(translator.refusal(approved))
        try:
            sent = await interaction.channel.send(embed=translator.post_embed(member, english),
                                                  view=_stopped(PostView()),
                                                  allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as error:
            log.warning('Translated message not posted guild=%s status=%s', guild.id, error.status)
            return await answer('⚠️ The bot could not post here. Please tell the team.')
        try:
            await ask('record', messageId=str(sent.id), original=text, source=source)
        except translator.TurnedOff:
            # Never leave a message whose author nobody knows.
            try:
                await sent.delete()
            except discord.HTTPException:
                log.warning('Unrecorded translated message not removed guild=%s message=%s', guild.id, sent.id)
            return await answer(translator.SERVICE_DOWN)
    except translator.TurnedOff:
        return await answer(translator.SKILL_OFF)
    try:
        await interaction.delete_original_response()
    except discord.HTTPException:
        log.debug('Private /say answer not removed guild=%s', guild.id)


# -- reading

async def show_translation(interaction):
    message_id, english = interaction.message.id, translator.english_of(interaction.message)
    if not await acknowledge(interaction, 'Translate'):
        return
    await _show(interaction, message_id, english)


async def _show(interaction, message_id, english):
    bot, guild_id = interaction.client, interaction.guild_id
    try:
        if not english:
            return await interaction.edit_original_response(content='ℹ️ There is no text to translate.', view=None)
        await translator.require_enabled(bot, guild_id)
        found = await translator.call(bot, guild_id, 'read', {'messageId': str(message_id)},
                                      actor_id=interaction.user.id)
        if found['action'] == 'choose_language':
            async def again(chosen, _code, _name):
                await _show(chosen, message_id, english)

            return await _ask_language(
                interaction, '🌐 Which language do you want to read? I ask only once.', again)
        if found['action'] == 'original':
            text, note = found['text'], 'Written in your language. This is the original text.'
        elif found['action'] == 'english':
            text, note = english, 'Your language is English.'
        else:
            text, _source = await translator.translate(english, found['language'], source=translator.ENGLISH)
            note = 'Translated by a program. It can be wrong.'
        await interaction.edit_original_response(
            content=None, embed=discord.Embed(description=text[:4096]).set_footer(text=note),
            view=_stopped(LanguageView()), allowed_mentions=discord.AllowedMentions.none())
    except translator.TurnedOff:
        await interaction.edit_original_response(content=translator.SKILL_OFF, view=None)
    except translator.NotTranslated as error:
        await interaction.edit_original_response(content=translator.service_text(error.code), view=None)


# -- deleting

def _moderator(interaction):
    return interaction.channel.permissions_for(interaction.user).manage_messages


async def _may_delete(interaction, message_id):
    return await translator.call(interaction.client, interaction.guild_id, 'delete-request',
                                 {'messageId': str(message_id), 'moderator': _moderator(interaction)},
                                 actor_id=interaction.user.id)


async def ask_delete(interaction):
    message_id = interaction.message.id
    if not await acknowledge(interaction, 'Delete'):
        return
    try:
        found = await _may_delete(interaction, message_id)
    except translator.TurnedOff:
        return await interaction.edit_original_response(content=translator.SKILL_OFF)
    if not found['allowed']:
        return await interaction.edit_original_response(
            content='ℹ️ Only the person who wrote this message or a moderator can delete it.')
    own = found['author'] == str(interaction.user.id)
    written = '' if own else f'\nWritten by <@{found["author"]}>.' if found['author'] else '\nThe author is unknown.'
    await interaction.edit_original_response(
        content=f'🗑️ Delete this message and its original text?{written}',
        view=DeleteView(message_id), allowed_mentions=discord.AllowedMentions.none())


class DeleteView(SafeView):
    def __init__(self, message_id):
        super().__init__(timeout=120)
        self.message_id = message_id

    @discord.ui.button(label='Delete Message', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, _button):
        await interaction.response.defer()
        self.stop()
        try:
            if not (await _may_delete(interaction, self.message_id))['allowed']:
                return await interaction.edit_original_response(content='ℹ️ You can no longer delete it.', view=None)
            try:
                await interaction.channel.get_partial_message(self.message_id).delete()
            except discord.NotFound:
                pass
            await forget(interaction.client, interaction.guild_id, [self.message_id])
        except translator.TurnedOff:
            return await interaction.edit_original_response(content=translator.SKILL_OFF, view=None)
        except discord.HTTPException:
            return await interaction.edit_original_response(
                content='⚠️ The message could not be deleted. Please try again.', view=None)
        await interaction.edit_original_response(content='✅ Deleted.', view=None)

    @discord.ui.button(label='Keep Message', style=discord.ButtonStyle.secondary)
    async def keep(self, interaction, _button):
        self.stop()
        await interaction.response.edit_message(content='The message stays.', view=None)


async def forget(bot, guild_id, message_ids):
    ids = [str(ident) for ident in message_ids]
    for start in range(0, len(ids), 100):
        await translator.call(bot, guild_id, 'forget-messages', {'messageIds': ids[start:start + 100]})


class Translator(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        add_shared_entry_view(self.bot, PostView())
        add_shared_entry_view(self.bot, LanguageView())

    @app_commands.command(name='say', description='Write in your own language; everybody sees it in English')
    @app_commands.describe(text='Your text, in any language')
    @app_commands.guild_only()
    async def say_command(self, interaction: discord.Interaction, text: app_commands.Range[str, 1, 1000]):
        await say(interaction, text)

    async def _forget_deleted(self, payload, message_ids):
        """Every deleted message, whoever deleted it and also in an earlier translator channel."""
        if payload.guild_id is None:
            return
        try:
            await forget(self.bot, payload.guild_id, message_ids)
        except translator.TurnedOff:
            log.debug('Deleted messages not reported; the Translator Skill does not answer guild=%s', payload.guild_id)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        await self._forget_deleted(payload, [payload.message_id])

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload):
        await self._forget_deleted(payload, payload.message_ids)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        try:
            await translator.call(self.bot, member.guild.id, 'forget-member', {'memberId': str(member.id)})
        except translator.TurnedOff:
            log.debug('Language setting kept; the Translator Skill does not answer guild=%s', member.guild.id)


async def refresh(guild, bot):
    """At start: the pinned message follows the text of this release."""
    try:
        await translator.require_enabled(bot, guild.id)
        config = (await translator.call(bot, guild.id, 'get-config'))['config']
    except translator.TurnedOff:
        return False
    return await translator.publish(guild, config, _stopped(LanguageView()))


async def setup(bot):
    await bot.add_cog(Translator(bot))
