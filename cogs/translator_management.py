"""/server manage → Skills → Translator → Configure: channel, limits and blocked words."""
import logging

import discord

from cogs.server_management import Menu
from cogs.translator import LanguageView
from services import translator

log = logging.getLogger(__name__)
SAVED_FIELDS = ('channelId', 'maxCharacters', 'cooldownSeconds', 'retentionDays', 'blockedWords')
CHANGED = '❌ Not saved: the settings changed in the meantime or a value is not allowed. Check the current settings.'
UNAVAILABLE = '❌ The Translator Skill does not answer. Check its status under **Back to Skills**.'


async def _config(interaction, guild):
    return (await translator.call(interaction.client, guild.id, 'get-config'))['config']


async def _save(interaction, guild, before, **changes):
    """Raises TurnedOff or a conflict; nothing is overwritten that somebody else changed."""
    config = {**{name: before[name] for name in SAVED_FIELDS}, **changes}
    return (await translator.call(interaction.client, guild.id, 'update-config',
                                  {'config': config, 'expectedRevision': before['revision']},
                                  actor_id=interaction.user.id))['config']


def overview(guild, config, running):
    target = translator.channel(guild, config)
    words = len([line for line in config['blockedWords'].splitlines() if line.strip()])
    pause = config['cooldownSeconds']
    return '\n'.join((
        '# 🌍 Translator',
        'Members write with `/say` in their own language. Everybody sees English and presses **Translate** to read it '
        'in their language.',
        '',
        f'**Channel:** {target.mention if target else "Not chosen yet, so /say is closed"}',
        f'**Translation service:** {"✅ Running" if running else "❌ Not reachable"}',
        f'**Length:** up to {config["maxCharacters"]} characters',
        f'**Pause between two messages of one member:** {f"{pause} seconds" if pause else "None"}',
        f'**Original texts are deleted after:** {config["retentionDays"]} days',
        f'**Own blocked words:** {words}, in addition to the built-in list',
        '',
        'Choose a channel below, or press **Create Channel** for a new one in COMMUNITY.',
    ))[:1950]


async def open_translator(interaction, guild, actor_id, notice=''):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    try:
        config = await _config(interaction, guild)
    except translator.TurnedOff:
        view = Menu(guild, actor_id)
        view.action('Back to Skills', _back_to_skills(guild, actor_id))
        return await interaction.edit_original_response(content=UNAVAILABLE, view=view)
    text = overview(guild, config, await translator.reachable())
    await interaction.edit_original_response(content=(f'{notice}\n\n{text}' if notice else text)[:2000],
                                             view=TranslatorView(guild, actor_id, config),
                                             allowed_mentions=discord.AllowedMentions.none())


def _back_to_skills(guild, actor_id):
    async def back(interaction):
        from cogs.server_management import open_skills
        await open_skills(interaction, guild, actor_id)
    return back


class TranslatorChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder='Choose the translator channel', channel_types=[discord.ChannelType.text], row=0)

    async def callback(self, interaction):
        await self.view.review_channel(interaction, self.view.guild.get_channel(self.values[0].id))


class TranslatorView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = config
        self.add_item(TranslatorChannelSelect())
        if translator.channel(guild, config) is None:
            self.action('Create Channel', self.review_new, row=1, style=discord.ButtonStyle.primary)
        else:
            self.action('Repair Channel', self.repair, row=1)
        self.action('Edit Limits', self.limits, row=1)
        self.action('Edit Blocked Words', self.words, row=1)
        self.action('Back to Skills', _back_to_skills(guild, actor_id), row=2)

    async def review_channel(self, interaction, target):
        problem = channel_problem(self.guild, target)
        if problem:
            return await interaction.response.send_message(problem, ephemeral=True)
        await interaction.response.edit_message(
            content=(f'# Use {target.mention} for the translator?\n'
                     '• Members can no longer write normal messages there, only with `/say`.\n'
                     '• The bot posts and pins a short explanation.\n'
                     '• Existing messages stay.\n'
                     '• New members get it in their channel list.\n\nNothing changes until you confirm.'),
            view=TranslatorChannelConfirmView(self.guild, self.admin_id, self.config, target.id))

    async def review_new(self, interaction):
        existing = discord.utils.get(self.guild.text_channels, name=translator.CHANNEL_NAME)
        if existing is not None:
            return await self.review_channel(interaction, existing)
        await interaction.response.edit_message(
            content=(f'# Create #{translator.CHANNEL_NAME}?\n'
                     '• A new channel in COMMUNITY. Members write there only with `/say`.\n'
                     '• The bot posts and pins a short explanation.\n'
                     '• New members get it in their channel list.\n\nNothing changes until you confirm.'),
            view=TranslatorChannelConfirmView(self.guild, self.admin_id, self.config, None))

    async def repair(self, interaction):
        await interaction.response.defer(ephemeral=True)
        target = translator.channel(self.guild, self.config)
        problem = channel_problem(self.guild, target)
        notice = problem or await open_channel(self.guild, target, self.config)
        await open_translator(interaction, self.guild, self.admin_id, notice)

    async def limits(self, interaction):
        await interaction.response.send_modal(TranslatorLimitsModal(self.guild, self.admin_id, self.config))

    async def words(self, interaction):
        await interaction.response.send_modal(TranslatorWordsModal(self.guild, self.admin_id, self.config))


def channel_problem(guild, target):
    if target is None:
        return '❌ This channel no longer exists.'
    owner = translator.used_by(guild, target.id)
    if owner:
        return f'❌ {target.mention} is already used for **{owner}**. Choose another channel.'
    missing = translator.missing_permissions(target)
    if missing:
        return f'❌ The bot is missing permissions in {target.mention}: {", ".join(missing)}.'
    return ''


