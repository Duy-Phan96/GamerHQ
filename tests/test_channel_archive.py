"""Owner-confirmed archive of merged channels and the pinned #streamer-lounge post."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

import test_onboarding as fixtures
from database import db
from services import channel_archive as archive
from services import community_forums, owner_change_feed as feed, streamer_area as area
from services import structure_adoption_service as structure
from services.server_service import ServerMessageError
from cogs import owner_changelog


class ArchiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixtures.OnboardingTests.setUp(self)
        patcher = patch.object(structure, '_announce', AsyncMock())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.guild.owner_id = 7
        self.owner = SimpleNamespace(id=7)
        self.newbies = self.guild.add_channel('🌱・newbies', self.community)
        self.newbies.overwrites = {self.guild.default_role: discord.PermissionOverwrite(view_channel=True)}
        db.set_setting('managed_channel:1:newbies', self.newbies.id)

    def names(self, draft):
        return [name for name, _, _ in draft['ready']]

    async def test_confirm_hides_keeps_and_undo_restores(self):
        draft = archive.preview(self.guild, self.owner)
        self.assertEqual(self.names(draft), ['newbies'])
        self.assertIn('nothing is deleted', archive.text(draft))
        rights = dict(self.newbies.overwrites)
        names, problems = await archive.archive(self.guild, self.owner, draft)
        self.assertEqual((names, problems), (['🌱・newbies'], []))
        self.assertIn(self.newbies, self.guild.text_channels)
        self.assertEqual(self.newbies.name, 'archived-newbies')
        self.assertEqual(self.newbies.category.name, archive.CATEGORY_NAME)
        for place in (self.newbies, self.newbies.category):
            self.assertIs(place.overwrites_for(self.guild.default_role).view_channel, False)
        self.assertFalse(db.get_setting('managed_channel:1:newbies'))
        self.assertEqual(archive.preview(self.guild, self.owner)['ready'], [])
        change = structure.recent_changes(self.guild)[0]
        self.assertTrue(feed.can_undo(change))
        self.assertIn('newbies', owner_changelog.details(change))
        self.assertIn('Nothing was deleted', feed.render_notice(change))
        with patch.object(self.guild, 'get_member', lambda _: None, create=True):
            await structure.undo_change(self.guild, self.owner, change['id'])
        self.assertEqual(self.newbies.name, '🌱・newbies')
        self.assertIs(self.newbies.category, self.community)
        self.assertEqual(self.newbies.overwrites, rights)
        self.assertEqual(db.get_setting('managed_channel:1:newbies'), str(self.newbies.id))

    async def test_channels_still_in_use_wait(self):
        self.guild.system_channel = self.newbies
        events = self.guild.add_channel('🎉・events', self.community)
        old = self.guild.add_channel('🔴・streamer-events', self.streamers)
        guide = self.guild.add_channel('📖・streamer-guide', self.streamers)
        with patch('services.public_event_cards.records', return_value={'a': {'channelId': old.id}}):
            draft = archive.preview(self.guild, self.owner)
        self.assertEqual(draft['ready'], [])
        self.assertEqual({ident for ident, _ in draft['waiting']}, {self.newbies.id, old.id})
        self.assertNotIn(guide.mention, archive.text(draft))  # Its own channel again since 2026-12-24.
        self.assertIn('Review System Messages', archive.text(draft))
        self.guild.system_channel = events
        self.assertEqual(self.names(archive.preview(self.guild, self.owner)), ['newbies', 'streamer-events'])

    async def test_only_owner_and_only_the_reviewed_channels(self):
        with self.assertRaises(ServerMessageError):
            archive.preview(self.guild, SimpleNamespace(id=-1))
        draft = archive.preview(self.guild, self.owner)
        self.guild.add_channel('community-events', self.community)
        self.guild.add_channel('🎉・events', self.community)
        with self.assertRaisesRegex(ServerMessageError, 'changed since'):
            await archive.archive(self.guild, self.owner, draft)
        self.assertEqual(self.newbies.name, '🌱・newbies')


class LoungeGuideTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def test_guide_and_buttons_go_into_the_existing_pinned_post_once(self):
        lounge = await self.guild.create_forum('💬・streamer-lounge', category=self.streamers)
        db.set_setting('managed_channel:1:streamer-lounge', lounge.id)
        db.set_setting(community_forums.welcome_key(self.guild, area.LOUNGE), '900')
        message = SimpleNamespace(id=900, author=self.guild.me, content='old', components=[])

        async def edit(*, content, view, **_):
            message.content = content
            message.components = [SimpleNamespace(children=list(view.children))]
        message.edit = AsyncMock(side_effect=edit)
        thread = SimpleNamespace(id=900, parent_id=lounge.id, archived=True, edit=AsyncMock(),
                                 fetch_message=AsyncMock(return_value=message))
        guide = self.guild.add_channel('📖・streamer-guide', self.streamers)
        db.set_setting('managed_channel:1:streamer-guide', guide.id)
        with patch.object(self.guild, 'get_thread', lambda _: thread, create=True):
            await area.publish_guide(self.guild)
            await area.publish_guide(self.guild)
        message.edit.assert_awaited_once()
        thread.edit.assert_awaited_once()
        self.assertIn(guide.mention, message.content)
        self.assertEqual([b.label for b in message.components[0].children], ['Find Collab Partners'])
        self.assertTrue(next(iter(guide.messages.values())).content.startswith(area.GUIDE_HEADER))
        self.assertLess(len(message.content), 2000)


if __name__ == '__main__':
    unittest.main()
