"""Collab search cards: access, one card per streamer, interest and closing (offline fakes)."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import streamer_area as area
from services import streamer_collab as collab
from tests import test_onboarding as fixtures

VALUES = collab.payload('3', '2', ['de', 'en'], 'Valorant', 'Ranked nights @everyone')


class CollabTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixtures.OnboardingTests.setUp(self)
        db.set_setting('managed_role:1:streamer', '95')
        self.posts = {}
        self.guild.owner_id = 1
        self.forum = MagicMock(spec=discord.ForumChannel)
        self.forum.available_tags = [SimpleNamespace(name='Setup'), SimpleNamespace(name='Collab')]
        self.forum.create_thread = AsyncMock(side_effect=self.create)
        self.owner, self.other = self.member(60, 'Ann'), self.member(61, 'Ben')
        self.outsider = self.member(62, 'Cid', streamer=False)
        self.guild.members = [self.owner, self.other, self.outsider]
        for patcher in (patch.object(area, 'forum', lambda guild: self.forum),
                        patch.object(self.guild, 'get_thread', self.posts.get, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def member(self, user_id, name, streamer=True):
        if streamer:
            db.set_setting(area.card_key(1, user_id), json.dumps({
                'link': f'https://twitch.tv/{name}', 'languages': ['de', 'en']}))
        roles = [SimpleNamespace(id=95 if streamer else 5, managed=False, is_default=lambda: False,
                                 permissions=discord.Permissions.none())]
        return SimpleNamespace(id=user_id, display_name=name, mention=f'<@{user_id}>', guild=self.guild, roles=roles)

    async def create(self, **kwargs):
        thread_id = 900 + len(self.posts)
        message = SimpleNamespace(id=thread_id, edit=AsyncMock(), jump_url='url')
        thread = SimpleNamespace(id=thread_id, archived=False, edit=AsyncMock(), send=AsyncMock(),
                                 message=message, fetch_message=AsyncMock(return_value=message))
        self.posts[thread_id] = thread
        return SimpleNamespace(thread=thread, message=message)

    async def test_card_is_a_tagged_lounge_post_and_updates_in_place(self):
        await collab.save(self.guild, self.owner, VALUES)
        sent = self.forum.create_thread.await_args.kwargs
        self.assertEqual([tag.name for tag in sent['applied_tags']], ['Collab'])
        for part in ('Team of 3 streamers', '2 weeks', 'Valorant', '🇩🇪 German · 🇬🇧 English'):
            self.assertIn(part, sent['content'])
        self.assertNotIn('@everyone', sent['embed'].description)
        self.assertEqual([item.label for item in sent['view'].children],
                         ["I'm Interested", 'Close Search', 'Stream'])
        await collab.toggle_interest(self.guild, self.other, 900)
        await collab.save(self.guild, self.owner, {**VALUES, 'team': '5+'})
        self.forum.create_thread.assert_awaited_once()
        card = collab.load(1, 60)
        self.assertEqual((card['team'], card['interested']), ('5+', [61]))

    async def test_needs_role_and_streamer_card(self):
        with self.assertRaises(PermissionError):
            await collab.save(self.guild, self.outsider, VALUES)
        db.set_setting(area.card_key(1, 60), '')
        with self.assertRaisesRegex(ValueError, 'Streamer Card first'):
            await collab.save(self.guild, self.owner, VALUES)
        self.forum.create_thread.assert_not_awaited()

    async def test_interest_toggles_and_pings_the_owner_once(self):
        await collab.save(self.guild, self.owner, VALUES)
        with self.assertRaises(PermissionError):
            await collab.toggle_interest(self.guild, self.outsider, 900)
        with self.assertRaisesRegex(ValueError, 'your own'):
            await collab.toggle_interest(self.guild, self.owner, 900)
        self.posts[900].archived = True
        results = [await collab.toggle_interest(self.guild, self.other, 900) for _ in range(3)]
        self.assertEqual(results, [True, False, True])
        self.posts[900].edit.assert_awaited()
        self.posts[900].send.assert_awaited_once()
        self.assertEqual(self.posts[900].send.await_args.kwargs['allowed_mentions'].users, [self.owner])
        embed = self.posts[900].message.edit.await_args.kwargs['embed']
        self.assertEqual(embed.fields[-1].value, '<@61>')

    async def test_only_owner_or_staff_close_and_a_new_card_starts_fresh(self):
        await collab.save(self.guild, self.owner, VALUES)
        with self.assertRaises(PermissionError):
            await collab.close(self.guild, 900, self.other)
        self.other.roles[0].permissions = discord.Permissions(manage_messages=True)
        await collab.close(self.guild, 900, self.other)
        closed = self.posts[900].message.edit.await_args.kwargs
        self.assertIn('Search closed', closed['content'])
        self.assertEqual([item.label for item in closed['view'].children], ['Stream'])
        self.assertEqual(closed['embed'].fields[-1].value, 'Nobody')
        self.assertTrue(self.posts[900].edit.await_args.kwargs['name'].startswith('✅ Closed: Ann'))
        with self.assertRaisesRegex(ValueError, 'closed'):
            await collab.toggle_interest(self.guild, self.other, 900)
        await collab.save(self.guild, self.owner, VALUES)
        self.assertEqual(collab.load(1, 60)['thread_id'], 901)
        with self.assertRaisesRegex(ValueError, 'closed'):
            await collab.close(self.guild, 900, self.owner)  # The old post cannot close the new card.

    async def test_owner_without_role_closes_the_card(self):
        await collab.save(self.guild, self.owner, VALUES)
        self.owner.roles = []
        with self.assertRaisesRegex(ValueError, 'no longer available'):
            await collab.toggle_interest(self.guild, self.other, 900)
        self.assertIsNone(collab.load(1, 60))

    async def test_deleted_post_is_replaced(self):
        await collab.save(self.guild, self.owner, VALUES)
        self.posts[900].fetch_message.side_effect = discord.NotFound(SimpleNamespace(status=404, reason=''), '')
        await collab.save(self.guild, self.owner, VALUES)
        self.assertEqual(collab.load(1, 60)['thread_id'], 901)

    async def test_form_opens_prefilled_and_submits(self):
        def interaction(member):
            item = MagicMock(guild=self.guild, guild_id=1, user=member)
            for method in (item.response, item.followup):
                method.send = method.send_message = method.send_modal = method.defer = AsyncMock()
            item.response.send_modal, item.response.send_message = AsyncMock(), AsyncMock()
            return item
        refused = interaction(self.outsider)
        await area.StreamerGuideView().collab.callback(refused)
        refused.response.send_modal.assert_not_awaited()
        await collab.save(self.guild, self.owner, VALUES)
        opened = interaction(self.owner)
        await area.StreamerGuideView().collab.callback(opened)
        modal = opened.response.send_modal.await_args.args[0]
        modal.to_dict()
        self.assertEqual(modal.games.component.default, 'Valorant')
        self.assertEqual([o.value for o in modal.team.component.options if o.default], ['3'])
        self.assertEqual({o.value for o in modal.languages.component.options if o.default}, {'de', 'en'})
        self.assertLessEqual(len(modal.children), 5)
        modal.languages.component._values = ['en', 'de']
        modal.team.component._values, modal.length.component._values = ['4'], ['any']
        for name in ('games', 'idea'):
            getattr(modal, name).component._value = 'New'
        await modal.on_submit(opened)
        self.assertIn('✅', opened.followup.send.await_args.args[0])
        card = collab.load(1, 60)
        self.assertEqual((card['team'], card['languages']), ('4', ['de', 'en']))
        fresh = collab.CollabModal(1, 61, None, ('fr',))  # A new card suggests the Streamer Card language.
        self.assertEqual([o.value for o in fresh.languages.component.options if o.default], ['fr'])

    async def test_project_language_wins_over_the_streamer_card(self):
        await collab.save(self.guild, self.owner, {**VALUES, 'languages': ['fr']})
        sent = self.forum.create_thread.await_args.kwargs['content']
        self.assertIn('🇫🇷 French', sent)
        self.assertNotIn('German', sent)

    def test_views_fit_discord(self):
        self.assertTrue(collab.CollabCardView().is_persistent())
        self.assertLess(len(area.guide_text(self.guild)), 2000)
        with self.assertRaises(ValueError):
            collab.payload('9', '2', ['en'], 'x', 'x')
        with self.assertRaisesRegex(ValueError, 'language'):
            collab.payload('3', '2', [], 'x', 'x')


if __name__ == '__main__':
    unittest.main()
