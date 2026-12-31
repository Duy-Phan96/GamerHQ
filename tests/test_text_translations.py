"""Translate button under #guide and #rules, and the guard that keeps translations current."""
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cogs import text_translations as cog
from database import db
from services import managed_message_service as managed, managed_rules as rules
from services import community_structure_service as structure, server_operations as ops
from services import text_translations as texts, translator
from tests import test_onboarding as fixtures


def named(name):
    return SimpleNamespace(mention='{' + name + '}')


def row(custom_id):
    return SimpleNamespace(children=[SimpleNamespace(custom_id=custom_id)],
                           to_dict=lambda: {'type': 1, 'components': [{'type': 2, 'custom_id': custom_id}]})


def english(name):
    """The English text with ``{channel}`` instead of links, as in the translations."""
    guild = SimpleNamespace(id=1)
    if name == 'rules':
        with patch.object(rules, 'destination', return_value=named('need-support')):
            return rules.default_copy(guild)
    from services import counting, support_service
    with patch.object(structure, 'channel_link', side_effect=lambda _guild, key: '{' + key + '}'), \
            patch('services.managed_message_service.temporary_voice_board', return_value=named('manage-voice')), \
            patch.object(counting, 'channel', side_effect=lambda _guild, key='counting': named(key)), \
            patch('services.support_area.follow_links', return_value=[{}]), \
            patch('services.ticket_service.mapped', return_value=named('need-support')):
        assert support_service.guide_reference(guild)
        return structure.guide_text(guild)


