"""The weekly game night vote in #discussions: one vote per member, counts only, one result per week."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import suggestions
from database import db
from services import community_forums as forums, game_vote, game_vote_post as post
from services.server_service import ServerMessageError

WEEK = 7 * 86_400
JOINED = datetime(2026, 12, 2, tzinfo=timezone.utc)


def not_found():
    return discord.NotFound(MagicMock(status=404), "gone")


class GameVoteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(self.tmp.name) / "t.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.library = [{"id": number, "name": f"Game {number:02}", "aliases_json": '["Alias %02d"]' % number}
                        for number in range(1, 31)]
        games = patch.object(db, "get_selector_games", side_effect=lambda: list(self.library))
        games.start()
        self.addCleanup(games.stop)

        self.message = SimpleNamespace(author=SimpleNamespace(id=9), content="", components=[])
        self.message.edit = AsyncMock(side_effect=self._edit)
        self.thread = SimpleNamespace(id=900, parent_id=50, archived=False, edit=AsyncMock(), send=AsyncMock(),
                                      fetch_message=AsyncMock(return_value=self.message))
        self.forum = MagicMock(spec=discord.ForumChannel)
        self.forum.id = 50
        self.forum.available_tags = [SimpleNamespace(name="Gaming", moderated=False),
                                     SimpleNamespace(name="Polls", moderated=False)]
        self.forum.create_thread = AsyncMock(side_effect=self._create)
        self.people = {}
        self.guild = SimpleNamespace(id=1, me=SimpleNamespace(id=9), get_member=self.people.get,
                                     get_channel=lambda i: self.forum if i == 50 else None,
                                     get_thread=lambda i: self.thread if i == 900 else None,
                                     fetch_channel=AsyncMock(side_effect=not_found()))
        self.member, self.other = self.person(70001), self.person(88001)
        db.set_setting("managed_channel:1:discussions", "50")

    def person(self, ident):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.joined_at = ident, self.guild, JOINED
        self.people[ident] = member
        return member

    async def _edit(self, content, view, allowed_mentions):
        self.message.content = content
        self.message.components = [SimpleNamespace(children=list(view.children))]

    async def _create(self, *, content, view, **_):
        await self._edit(content, view, None)
        return SimpleNamespace(thread=self.thread)

    async def ensure(self):
        changed, failed = [], []
        await post.ensure(self.guild, changed, failed)
        return changed, failed

    def next_week(self):
        return patch.object(game_vote.time, "time", return_value=time.time() + WEEK)

    def interaction(self):
        return SimpleNamespace(guild=self.guild, user=self.member, response=SimpleNamespace(
            send_message=AsyncMock(), edit_message=AsyncMock(), send_modal=AsyncMock()))

    async def pick(self, view, game):
        view.selector._values = [str(game)]
        await view.choose(self.interaction())

    async def test_votes_of_members_who_left_do_not_count(self):
        game_vote.vote(self.other, 1)
        self.assertEqual(game_vote.counts(self.guild)[1], 1)
        self.other.joined_at = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.assertEqual(game_vote.counts(self.guild)[1], 0)
        game_vote.forget(self.guild.id, self.other.id)
        self.assertIsNone(game_vote.own(self.other))

    async def test_a_new_week_starts_empty_and_the_team_hears_once(self):
        channel = SimpleNamespace(send=AsyncMock())
        with patch.object(suggestions, "inbox", return_value=channel) as inbox:
            self.assertFalse(await game_vote.report(self.guild))
            game_vote.vote(self.member, 1)
            game_vote.vote(self.other, 1)
            self.assertFalse(await game_vote.report(self.guild))  # the week is not over
            with self.next_week():
                inbox.side_effect = ServerMessageError("not ready")
                with self.assertRaises(ServerMessageError):
                    await game_vote.report(self.guild)
                inbox.side_effect = None
                self.assertTrue(await game_vote.report(self.guild))
                self.assertFalse(await game_vote.report(self.guild))
                self.assertEqual((sum(game_vote.counts(self.guild).values()), game_vote.own(self.member)), (0, None))
                self.assertEqual(game_vote.last(self.guild), {"games": [1], "votes": 2})
        text = channel.send.await_args.args[0]
        self.assertIn("with 2 votes", text)
        self.assertNotIn(str(self.member.id), text)

    async def test_a_week_without_votes_is_silent(self):
        await self.ensure()
        game_vote.vote(self.member, 1)
        game_vote.vote(self.member, None)
        with self.next_week(), patch.object(suggestions, "inbox") as inbox:
            self.assertFalse(await game_vote.report(self.guild))
            await post.refresh(self.guild)
            inbox.assert_not_called()
        self.thread.send.assert_not_awaited()

    async def test_apply_template_creates_the_post_once(self):
        self.assertEqual(len(post.pending(self.guild)), 1)
        changed, failed = await self.ensure()
        self.assertEqual((len(changed), failed), (1, []))
        options = self.forum.create_thread.await_args.kwargs
        self.assertEqual(options["applied_tags"][0].name, "Polls")
        self.assertEqual(post.pending(self.guild), [])
        self.assertEqual(await self.ensure(), ([], []))
        self.forum.create_thread.assert_awaited_once()
        self.message.edit.assert_not_awaited()

    async def test_deleted_post_is_offered_again_and_recreated(self):
        await self.ensure()
        game_vote.vote(self.member, 1)
        self.thread.fetch_message.side_effect = not_found()
        await post.refresh(self.guild)
        self.assertEqual(len(post.pending(self.guild)), 1)
        self.forum.create_thread.assert_awaited_once()  # only Apply Template creates
        await self.ensure()
        self.assertEqual(self.forum.create_thread.await_count, 2)

    async def test_no_post_without_the_forum_or_when_it_is_foreign(self):
        await self.ensure()
        self.message.author.id = 5
        game_vote.vote(self.member, 1)
        await post.refresh_safely(self.guild)
        self.message.edit.assert_not_awaited()
        db.set_setting("managed_channel:1:discussions", "")
        db.set_setting(forums.welcome_key(self.guild, post.NAME), "")
        self.assertEqual((await self.ensure(), post.pending(self.guild)), (([], []), []))

    async def test_vote_change_and_removal_update_the_post(self):
        await self.ensure()
        call = self.interaction()
        await post.open_picker(call)
        sent = call.response.send_message.await_args.kwargs
        self.assertTrue(sent["ephemeral"])
        view = sent["view"]
        await self.pick(view, 3)
        self.assertIn("1. **Game 03** · 1 vote", self.message.content)
        self.assertNotIn(str(self.member.id), self.message.content)
        await self.pick(view, 3)
        self.assertEqual(self.message.edit.await_count, 1)  # nothing changed, no second edit
        await self.pick(view, 4)
        self.assertNotIn("Game 03", self.message.content)
        self.assertIn("Game 04", view.content())
        self.thread.archived = True
        await view.remove.callback(self.interaction())
        self.thread.edit.assert_awaited_once()  # an archived post is reopened for the edit
        self.assertIn("No votes yet", self.message.content)
        self.assertIsNone(game_vote.own(self.member))

    async def test_a_removed_game_cannot_be_voted_for(self):
        view = post.PickerView(self.member)
        self.library.pop(0)
        await self.pick(view, 1)
        self.assertIsNone(game_vote.own(self.member))
        self.assertIn("no longer available", view.content())

    async def test_picker_has_pages_and_search(self):
        game_vote.vote(self.other, 30)
        view = post.PickerView(self.member)
        self.assertEqual((view.pages, len(view.selector.options), view.selector.options[0].label), (2, 25, "Game 30"))
        await view.turn(self.interaction(), 1)
        self.assertEqual(len(view.selector.options), 5)
        self.assertTrue(view.next.disabled)
        await view.search(self.interaction(), "alias 07")
        self.assertEqual([option.label for option in view.selector.options], ["Game 07"])
        await view.search(self.interaction(), "nothing")
        self.assertIn("No game found", view.content())
        await view.search(self.interaction(), "")
        self.assertEqual(view.pages, 2)
        self.library.clear()
        view.show()
        self.assertTrue(view.selector.disabled)

    async def test_the_winner_is_announced_once(self):
        await self.ensure()
        game_vote.vote(self.member, 1)
        game_vote.vote(self.other, 2)
        await post.refresh(self.guild)
        self.thread.send.assert_not_awaited()
        with self.next_week():
            await post.refresh(self.guild)
            await post.refresh(self.guild)
        self.thread.send.assert_awaited_once()
        self.assertIn("**Game 01, Game 02** with 1 vote each", self.thread.send.await_args.args[0])
        self.assertIn("**Last week:** **Game 01, Game 02**", self.message.content)

    async def test_a_large_tie_stays_below_the_message_limit(self):
        self.library = [{"id": number, "name": f"{number} " + "x" * 95} for number in range(200)]
        for number in range(200):
            game_vote.vote(self.person(1000 + number), number)
        with self.next_week():
            for number in range(200):
                game_vote.vote(self.people[1000 + number], number)
            self.assertLess(len(post.text(self.guild)), 2000)

    async def test_the_guide_links_the_forum(self):
        from services.community_structure_service import channel_link
        self.guild.text_channels = []
        self.forum.mention = "<#50>"
        self.assertEqual(channel_link(self.guild, "discussions"), "<#50>")
        db.set_setting("managed_channel:1:discussions", "")
        self.assertEqual(channel_link(self.guild, "discussions"), "#discussions")

    async def test_the_button_view_is_persistent(self):
        self.assertTrue(post.PostView().is_persistent())


if __name__ == "__main__":
    unittest.main()