async def open_channel(guild, target, config):
    """Read-only channel and pinned message; safe to repeat."""
    from services.server_service import ServerMessageError
    try:
        await translator.lock(target)
        view = LanguageView()
        view.stop()  # The view registered at start answers the button.
        await translator.publish(guild, config, view, force=True)
    except (discord.HTTPException, ServerMessageError) as error:
        log.warning('Translator channel not finished guild=%s error=%s', guild.id, type(error).__name__)
        return f'⚠️ {target.mention} is not finished. Check the bot permissions and press **Repair Channel**.'
    # Without this Discord hides the channel from members who join later (onboarding).
    from services.member_onboarding_service import add_new_default_channels
    failed = []
    await add_new_default_channels(guild, [], failed, channels=[target])
    if failed:
        return (f'⚠️ {target.mention} is ready, but it could not be added to the default channels for new members. '
                'Check **Server Settings → Onboarding** and press **Repair Channel**.')
    return f'✅ {target.mention} is ready.'


class TranslatorChannelConfirmView(Menu):
    """``channel_id`` None creates the channel."""

    def __init__(self, guild, actor_id, config, channel_id):
        super().__init__(guild, actor_id)
        self.config, self.channel_id = config, channel_id
        self.action('Confirm Channel', self.confirm, style=discord.ButtonStyle.primary)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        await interaction.response.defer(ephemeral=True)
        self.stop()  # One confirmation, one channel.
        await open_translator(interaction, self.guild, self.admin_id, await self._apply(interaction))

    async def _apply(self, interaction):
        from skill_runtime.runtime.management_router import SkillManagementConflictError
        from services.server_service import ServerMessageError
        created = None
        try:
            if (await _config(interaction, self.guild))['revision'] != self.config['revision']:
                return CHANGED
            if self.channel_id is None:
                target = created = await translator.create_channel(self.guild)
            else:
                target = self.guild.get_channel(self.channel_id)
            problem = channel_problem(self.guild, target)
            if problem:
                return problem
            config = await _save(interaction, self.guild, self.config, channelId=str(target.id))
        except SkillManagementConflictError:
            return CHANGED + (f' {created.mention} was created and is not used yet.' if created else '')
        except translator.TurnedOff:
            return UNAVAILABLE
        except (discord.HTTPException, ServerMessageError):
            return '❌ The channel could not be created. Check **Host Permission Check** and try again.'
        old = translator.channel(self.guild, self.config)
        if old is not None and old.id != target.id:
            await translator.remove_post(self.guild, self.config)
        notice = await open_channel(self.guild, target, config)
        if old is not None and old.id != target.id:
            notice += f' {old.mention} stays read-only; change its permissions or delete it if you do not need it.'
        return notice

    async def cancel(self, interaction):
        await open_translator(interaction, self.guild, self.admin_id, 'No change.')


class _SettingsModal(discord.ui.Modal):
    def __init__(self, guild, actor_id, config):
        super().__init__()
        self.guild, self.admin_id, self.config = guild, actor_id, config

    async def save(self, interaction, **changes):
        from cogs.server import check_admin
        from skill_runtime.runtime.management_router import SkillManagementConflictError
        if not await check_admin(interaction, self.guild):
            return
        await interaction.response.defer(ephemeral=True)
        notice = '✅ Saved.'
        try:
            config = await _save(interaction, self.guild, self.config, **changes)
            await self.saved(interaction, config)
        except (SkillManagementConflictError, translator.TurnedOff):
            notice = CHANGED
        await open_translator(interaction, self.guild, self.admin_id, notice)

    async def saved(self, interaction, config):
        """After saving; the pinned message names the number of days."""

    async def on_error(self, interaction, error):
        from services.response_service import report_error
        await report_error(interaction, error, self.title)


class TranslatorLimitsModal(_SettingsModal, title='Edit Limits'):
    characters = discord.ui.TextInput(label='Characters per message (50 to 1000)', max_length=4)
    pause = discord.ui.TextInput(label='Seconds between two messages (0 to 3600)', max_length=4)
    days = discord.ui.TextInput(label='Days until original texts are deleted (1–90)', max_length=2)

    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id, config)
        self.characters.default = str(config['maxCharacters'])
        self.pause.default = str(config['cooldownSeconds'])
        self.days.default = str(config['retentionDays'])

    async def on_submit(self, interaction):
        values = [field.value.strip() for field in (self.characters, self.pause, self.days)]
        if not all(value.isascii() and value.isdecimal() for value in values):
            return await interaction.response.send_message('❌ Please enter whole numbers only.', ephemeral=True)
        characters, pause, days = map(int, values)
        await self.save(interaction, maxCharacters=characters, cooldownSeconds=pause, retentionDays=days)

    async def saved(self, interaction, config):
        from cogs.translator import refresh
        from services.server_service import ServerMessageError
        try:
            await refresh(self.guild, interaction.client)
        except (discord.HTTPException, ServerMessageError):
            log.warning('Translator message not updated guild=%s', self.guild.id)


class TranslatorWordsModal(_SettingsModal, title='Edit Blocked Words'):
    words = discord.ui.TextInput(label='One word per line, in any language', style=discord.TextStyle.paragraph,
                                 required=False, max_length=4000,
                                 placeholder='word* also blocks longer words that start with it')

    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id, config)
        self.words.default = config['blockedWords'] or None

    async def on_submit(self, interaction):
        await self.save(interaction, blockedWords=self.words.value)