class CurrentTests(unittest.TestCase):
    def test_every_translation_belongs_to_the_current_english_text(self):
        for name in texts.TEXTS:
            source = english(name)
            for language in texts.LANGUAGES:
                with self.subTest(text=name, language=language):
                    self.assertEqual(
                        texts.load(name, language)[0], texts.fingerprint(source),
                        f'The English #{name} text changed. Make the same change in data/translations/{language}/'
                        f'{name}.md, then set its first line to <!-- english: {texts.fingerprint(source)} -->')

    def test_translations_keep_links_structure_and_button_names(self):
        for name in texts.TEXTS:
            source = english(name)
            for language in texts.LANGUAGES:
                text = texts.load(name, language)[1]
                with self.subTest(text=name, language=language):
                    self.assertEqual(sorted(texts.PLACEHOLDER.findall(text)), sorted(texts.PLACEHOLDER.findall(source)))
                    self.assertEqual(re.findall(r'^#+ \S+', text, re.M)[1:], re.findall(r'^#+ \S+', source, re.M)[1:])
                    self.assertEqual(text.count('\n'), source.count('\n'))
                    for button in ('**Update Profile**', '**Join**', '**➕ Create Voice**', '**Join as a Streamer**',
                                   'Show All Channels', '`m!play`'):
                        self.assertEqual(button in text, button in source, button)
                    self.assertLessEqual(len(text), 3400)

    def test_every_folder_is_a_known_language(self):
        self.assertEqual({path.name for path in texts.ROOT.iterdir()}, set(texts.LANGUAGES))


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp
    add_message = fixtures.OnboardingTests.add_message

    async def asyncSetUp(self):
        managed._locks.clear()
        self.owner = SimpleNamespace(id=42, guild_permissions=discord.Permissions(administrator=True))
        self.guild.owner_id, self.guild.members = 42, [self.owner]
        self.channel = next(c for c in self.guild.text_channels if c.name == 'rules')
        self.channel.overwrites[self.guild.default_role] = discord.PermissionOverwrite(send_messages=False)
        db.set_setting(rules.mapping(self.guild), self.channel.id)
        issue = patch.object(ops, 'public_message_issue', AsyncMock(return_value=None))
        issue.start()
        self.addCleanup(issue.stop)
        off = patch.object(translator, 'require_enabled', AsyncMock(side_effect=translator.TurnedOff('off')))
        self.enabled = off.start()
        self.addCleanup(off.stop)

    def interaction(self, locale='de'):
        result = SimpleNamespace(client=self.bot, guild=self.guild, guild_id=self.guild.id, locale=locale,
                                 user=SimpleNamespace(id=7), shown={})
        result.response = SimpleNamespace(is_done=lambda: False, defer=AsyncMock(),
                                          edit_message=AsyncMock(side_effect=lambda **kw: result.shown.update(kw)))
        result.edit_original_response = AsyncMock(side_effect=lambda **kw: result.shown.update(kw))
        return result

    async def test_member_reads_the_text_in_the_language_of_their_discord(self):
        for name, start in (('guide', '# 📘 GamerHQ Guide'), ('rules', '# 📜 GamerHQ Regeln')):
            interaction = self.interaction()
            await cog.TranslateView(name).children[0].callback(interaction)
            interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            text = interaction.shown['embed'].description
            self.assertTrue(text.startswith(start))
            self.assertNotRegex(text, r'\{[a-z-]+\}')
            self.assertIsNone(interaction.shown['view'])

    async def test_other_languages_choose_from_the_list(self):
        interaction = self.interaction(discord.Locale.american_english)
        await cog.show(interaction, 'rules')
        self.assertNotIn('embed', interaction.shown)
        [choice] = interaction.shown['view'].children
        self.assertEqual([option.value for option in choice.options], list(texts.LANGUAGES))
        choice._values = ['de']
        await choice.callback(interaction)
        self.assertIn('Regeln', interaction.shown['embed'].description)

    async def test_language_of_the_translator_wins_and_its_failure_does_not_matter(self):
        interaction = self.interaction('en-US')
        self.enabled.side_effect = None
        with patch.object(translator, 'call', AsyncMock(return_value={'language': 'de'})):
            self.assertEqual(await texts.preferred(interaction), 'de')
        with patch.object(translator, 'call', AsyncMock(side_effect=RuntimeError('x'))), self.assertLogs(texts.log):
            self.assertIsNone(await texts.preferred(interaction))

    async def test_guide_message_carries_the_button(self):
        view = managed.render(managed.serialize_view(structure.guide_view(self.guild)), guild=self.guild)
        self.assertEqual(view.children[-1].custom_id, 'gamerhq:texts:translate:guide')
        shown = ops.message_view(self.guild, f'central_guide:{self.guild.id}').children
        self.assertEqual(shown[-1].custom_id, 'gamerhq:texts:translate:guide')
        self.assertGreater(len(shown), 1, 'the start buttons stay')

    async def test_rules_get_the_button_once_and_keep_their_text(self):
        draft = await rules.preview(self.guild, self.owner, self.bot)
        message = await rules.confirm(self.guild, self.owner, draft, self.bot, confirmed=True)
        text = message.content
        message.view = None
        self.assertTrue(await texts.ensure_rules_button(self.guild))
        self.assertEqual((message.content, message.view.children[0].custom_id), (text, 'gamerhq:texts:translate:rules'))
        # Discord returns the button; the rules stay verified and are not edited again.
        message.components = [row('gamerhq:texts:translate:rules')]
        edits = message.edits
        self.assertFalse(await texts.ensure_rules_button(self.guild))
        self.assertEqual(message.edits, edits)
        self.assertEqual((await rules.preview(self.guild, self.owner, self.bot))['action'], 'REGISTERED')
        # Any other control still needs a review.
        message.components = [row('other')]
        self.assertFalse(rules.plain(message))
        with self.assertLogs(texts.log):
            self.assertFalse(await texts.ensure_rules_button(self.guild))

    async def test_edited_english_text_is_mentioned(self):
        current = rules.default_copy(self.guild)
        for state, noted in (({'customized': True, 'content': 'x'}, True), ({'content': 'older rules'}, True),
                             ({'content': current}, False), (None, False)):
            with patch.object(managed, 'load', return_value=state):
                self.assertEqual('seitdem geändert' in texts.embed(self.guild, 'rules', 'de').footer.text, noted)


if __name__ == '__main__':
    unittest.main()
