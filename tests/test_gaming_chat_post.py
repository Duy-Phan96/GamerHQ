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
        self.assertIn('Find teammates', await post.pending(self.guild, self.bot))
        changed, failed = [], []
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.assertEqual(failed, [])
        self.assertEqual(len(self.posts), 1)
        created = self.posts[0]
        self.assertEqual((created['channelId'], created['schedule']['type']), (50, 'daily'))
        self.assertIn('<#60>', created['content'])
        self.assertIsNone(await post.pending(self.guild, self.bot))
        # Owner deletes the post later: never recreated.
        self.posts.clear()
        await post.ensure(self.guild, self.bot, 7, changed, failed)
        self.assertEqual(self.posts, [])

    async def test_existing_post_in_channel_is_adopted(self):
        self.posts.append({'id': 'mine', 'channelId': 50, 'name': 'Custom'})
        changed = []
        await post.ensure(self.guild, self.bot, 7, changed, [])
        self.assertEqual((len(self.posts), changed), (1, []))
        self.assertEqual(db.get_setting(post.setting_key(self.guild)), 'mine')

    async def test_disabled_skill_or_missing_channel_does_nothing(self):
        self.runtime.status.return_value = SimpleNamespace(installed=True, enabled=False)
        await post.ensure(self.guild, self.bot, 7, [], [])
        self.assertIsNone(await post.pending(self.guild, self.bot))
        self.runtime.call_management.assert_not_awaited()

    async def test_failure_is_reported_not_raised(self):
        self.runtime.call_management.side_effect = RuntimeError('down')
        failed = []
        await post.ensure(self.guild, self.bot, 7, [], failed)
        self.assertTrue(failed[0].startswith('[GAMING CHAT]'))
