"""#pets, #food, #memes-and-clips and the tags added to an existing #hobbies forum."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import channel_layout, community_forums as forums, hobby_channels as hobby
from services.role_service import HOBBY_GROUP, ROLE_GROUPS
from services.server_setup_service import SERVER_BLUEPRINT


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()


class ChannelTests(Base):
    def setUp(self):
        super().setUp()
        self.channels = {}
        self.guild = SimpleNamespace(id=1, get_channel=self.channels.get, text_channels=[])
        for ident, name in enumerate(hobby.CHANNELS, 20):
            channel = MagicMock(spec=discord.TextChannel)
            channel.id, channel.name, channel.topic = ident, name, None
            self.channels[ident] = channel
            db.set_setting(f'managed_channel:1:{name}', ident)
        self.channels[21].topic = 'Written by staff'

    async def ensure(self, send):
        changed, failed = [], []
        with patch('services.server_service.upsert_fixed_message', send), \
                patch('services.channel_change_service.edit', AsyncMock()) as edit, \
                patch.object(channel_layout, 'place_channels', AsyncMock()):
            await hobby.ensure(self.guild, changed, failed)
        return changed, failed, edit

    async def test_posts_once_and_keeps_a_topic_written_by_staff(self):
        self.assertEqual(len(hobby.pending(self.guild)), 4)  # three texts and the placement
        send = AsyncMock(side_effect=lambda channel, *, setting_key, **_: db.set_setting(setting_key, '900'))
        changed, failed, edit = await self.ensure(send)
        self.assertEqual((len(changed), failed, send.await_count), (3, [], 3))
        self.assertEqual([call.args[0].id for call in edit.await_args_list], [20, 22])
        changed, failed, _ = await self.ensure(send)
        self.assertEqual((changed, failed), ([], []))
        db.set_setting(channel_layout.placed_key(self.guild, hobby.MARKER), '1')
        self.assertEqual(hobby.pending(self.guild), [])

    async def test_failure_is_reported_and_offered_again(self):
        send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), 'no'))
        with self.assertLogs('services.hobby_channels', 'WARNING'):
            changed, failed, _ = await self.ensure(send)
        self.assertEqual((changed, len(failed)), ([], 3))
        self.assertEqual(len(hobby.pending(self.guild)), 4)

    def test_texts_are_short_and_name_existing_hobby_tags(self):
        tags = {label for label, _ in forums.TAGS['hobbies']}
        for name, (topic, _, text) in hobby.CHANNELS.items():
            self.assertLessEqual(len(topic), 1024)
            self.assertLess(len(hobby.intro_text(self.guild, name)), 2000)
            self.assertIn(text.rsplit('**', 2)[1], tags)

    def test_template_creates_them_right_below_the_forum(self):
        community = next(c for c in SERVER_BLUEPRINT if c.name == '💬 COMMUNITY')
        names = [c.name.split('・')[1] for c in community.channels]
        self.assertEqual(names[names.index('hobbies') + 1:][:3], list(hobby.CHANNELS))


class TagTests(Base):
    def setUp(self):
        super().setUp()
        self.guild = SimpleNamespace(id=1)
        self.old = [discord.ForumTag(name=label, emoji=emoji) for label, emoji in forums.TAGS['hobbies']
                    if label not in forums.NEW_TAGS['hobbies']]
        for ident, tag in enumerate(self.old, 1):
            tag.id = ident
        self.forum = SimpleNamespace(id=50, available_tags=list(self.old))
        self.forum.edit = AsyncMock(side_effect=self._edit)

    async def _edit(self, *, available_tags, reason):
        self.forum.available_tags = list(available_tags)

    async def run_tags(self):
        changed, failed = [], []
        await forums.ensure_new_tags(self.guild, 'hobbies', self.forum, changed, failed)
        return changed, failed

    async def test_added_once_with_old_ids_kept_and_other_last(self):
        changed, failed = await self.run_tags()
        self.assertEqual((len(changed), failed), (1, []))
        self.assertEqual([t.name for t in self.forum.available_tags], [label for label, _ in forums.TAGS['hobbies']])
        self.assertEqual([t for t in self.forum.available_tags if t.id], self.old)
        # A tag staff deletes afterwards does not come back.
        self.forum.available_tags = list(self.old)
        self.assertEqual(await self.run_tags(), ([], []))
        self.assertEqual(self.forum.edit.await_count, 1)

    async def test_full_forum_is_left_alone(self):
        self.forum.available_tags = [discord.ForumTag(name=f'Own {i}') for i in range(18)]
        changed, failed = await self.run_tags()
        self.assertEqual((changed, len(failed)), ([], 1))
        self.forum.edit.assert_not_awaited()

    def test_new_tags_fit_discord_and_belong_to_a_role(self):
        self.assertLessEqual(len(forums.TAGS['hobbies']), forums.TAG_LIMIT)
        self.assertLessEqual(set(forums.NEW_TAGS['hobbies']), {option.label for option in ROLE_GROUPS[HOBBY_GROUP]})
