"""Translate button under #guide and #rules; see services/text_translations.py."""
import discord
from discord.ext import commands

from services import text_translations as texts
from services.response_service import SafeView, acknowledge
from services.tenant_routing import add_shared_entry_view


class TranslateButton(discord.ui.Button):
    def __init__(self, name):
        super().__init__(label='Translate', emoji='🌍', style=discord.ButtonStyle.secondary,
                         custom_id=texts.BUTTON_ID + name)
        self.text_name = name

    async def callback(self, interaction):
        await show(interaction, self.text_name)


class TranslateView(SafeView):
    """Persistent, one button."""

    def __init__(self, name):
        super().__init__(timeout=None)
        self.add_item(TranslateButton(name))


class LanguageChoice(discord.ui.Select):
    def __init__(self, name, current):
        super().__init__(placeholder='🌐 Language', options=[
            discord.SelectOption(label=own, value=code, default=code == current)
            for code, (own, *_) in texts.LANGUAGES.items()])
        self.text_name = name

    async def callback(self, interaction):
        language = self.values[0]
        await interaction.response.edit_message(
            content=None, embed=texts.embed(interaction.guild, self.text_name, language),
            view=_picker(self.text_name, language), allowed_mentions=discord.AllowedMentions.none())


class LanguagePicker(SafeView):
    def __init__(self, name, current=None):
        super().__init__(timeout=600)
        self.add_item(LanguageChoice(name, current))


def _picker(name, language):
    """Nothing to choose while the shown translation is the only one."""
    return LanguagePicker(name, language) if len(texts.LANGUAGES) > 1 or not language else None


async def show(interaction, name):
    if not await acknowledge(interaction, 'Translate'):
        return
    language = await texts.preferred(interaction)
    shown = ({'content': None, 'embed': texts.embed(interaction.guild, name, language)} if language else
             {'content': '🌐 Not available in your Discord language yet. You can choose:'})
    await interaction.edit_original_response(view=_picker(name, language),
                                             allowed_mentions=discord.AllowedMentions.none(), **shown)


class TextTranslations(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        for name in texts.TEXTS:
            add_shared_entry_view(self.bot, TranslateView(name))


async def setup(bot):
    await bot.add_cog(TextTranslations(bot))
