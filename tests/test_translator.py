"""Translator channel: /say, buttons, language list and settings; no Discord login, no service."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiohttp
import discord
from aiohttp import web
from skill_runtime.runtime.management_router import SkillManagementConflictError, SkillManagementError

from cogs import translator as cog
from cogs import translator_management as admin
from database import db
from services import translator

VIETNAMESE = 'Tối nay có ai chơi không?'
ENGLISH = 'Is anyone playing tonight?'
LANGUAGES = [{'code': f'l{n}', 'name': f'Language {n}', 'ownName': f'Own {n}'} for n in range(52)] + [
    {'code': 'de', 'name': 'German', 'ownName': 'Deutsch'}, {'code': 'vi', 'name': 'Vietnamese', 'ownName': 'Tiếng Việt'}]
NAMES = [{'code': code, 'name': name, 'ownName': own} for code, name, own in (
    ('en', 'English', 'English'), ('de', 'German', 'Deutsch'), ('tr', 'Turkish', 'Türkçe'),
    ('vi', 'Vietnamese', 'Tiếng Việt'), ('ko', 'Korean', '한국어'), ('zh', 'Chinese (Simplified)', '简体中文'),
    ('zh_hant', 'Chinese (Traditional)', '繁體中文'))]
CONFIG = {'revision': 3, 'channelId': '60', 'maxCharacters': 500, 'cooldownSeconds': 10, 'retentionDays': 30,
          'blockedWords': ''}


def http_error(status=500, kind=discord.HTTPException):
    return kind(SimpleNamespace(status=status, reason='x'), 'x')


class Runtime:
    """Answers like the Translator Skill; ``answers`` replaces single contracts."""

    def __init__(self):
        self.registry = SimpleNamespace(contains=lambda name: name == 'translator')
        self.calls, self.chosen, self.enabled = [], {}, True
        self.state = SimpleNamespace(is_enabled=AsyncMock(side_effect=lambda **_: self.enabled))
        self.answers = {
            'check': lambda p, a: {'ok': True, 'language': self.chosen.get(a)},
            'approve': {'ok': True}, 'record': {'saved': True},
            'languages': {'languages': LANGUAGES, 'frequent': 24},
            'member': lambda p, a: {'language': self.chosen.get(a)},
            'set-language': lambda p, a: self.chosen.update({a: p['language']}) or {'language': p['language']},
            'read': lambda p, a: ({'action': 'translate', 'language': self.chosen[a]} if a in self.chosen
                                  else {'action': 'choose_language'}),
            'delete-request': {'allowed': True, 'author': '7'},
            'forget-messages': {'forgotten': True}, 'forget-member': {'forgotten': True},
            'get-config': {'config': dict(CONFIG)},
            'update-config': lambda p, a: {'config': {**p['config'], 'revision': p['expectedRevision'] + 1}},
        }

    async def call_management(self, *, guild_id, skill_id, contract_id, payload, actor_id=None):
        name = contract_id.removeprefix('translator.').removesuffix('.v1')
        self.calls.append((guild_id, name, payload, actor_id))
        answer = self.answers[name]
        if isinstance(answer, Exception):
            raise answer
        return answer(payload, actor_id) if callable(answer) else answer

    def named(self, name):
        return [call for call in self.calls if call[1] == name]


class Role:
    permissions, managed = discord.Permissions.none(), False

    def __init__(self, ident, name='@everyone'):
        self.id, self.name = ident, name

    def is_default(self):
        return True


class Channel:
    __class__ = discord.TextChannel

    def __init__(self, guild, ident=60, name='talk'):
        self.guild, self.id, self.name, self.mention = guild, ident, name, f'<#{ident}>'
        self.sent, self.deleted, self.edits, self.fail, self.overwrites = [], [], [], None, {}
        self.rights = discord.Permissions.all()

    async def send(self, **kwargs):
        if self.fail:
            raise self.fail
        self.sent.append(kwargs)
        message = SimpleNamespace(id=1000 + len(self.sent))
        message.delete = AsyncMock(side_effect=lambda: self.deleted.append(message.id))
        return message

    def get_partial_message(self, ident):
        return SimpleNamespace(delete=AsyncMock(side_effect=lambda: self.deleted.append(ident)))

    def permissions_for(self, _member):
        return self.rights

    def overwrites_for(self, target):
        return self.overwrites.get(target, discord.PermissionOverwrite())

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        self.overwrites = kwargs['overwrites']


class Interaction:
    def __init__(self, bot, guild, channel, member_id=7, message=None):
        self.client, self.guild, self.guild_id = bot, guild, guild.id
        self.channel, self.channel_id, self.message = channel, channel.id, message
        self.user = SimpleNamespace(
            id=member_id, name='mia', display_name='Mia', display_avatar=SimpleNamespace(url='https://cdn.test/a.png'))
        self.shown, self.removed = {}, False
        self.response = SimpleNamespace(
            defer=AsyncMock(side_effect=self._done), edit_message=AsyncMock(side_effect=self._show),
            send_message=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: self.done)
        self.followup, self.done = SimpleNamespace(send=AsyncMock()), False

    async def _done(self, **_kwargs):
        self.done = True

    async def _show(self, **kwargs):
        self.shown.update(kwargs)

    async def edit_original_response(self, **kwargs):
        self.shown.update(kwargs)

    async def delete_original_response(self):
        self.removed = True

    @property
    def text(self):
        return self.shown.get('content') or ''


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db'),
                        patch.object(translator, 'translate', AsyncMock(return_value=(ENGLISH, 'vi')))):
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        self.runtime = Runtime()
        self.bot = SimpleNamespace(skill_runtime=self.runtime, add_view=lambda view: self.views.append(view))
        self.views = []
        self.guild = self.make_guild(1)
        self.channel = self.guild.get_channel(60)

    def make_guild(self, ident):
        role = Role(ident)
        guild = SimpleNamespace(id=ident, default_role=role, me=Role(99, 'GamerHQ'), roles=[role], categories=[],
                                owner_id=42, onboarding=AsyncMock(return_value=SimpleNamespace(enabled=False)))
        guild.text_channels = [Channel(guild), Channel(guild, 61, 'other')]
        guild.get_channel = lambda cid: next((c for c in guild.text_channels if c.id == cid), None)
        return guild

    def interaction(self, member_id=7, message=None, guild=None):
        guild = guild or self.guild
        return Interaction(self.bot, guild, guild.get_channel(60), member_id, message)

    def posted(self, english=ENGLISH, ident=500):
        return SimpleNamespace(id=ident, embeds=[discord.Embed(description=english)])

    @staticmethod
    async def choose(interaction, view, value):
        view.select._values = [value]
        with patch.object(discord.ui.Select, 'values', [value]):
            await view.select.callback(interaction)


class SayTests(Base):
    async def test_posts_english_with_name_and_picture_and_remembers_the_original(self):
        self.runtime.chosen[7] = 'vi'
        interaction = self.interaction()
        await cog.say(interaction, VIETNAMESE)
        [post] = self.channel.sent
        self.assertEqual(post['embed'].description, ENGLISH)
        self.assertEqual(post['embed'].author.name, 'Mia')
        self.assertEqual(post['embed'].author.icon_url, 'https://cdn.test/a.png')
        self.assertEqual([b.custom_id for b in post['view'].children],
                         ['gamerhq:translator:translate', 'gamerhq:translator:delete'])
        self.assertEqual(post['allowed_mentions'].to_dict(), {'parse': []})
        translator.translate.assert_awaited_once_with(VIETNAMESE, 'en', hint='vi')
        self.assertEqual(self.runtime.named('record'), [
            (1, 'record', {'messageId': '1001', 'original': VIETNAMESE, 'source': 'vi'}, 7)])
        self.assertTrue(interaction.removed)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)

    async def test_every_refusal_is_private_and_gives_the_text_back(self):
        cases = {
            'wrong_channel': ({'channelId': '60'}, '<#60>'), 'no_channel': ({}, 'not set up'),
            'too_long': ({'limit': 500}, '500'), 'cooldown': ({'retryAfter': 8}, '8 seconds'),
            'masked_link': ({}, 'Links'), 'blocked': ({}, 'not allowed'), 'empty': ({}, 'empty'),
        }
        for contract in ('check', 'approve'):
            for reason, (extra, expected) in cases.items():
                with self.subTest(contract=contract, reason=reason):
                    self.runtime.answers['check'] = {'ok': True, 'language': None}
                    self.runtime.answers[contract] = {'ok': False, 'reason': reason, **extra}
                    interaction = self.interaction()
                    await cog.say(interaction, VIETNAMESE)
                    self.assertIn(expected, interaction.text)
                    self.assertIn(VIETNAMESE, interaction.text)
                    self.assertEqual(self.channel.sent, [])

    async def test_service_and_skill_problems_lose_nothing(self):
        for code, expected in (('unreachable', 'not available'), ('busy', 'Many people'), ('engine_failed', 'not available')):
            with self.subTest(code=code):
                translator.translate.side_effect = translator.NotTranslated(code)
                interaction = self.interaction()
                await cog.say(interaction, VIETNAMESE)
                self.assertIn(expected, interaction.text)
                self.assertIn(VIETNAMESE, interaction.text)
        self.runtime.answers['check'] = SkillManagementError('disabled')
        interaction = self.interaction()
        await cog.say(interaction, VIETNAMESE)
        self.assertIn('turned off', interaction.text)
        self.assertIn(VIETNAMESE, interaction.text)
        self.assertEqual(self.channel.sent, [])

    async def test_unclear_language_asks_once_and_then_posts(self):
        def service(_text, _target, hint=None):
            if hint is None:
                raise translator.NotTranslated('language_unclear')
            return ENGLISH, hint
        translator.translate.side_effect = service
        interaction = self.interaction()
        await cog.say(interaction, 'ok gg')
        self.assertIn('ok gg', interaction.text)
        self.assertEqual(self.channel.sent, [])
        answer = self.interaction()
        await self.choose(answer, interaction.shown['view'], 'l3')
        self.assertEqual(self.runtime.chosen, {7: 'l3'})
        self.assertEqual(len(self.channel.sent), 1)
        self.assertEqual(self.runtime.named('record')[0][2]['source'], 'l3')

    async def test_a_message_without_known_author_never_stays(self):
        self.runtime.answers['record'] = SkillManagementError('failed')
        interaction = self.interaction()
        await cog.say(interaction, VIETNAMESE)
        self.assertEqual(self.channel.deleted, [1001])
        self.assertIn(VIETNAMESE, interaction.text)

    async def test_failed_post_and_too_long_english(self):
        self.channel.fail = http_error(403)
        interaction = self.interaction()
        await cog.say(interaction, VIETNAMESE)
        self.assertIn('could not post', interaction.text)
        self.assertEqual(self.runtime.named('record'), [])
        self.channel.fail = None
        translator.translate.return_value = ('a' * 2001, 'zh')
        interaction = self.interaction()
        await cog.say(interaction, '早' * 1000)
        self.assertIn('too long', interaction.text)
        self.assertEqual(self.channel.sent, [])

    async def test_own_text_fits_and_cannot_break_out_of_its_box(self):
        answer = translator.with_own_text('Sorry.', '```' + 'x' * 4000)
        self.assertLessEqual(len(answer), 2000)
        self.assertEqual(answer.count('```'), 2)


class ReadTests(Base):
    async def test_first_click_asks_for_the_language_and_continues(self):
        translator.translate.return_value = ('Spielt heute Abend jemand?', 'en')
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        picker = interaction.shown['view']
        self.assertIsInstance(picker, cog.LanguagePicker)
        answer = self.interaction()
        # German is on the third list.
        for _ in range(2):
            await self.choose(answer, picker, 'more')
        self.assertIn('de', [option.value for option in picker.select.options])
        await self.choose(answer, picker, 'de')
        self.assertEqual(answer.shown['embed'].description, 'Spielt heute Abend jemand?')
        translator.translate.assert_awaited_once_with(ENGLISH, 'de', source='en')
        # The next click does not ask again.
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        self.assertEqual(interaction.shown['embed'].description, 'Spielt heute Abend jemand?')

    async def test_own_language_shows_the_original_without_translating(self):
        self.runtime.answers['read'] = {'action': 'original', 'language': 'vi', 'text': VIETNAMESE}
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        self.assertEqual(interaction.shown['embed'].description, VIETNAMESE)
        self.runtime.answers['read'] = {'action': 'english', 'language': 'en'}
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        self.assertEqual(interaction.shown['embed'].description, ENGLISH)
        translator.translate.assert_not_awaited()

    async def test_answers_are_private_also_when_something_is_down(self):
        self.runtime.chosen[7] = 'de'
        translator.translate.side_effect = translator.NotTranslated('unreachable')
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        self.assertIn('not available', interaction.text)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.runtime.answers['read'] = SkillManagementError('disabled')
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        self.assertIn('turned off', interaction.text)
        interaction = self.interaction(message=SimpleNamespace(id=1, embeds=[]))
        await cog.show_translation(interaction)
        self.assertIn('no text', interaction.text)

    async def test_disabled_skill_stops_writing_and_reading_but_not_deleting(self):
        # The runtime still routes management calls of a disabled Skill.
        self.runtime.chosen[7], self.runtime.enabled = 'de', False
        for action in (lambda i: cog.say(i, VIETNAMESE), cog.show_translation, cog.choose_language):
            interaction = self.interaction(message=self.posted())
            await action(interaction)
            self.assertIn('turned off', interaction.text)
        self.assertEqual((self.runtime.calls, self.channel.sent), ([], []))
        self.assertFalse(await cog.refresh(self.guild, self.bot))
        interaction = self.interaction(message=self.posted())
        await cog.ask_delete(interaction)
        await interaction.shown['view'].confirm.callback(self.interaction())
        self.assertEqual(self.channel.deleted, [500])

    async def test_language_list_keeps_discords_limit_and_reaches_every_language(self):
        seen = []
        for page in range(3):
            options = cog.LanguageSelect(LANGUAGES, 24, page, 'l2').options
            self.assertLessEqual(len(options), 25)
            self.assertEqual(options[-1].value, 'more')
            seen += [option.value for option in options[:-1]]
        self.assertEqual(seen, [row['code'] for row in LANGUAGES])
        self.assertEqual(cog.LanguageSelect(LANGUAGES, 24, 3, None).page, 0)

    async def test_search_finds_names_codes_and_typos(self):
        def codes(query):
            rows, certain = translator.find_languages(NAMES, query)
            return [row['code'] for row in rows], certain

        for query, expected in {
                'Deutsch': 'de', 'german': 'de', 'DE': 'de', ' ger ': 'de', 'tieng viet': 'vi', 'Việt': 'vi',
                'turkce': 'tr', 'TÜRK': 'tr', '한국': 'ko', 'traditional': 'zh_hant'}.items():
            with self.subTest(query):
                self.assertEqual(codes(query), ([expected], True))
        self.assertEqual(codes('chinese'), (['zh', 'zh_hant'], True))
        # Only similar: the member still has to choose.
        for query in ('Vietnamesisch', 'Vietnamse'):
            self.assertEqual(codes(query), (['vi'], False))
        for query in ('xyz', '   '):
            self.assertEqual(codes(query)[0], [])

    async def search(self, picker, query):
        interaction = self.interaction()
        interaction.response.send_modal = AsyncMock()
        await picker.search.callback(interaction)
        [modal] = interaction.response.send_modal.await_args.args
        modal.query._value = query
        answer = self.interaction()
        answer.response.send_message = AsyncMock()
        await modal.on_submit(answer)
        return answer

    async def test_search_continues_with_the_translation(self):
        self.runtime.answers['languages'] = {'languages': NAMES, 'frequent': 24}
        translator.translate.return_value = ('Spielt heute Abend jemand?', 'en')
        interaction = self.interaction(message=self.posted())
        await cog.show_translation(interaction)
        picker = interaction.shown['view']
        # Nothing found: the list stays.
        answer = await self.search(picker, '**xyz**')
        self.assertIn('No language found', answer.response.send_message.await_args.args[0])
        self.assertTrue(answer.response.send_message.await_args.kwargs['ephemeral'])
        self.assertIsInstance(picker.select, cog.LanguageSelect)
        # Several: the member chooses from a short list and can go back.
        await self.search(picker, 'chinese')
        self.assertEqual([option.value for option in picker.select.options], ['zh', 'zh_hant'])
        await picker.everything.callback(self.interaction())
        self.assertIsInstance(picker.select, cog.LanguageSelect)
        self.assertNotIn(picker.everything, picker.children)
        self.assertEqual(self.runtime.named('set-language'), [])
        # One: saved at once.
        answer = await self.search(picker, 'deutsch')
        self.assertEqual(self.runtime.chosen[7], 'de')
        self.assertEqual(answer.shown['embed'].description, 'Spielt heute Abend jemand?')

    async def test_my_language_can_be_changed_any_time(self):
        self.runtime.chosen[7] = 'l1'
        interaction = self.interaction()
        await cog.choose_language(interaction)
        picker = interaction.shown['view']
        self.assertEqual([o.value for o in picker.select.options if o.default], ['l1'])
        answer = self.interaction()
        await self.choose(answer, picker, 'l5')
        self.assertEqual(self.runtime.chosen[7], 'l5')
        self.assertIn('Own 5', answer.text)

    async def test_buttons_are_persistent(self):
        await cog.Translator(self.bot).cog_load()
        self.assertEqual({type(view) for view in self.views}, {cog.PostView, cog.LanguageView})
        self.assertTrue(all(view.is_persistent() for view in self.views))


class DeleteTests(Base):
    async def test_author_deletes_message_and_original_after_confirming(self):
        self.channel.rights = discord.Permissions.none()
        interaction = self.interaction(message=self.posted())
        await cog.ask_delete(interaction)
        self.assertEqual(self.channel.deleted, [])
        answer = self.interaction()
        await interaction.shown['view'].confirm.callback(answer)
        self.assertEqual(self.channel.deleted, [500])
        self.assertEqual(self.runtime.named('forget-messages')[0][2], {'messageIds': ['500']})
        self.assertTrue(all(call[2]['moderator'] is False for call in self.runtime.named('delete-request')))

    async def test_moderator_sees_the_author_and_others_are_refused(self):
        interaction = self.interaction(member_id=8, message=self.posted())
        await cog.ask_delete(interaction)
        self.assertIn('<@7>', interaction.text)
        self.assertIs(self.runtime.named('delete-request')[0][2]['moderator'], True)
        self.runtime.answers['delete-request'] = {'allowed': False, 'author': None}
        interaction = self.interaction(member_id=9, message=self.posted())
        await cog.ask_delete(interaction)
        self.assertIn('Only the person', interaction.text)
        self.assertNotIn('view', interaction.shown)
        # Rights are checked again on the confirmation.
        answer = self.interaction(member_id=9)
        await cog.DeleteView(500).confirm.callback(answer)
        self.assertEqual(self.channel.deleted, [])

    async def test_native_deletes_and_leaving_clean_up_only_their_own_server(self):
        listener = cog.Translator(self.bot)
        await listener.on_raw_message_delete(SimpleNamespace(guild_id=1, channel_id=60, message_id=5))
        await listener.on_raw_bulk_message_delete(SimpleNamespace(guild_id=2, channel_id=60, message_ids=set(range(1, 151))))
        await listener.on_raw_message_delete(SimpleNamespace(guild_id=None, channel_id=1, message_id=5))
        calls = self.runtime.named('forget-messages')
        self.assertEqual([(call[0], len(call[2]['messageIds'])) for call in calls], [(1, 1), (2, 100), (2, 50)])
        await listener.on_member_remove(SimpleNamespace(id=7, guild=self.guild))
        self.assertEqual(self.runtime.named('forget-member'), [(1, 'forget-member', {'memberId': '7'}, None)])
        self.runtime.answers['forget-member'] = SkillManagementError('disabled')
        await listener.on_member_remove(SimpleNamespace(id=7, guild=self.guild))


class ServiceClientTests(unittest.IsolatedAsyncioTestCase):
    async def serve(self, handler):
        app = web.Application()
        app.router.add_post('/v1/translate', handler)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        return f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'

    async def test_request_and_error_codes(self):
        seen = []

        async def handler(request):
            seen.append(await request.json())
            if seen[-1]['text'] == 'unclear':
                return web.json_response({'error': 'language_unclear'}, status=422)
            if seen[-1]['text'] == 'broken':
                return web.Response(text='<html>', status=502)
            return web.json_response({'text': ENGLISH, 'source': 'vi', 'target': 'en'})
        with patch.object(translator, 'SERVICE_URL', await self.serve(handler)):
            self.assertEqual(await translator.translate(VIETNAMESE, 'en', hint='vi'), (ENGLISH, 'vi'))
            self.assertEqual(seen, [{'text': VIETNAMESE, 'target': 'en', 'hint': 'vi'}])
            for text, code in (('unclear', 'language_unclear'), ('broken', 'unreachable')):
                with self.assertRaises(translator.NotTranslated) as caught:
                    await translator.translate(text, 'en')
                self.assertEqual(caught.exception.code, code)
            self.assertFalse(await translator.reachable())

    async def test_unreachable_service_never_logs_the_text(self):
        with patch.object(translator, 'SERVICE_URL', 'http://127.0.0.1:9'), \
                self.assertLogs('services.translator', 'WARNING') as logs:
            with self.assertRaises(translator.NotTranslated) as caught:
                await translator.translate(VIETNAMESE, 'en')
        self.assertEqual(caught.exception.code, 'unreachable')
        self.assertNotIn(VIETNAMESE, '\n'.join(logs.output))


class ManagementTests(Base):
    def setUp(self):
        super().setUp()
        self.publish = AsyncMock()
        for patcher in (patch('services.server_service.upsert_fixed_message', self.publish),
                        patch.object(translator, 'reachable', AsyncMock(return_value=True))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def view(self, **changes):
        return admin.TranslatorView(self.guild, 42, {**CONFIG, **changes})

    def labels(self, view):
        return [child.label for child in view.children if isinstance(child, discord.ui.Button)]

    async def test_every_button_is_in_the_admin_guide(self):
        doc = (Path(__file__).resolve().parents[1] / 'docs' / 'ADMIN_MENUS.md').read_text(encoding='utf-8')
        labels = {*self.labels(self.view()), *self.labels(self.view(channelId=None)),
                  *self.labels(admin.TranslatorChannelConfirmView(self.guild, 42, CONFIG, 60))}
        self.assertEqual([label for label in labels if f'**{label}**' not in doc], [])

    async def test_choosing_a_channel_needs_a_confirmation_and_locks_it(self):
        interaction = self.interaction(member_id=42)
        await self.view(channelId=None).review_channel(interaction, self.channel)
        self.assertEqual(self.runtime.named('update-config'), [])
        self.assertIn('no longer write normal messages', interaction.text)
        self.runtime.answers['get-config'] = {'config': {**CONFIG, 'channelId': None}}
        confirm = admin.TranslatorChannelConfirmView(self.guild, 42, {**CONFIG, 'channelId': None}, 60)
        await confirm.confirm(self.interaction(member_id=42))
        saved = self.runtime.named('update-config')[0]
        self.assertEqual((saved[2]['config']['channelId'], saved[2]['expectedRevision'], saved[3]), ('60', 3, 42))
        everyone = self.channel.overwrites[self.guild.default_role]
        self.assertIs(everyone.send_messages, False)
        self.assertIs(everyone.create_public_threads, False)
        self.assertIs(everyone.use_application_commands, True)
        self.publish.assert_awaited_once()
        self.assertTrue(self.publish.await_args.kwargs['pin'])

    async def test_channels_of_other_features_and_missing_permissions_are_refused(self):
        db.set_setting('managed_channel:1:general', '60')
        db.set_setting('managed_channel:2:rules', '61')
        interaction = self.interaction(member_id=42)
        await self.view().review_channel(interaction, self.channel)
        self.assertIn('**general**', interaction.response.send_message.await_args.args[0])
        other = self.guild.get_channel(61)
        self.assertEqual(admin.channel_problem(self.guild, other), '')
        other.rights = discord.Permissions(view_channel=True)
        self.assertIn('Pin Messages', admin.channel_problem(self.guild, other))
        self.assertIn('no longer exists', admin.channel_problem(self.guild, None))

    async def test_moving_removes_the_old_message_and_names_the_old_channel(self):
        db.set_setting(translator.message_key(self.guild), '900')
        confirm = admin.TranslatorChannelConfirmView(self.guild, 42, CONFIG, 61)
        interaction = self.interaction(member_id=42)
        await confirm.confirm(interaction)
        self.assertEqual(self.channel.deleted, [900])
        self.assertIn('<#60> stays read-only', interaction.text)

    async def test_create_channel_is_read_only_from_the_start_and_happens_once(self):
        async def create(name, **kwargs):
            channel = Channel(self.guild, 70, name)
            channel.overwrites = kwargs['overwrites']
            self.guild.text_channels.append(channel)
            return channel
        self.guild.create_text_channel = AsyncMock(side_effect=create)
        interaction = self.interaction(member_id=42)
        await admin.TranslatorChannelConfirmView(self.guild, 42, CONFIG, None).confirm(interaction)
        kwargs = self.guild.create_text_channel.await_args.kwargs
        self.assertIs(kwargs['overwrites'][self.guild.default_role].send_messages, False)
        self.assertEqual(self.runtime.named('update-config')[0][2]['config']['channelId'], '70')
        # A second "Create Channel" offers the existing one.
        interaction = self.interaction(member_id=42)
        await self.view(channelId=None).review_new(interaction)
        self.assertEqual(interaction.shown['view'].channel_id, 70)

    async def test_new_members_get_the_channel_in_their_list(self):
        state = SimpleNamespace(enabled=True, prompts=[], default_channel_ids={5})
        self.guild.onboarding = AsyncMock(return_value=state)

        async def write(*, default_channels, **_kwargs):
            state.default_channel_ids = {channel.id for channel in default_channels}
        self.guild.edit_onboarding = AsyncMock(side_effect=write)
        self.assertEqual(await admin.open_channel(self.guild, self.channel, CONFIG), '✅ <#60> is ready.')
        self.assertEqual(state.default_channel_ids, {5, 60})
        # Repair Channel writes nothing twice, and a channel nobody can see is left out.
        await admin.open_channel(self.guild, self.channel, CONFIG)
        hidden = self.guild.get_channel(61)
        hidden.rights = discord.Permissions.none()
        await admin.open_channel(self.guild, hidden, CONFIG)
        self.guild.edit_onboarding.assert_awaited_once()
        # Discord refuses: the channel works, and the owner reads what is missing.
        state.default_channel_ids = {5}
        self.guild.edit_onboarding = AsyncMock(side_effect=RuntimeError('boom'))
        self.assertIn('is ready, but it could not be added', await admin.open_channel(self.guild, self.channel, CONFIG))

    async def test_somebody_elses_change_is_never_overwritten(self):
        self.runtime.answers['get-config'] = {'config': {**CONFIG, 'revision': 4}}
        self.guild.create_text_channel = AsyncMock()
        interaction = self.interaction(member_id=42)
        await admin.TranslatorChannelConfirmView(self.guild, 42, CONFIG, None).confirm(interaction)
        self.guild.create_text_channel.assert_not_awaited()
        self.assertIn('Not saved', interaction.text)
        self.runtime.answers['get-config'] = {'config': CONFIG}
        self.runtime.answers['update-config'] = SkillManagementConflictError('changed')
        interaction = self.interaction(member_id=42)
        await admin.TranslatorChannelConfirmView(self.guild, 42, CONFIG, 61).confirm(interaction)
        self.assertIn('Not saved', interaction.text)
        self.assertEqual(self.guild.get_channel(61).edits, [])

    async def test_limits_and_words(self):
        modal = admin.TranslatorLimitsModal(self.guild, 42, CONFIG)
        modal.characters._value, modal.pause._value, modal.days._value = '300', '0', '7'
        interaction = self.interaction(member_id=42)
        with patch('cogs.server.check_admin', AsyncMock(return_value=True)):
            await modal.on_submit(interaction)
            modal.days._value = 'x'
            await modal.on_submit(self.interaction(member_id=42))
            words = admin.TranslatorWordsModal(self.guild, 42, CONFIG)
            words.words._value = 'foo\nbar*'
            await words.on_submit(self.interaction(member_id=42))
        with patch('cogs.server.check_admin', AsyncMock(return_value=False)):
            await modal.on_submit(self.interaction(member_id=8))
        saved = [call[2]['config'] for call in self.runtime.named('update-config')]
        self.assertEqual(len(saved), 2)
        self.assertEqual((saved[0]['maxCharacters'], saved[0]['cooldownSeconds'], saved[0]['retentionDays']), (300, 0, 7))
        self.assertEqual(saved[1]['blockedWords'], 'foo\nbar*')

    async def test_skill_that_does_not_answer(self):
        self.runtime.answers['get-config'] = SkillManagementError('down')
        interaction = self.interaction(member_id=42)
        await admin.open_translator(interaction, self.guild, 42)
        self.assertIn('does not answer', interaction.text)

    async def test_start_updates_the_message_only_when_its_text_changed(self):
        self.assertTrue(await cog.refresh(self.guild, self.bot))
        db.set_setting(translator.message_key(self.guild), '900')
        self.assertFalse(await cog.refresh(self.guild, self.bot))
        self.runtime.answers['get-config'] = {'config': {**CONFIG, 'retentionDays': 7}}
        self.assertTrue(await cog.refresh(self.guild, self.bot))
        self.assertIn('7 days', self.publish.await_args.kwargs['content'])
        self.assertFalse(await cog.refresh(self.guild, SimpleNamespace(skill_runtime=None)))


if __name__ == '__main__':
    unittest.main()
