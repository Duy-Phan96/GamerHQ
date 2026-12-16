from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import community_forums as forums


class Thread:
    def __init__(self, ident, parent_id):
        self.id, self.parent_id = ident, parent_id
        self.flags = SimpleNamespace(pinned=False)
        self.edit = AsyncMock(side_effect=self._edit)

    async def _edit(self, pinned=None, reason=None):
        self.flags.pinned = pinned


class StarterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.threads = {}
        self.guild = SimpleNamespace(id=1, get_thread=lambda i: self.threads.get(i),
                                     fetch_channel=AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), 'x')))
        tags = [SimpleNamespace(name='Movies & TV', moderated=False), SimpleNamespace(name='Other', moderated=False)]
        self.forum = SimpleNamespace(id=50, default_reaction_emoji=None, available_tags=tags)
        self.forum.edit = AsyncMock(return_value=None)
        self.forum.create_thread = AsyncMock(side_effect=self._create)

    async def _create(self, **kwargs):
        thread = Thread(900 + len(self.threads), 50)
        self.threads[thread.id] = thread
        self.kwargs = kwargs
        return SimpleNamespace(thread=thread, message=None)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    async def test_sets_reaction_creates_one_pinned_welcome_post_with_tag(self):
        changed, failed = [], []
        await forums.ensure_starter(self.guild, 'hobbies', self.forum, changed, failed)
        self.assertEqual(failed, [])
        self.forum.edit.assert_awaited_once()
        self.assertEqual(self.forum.edit.await_args.kwargs['default_reaction_emoji'], '👍')
        self.assertEqual([t.name for t in self.kwargs['applied_tags']], ['Other'])
        thread = self.threads[900]
        self.assertTrue(thread.flags.pinned)
        self.forum.default_reaction_emoji = '👍'
        await forums.ensure_starter(self.guild, 'hobbies', self.forum, [], [])
        self.assertEqual(self.forum.create_thread.await_count, 1)
        self.assertEqual(self.forum.edit.await_count, 1)

    async def test_custom_reaction_is_kept_and_failure_is_reported(self):
        self.forum.default_reaction_emoji = '🔥'
        self.forum.create_thread = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), 'no'))
        failed = []
        await forums.ensure_starter(self.guild, 'discussions', self.forum, [], failed)
        self.forum.edit.assert_not_awaited()
        self.assertTrue(failed)
        self.assertIsNone(db.get_setting(forums.welcome_key(self.guild, 'discussions')))

    async def test_deleted_welcome_post_is_recreated_once(self):
        db.set_setting(forums.welcome_key(self.guild, 'hobbies'), '777')
        await forums.ensure_starter(self.guild, 'hobbies', self.forum, [], [])
        self.assertEqual(self.forum.create_thread.await_count, 1)
        self.assertEqual(db.get_setting(forums.welcome_key(self.guild, 'hobbies')), '900')
