from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import community_forums as forums, forum_buttons as buttons


def interaction(member=True):
    user = MagicMock(spec=discord.Member) if member else SimpleNamespace()
    return SimpleNamespace(guild=SimpleNamespace(id=1), user=user,
                           response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock()))


class ForumButtonTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.forum = MagicMock(spec=discord.ForumChannel)
        self.forum.id, self.forum.threads = 50, []
        self.forum.available_tags = [discord.ForumTag(name=label, emoji=emoji) for label, emoji in forums.TAGS['hobbies']]
        self.forum.default_reaction_emoji = '👍'
        self.message = SimpleNamespace(author=SimpleNamespace(id=9), content='old', components=[])
        self.message.edit = AsyncMock(side_effect=self._edit)
        self.thread = SimpleNamespace(id=900, parent_id=50, archived=False,
                                      flags=SimpleNamespace(pinned=True), edit=AsyncMock(),
                                      fetch_message=AsyncMock(return_value=self.message))
        self.guild = SimpleNamespace(id=1, me=SimpleNamespace(id=9),
                                     get_channel=lambda i: self.forum if i == 50 else None,
                                     get_thread=lambda i: self.thread if i == 900 else None)
        db.set_setting('managed_channel:1:hobbies', '50')
        db.set_setting(forums.welcome_key(self.guild, 'hobbies'), '900')

    async def _edit(self, content, view, allowed_mentions):
        self.message.content = content
        self.message.components = [SimpleNamespace(children=[SimpleNamespace(custom_id=i.custom_id)
                                                            for i in view.children])]

    async def test_existing_welcome_post_gets_buttons_once(self):
        self.assertEqual(len(forums.pending(self.guild)), 1)
        changed, failed = [], []
        await forums.ensure_starters(self.guild, changed, failed)
        self.assertEqual((len(changed), failed), (1, []))
        self.assertEqual(self.message.content, forums.WELCOME['hobbies'][2])
        self.assertEqual(forums.pending(self.guild), [])
        self.forum.create_thread.assert_not_called()
        again = []
        await forums.ensure_starters(self.guild, again, failed)
        self.assertEqual((again, failed), ([], []))
        self.assertEqual(self.message.edit.await_count, 1)

    async def test_foreign_or_unreachable_post_is_never_edited_and_stays_pending(self):
        self.message.author.id = 5
        failed = []
        await forums.ensure_starters(self.guild, [], failed)
        self.assertEqual(len(failed), 1)
        self.message.edit.assert_not_awaited()
        self.thread.fetch_message.side_effect = discord.NotFound(MagicMock(status=404), 'x')
        await forums.ensure_starters(self.guild, [], failed)
        self.assertEqual(len(failed), 2)
        self.assertEqual(len(forums.pending(self.guild)), 1)

    async def test_views_are_persistent_with_unique_ids(self):
        views = [view() for view in buttons.VIEWS.values()]
        self.assertTrue(all(view.is_persistent() for view in views))
        ids = [item.custom_id for view in views for item in view.children]
        self.assertEqual(len(ids), len(set(ids)))
        for name, view in zip(buttons.VIEWS, views):
            for item in view.children:
                self.assertIn(f'**{item.label}**', forums.WELCOME[name][2])

    def test_ideas_only_use_existing_tags(self):
        for name, ideas in buttons.IDEAS.items():
            self.assertLessEqual(set(ideas), {label for label, _ in forums.TAGS[name]})
        self.assertIn('**Music**', buttons.idea_text('hobbies', ['Music']))

    def test_posts_match_tags_and_skip_welcome_and_archived(self):
        def post(ident, tag, last, archived=False):
            return SimpleNamespace(id=ident, archived=archived, last_message_id=last,
                                   applied_tags=[SimpleNamespace(name=tag)])
        self.forum.threads = [post(900, 'Music', 99), post(1, 'Music', 5), post(2, 'Books', 8),
                              post(3, 'Travel', 9), post(4, 'Music', 10, archived=True)]
        self.assertEqual([p.id for p in buttons.matching_posts(self.guild, ['Music', 'Books'])], [2, 1])

    async def test_posts_button_answers_privately(self):
        view, call = buttons.HobbiesView(), interaction()
        with patch.object(buttons, 'my_hobbies', return_value=[]):
            await view.posts.callback(call)
        self.assertIn('Choose My Hobbies', call.response.send_message.await_args.args[0])
        call = interaction()
        with patch.object(buttons, 'my_hobbies', return_value=['Music']), \
             patch.object(buttons, 'matching_posts', return_value=[SimpleNamespace(mention='<#7>')]):
            await view.posts.callback(call)
        self.assertIn('<#7>', call.response.send_message.await_args.args[0])
        self.assertTrue(call.response.send_message.await_args.kwargs['ephemeral'])

    async def test_choose_opens_only_hobbies(self):
        from services.role_service import HOBBY_GROUP
        with patch('cogs.roles.PreferenceEntryView.open_panel', AsyncMock()) as panel:
            await buttons.HobbiesView().choose.callback(interaction())
        self.assertEqual(panel.await_args.args[1], HOBBY_GROUP)

    async def test_discussion_buttons_open_existing_forms(self):
        view, call = buttons.DiscussionsView(), interaction()
        await view.suggestion.callback(call)
        from cogs.suggestions import SuggestionModal
        self.assertIsInstance(call.response.send_modal.await_args.args[0], SuggestionModal)
        with patch('cogs.event_manager.open_event_request', AsyncMock()) as form:
            await view.event.callback(call)
        form.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
