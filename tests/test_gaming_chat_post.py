from pathlib import Path
import tempfile
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from database import db
from services import gaming_chat_post as post


class GamingChatPostTests(unittest.IsolatedAsyncioTestCase):
    """Owner wish 2026-12-17: one daily "Find teammates" post in #gaming-chat."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.guild = SimpleNamespace(id=1, owner_id=7)
        self.channel = SimpleNamespace(id=50, name='💬・gaming-chat')
        self.posts = []

        async def call(**kw):
            if kw['contract_id'] == post.LIST_API:
                return MappingProxyType({'posts': tuple(MappingProxyType(p) for p in self.posts)})
            if kw['contract_id'] == post.GET_API:
                found = next((p for p in self.posts if p['id'] == kw['payload']['postId']), None)
                if found is None:
                    raise LookupError('not found')
                return MappingProxyType({'post': MappingProxyType(found)})
            if kw['contract_id'] == post.UPDATE_API:
                found = next(p for p in self.posts if p['id'] == kw['payload']['postId'])
                found.update(kw['payload'])
                return MappingProxyType({'post': MappingProxyType(found)})
            created = dict(kw['payload'], id='p1')
            self.posts.append(created)
            return MappingProxyType({'post': MappingProxyType(created)})
        self.runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True)),
            call_management=AsyncMock(side_effect=call))
        self.bot = SimpleNamespace(skill_runtime=self.runtime)
        channels = {'gaming-chat': self.channel, 'choose-your-games': SimpleNamespace(id=60)}
        self.core = patch('services.community_structure_service.core_channel',
                          side_effect=lambda guild, name: channels.get(name))
        self.core.start()

    def tearDown(self):
        self.core.stop()
        self.patch.stop()
        self.tmp.cleanup()

    async def test_creates_once_daily_and_preview_note_disappears(self):
        self.assertIn('Find teammates', ' '.join(await post.pending(self.guild, self.bot)))
        changed, failed = [], []
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.assertEqual(failed, [])
        self.assertEqual(len(self.posts), 1)
        created = self.posts[0]
        self.assertEqual((created['channelId'], created['schedule']['type']), (50, 'daily'))
        self.assertIn('<#60>', created['content'])
        self.assertEqual(await post.pending(self.guild, self.bot), [])
        # Owner deletes the post later: never recreated.
        self.posts.clear()
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.assertEqual(self.posts, [])

    async def test_unedited_old_text_is_refreshed_owner_edit_is_kept(self):
        old = next(iter(post._previous_contents(self.guild)))
        self.posts.append({'id': 'p9', 'channelId': 50, 'name': 'Find teammates', 'content': old,
                           'schedule': dict(post.SCHEDULE), 'active': True})
        db.set_setting(post.setting_key(self.guild), 'p9')
        changed, failed = [], []
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.assertEqual(failed, [])
        self.assertEqual(self.posts[0]['content'], post.content(self.guild))
        self.assertIn('what exactly you want to play', self.posts[0]['content'])
        self.posts[0]['content'] = 'My own words'
        await post.ensure(self.guild, self.bot, 7, [], [])
        self.assertEqual(self.posts[0]['content'], 'My own words')

    async def test_existing_post_in_channel_is_adopted(self):
        self.posts.append({'id': 'mine', 'channelId': 50, 'name': 'Custom'})
        changed = []
        await post.ensure(self.guild, self.bot, 7, changed, [])
        self.assertEqual((len(self.posts), changed), (1, []))
        self.assertEqual(db.get_setting(post.setting_key(self.guild)), 'mine')

    async def test_disabled_skill_or_missing_channel_does_nothing(self):
        self.runtime.status.return_value = SimpleNamespace(installed=True, enabled=False)
        await post.ensure(self.guild, self.bot, 7, [], [])
        self.assertEqual(await post.pending(self.guild, self.bot), [])
        self.runtime.call_management.assert_not_awaited()

    async def test_failure_is_reported_not_raised(self):
        self.runtime.call_management.side_effect = RuntimeError('down')
        failed = []
        await post.ensure(self.guild, self.bot, 7, [], failed)
        self.assertTrue(failed[0].startswith('[GAMING CHAT]'))


class GamingChatPlacementTests(unittest.IsolatedAsyncioTestCase):
    """Owner wish 2026-12-17: #gaming-chat belongs in COMMUNITY after #general."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        db.set_setting('gaming_chat_post:1', 'p1')  # post already exists
        general = SimpleNamespace(id=10, name='💬・general', position=3)
        self.community = SimpleNamespace(id=2, name='💬 COMMUNITY', text_channels=[general])
        self.games = SimpleNamespace(id=3, name='🎮 GAMES', text_channels=[])
        self.channel = SimpleNamespace(id=50, name='💬・gaming-chat', category=self.games, edit=AsyncMock())
        self.guild = SimpleNamespace(id=1, owner_id=7)
        self.bot = SimpleNamespace(skill_runtime=None)
        self.patches = [
            patch('services.community_structure_service.core_channel', side_effect=lambda g, n: self.channel if n == 'gaming-chat' else None),
            patch('services.community_structure_service.core_category', side_effect=lambda g, n: self.community if n == 'community' else None),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.patch.stop()
        self.tmp.cleanup()

    async def test_games_copy_moves_after_general(self):
        self.assertEqual(await post.pending(self.guild, self.bot),
                         ['Gaming chat: move #gaming-chat to COMMUNITY (after #general)'])
        changed, failed = [], []
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.channel.edit.assert_awaited_once()
        options = self.channel.edit.await_args.kwargs
        self.assertEqual((options['category'], options['position'], options['sync_permissions']), (self.community, 4, False))
        self.assertEqual((failed, len(changed)), ([], 1))

    async def test_owner_placement_elsewhere_is_kept(self):
        self.channel.category = SimpleNamespace(id=9, name='🎉 LOUNGE')
        self.assertEqual(await post.pending(self.guild, self.bot), [])
        await post.ensure(self.guild, self.bot, 7, [], [])
        self.channel.edit.assert_not_awaited()

    async def test_already_in_community_is_untouched(self):
        self.channel.category = self.community
        await post.ensure(self.guild, self.bot, 7, [], [])
        self.channel.edit.assert_not_awaited()

    async def test_move_failure_is_reported(self):
        self.channel.edit.side_effect = RuntimeError('forbidden')
        failed = []
        await post.ensure(self.guild, self.bot, 7, [], failed)
        self.assertIn('could not be moved', failed[0])
