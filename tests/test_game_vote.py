"""The weekly game night vote: one vote per member, counts only, the team gets the result once."""
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_member_api as fixtures
from cogs import suggestions
from services import game_vote
from services.server_service import ServerMessageError

WEEK = 7 * 86_400


class GameVoteTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    call = fixtures.MemberApiTests.call
    put = fixtures.MemberApiTests.put
    open_client = fixtures.MemberApiTests.open_client

    async def asyncSetUp(self):
        await fixtures.MemberApiTests.asyncSetUp(self)
        self.other = SimpleNamespace(id=88, guild=self.guild, bot=False, joined_at=datetime(2026, 12, 2, tzinfo=timezone.utc))
        self.people = {member.id: member for member in (self.member, self.other)}
        self.guild.get_member = self.people.get

    async def read(self):
        return await (await self.call("GET", "vote")).json()

    def next_week(self):
        return patch.object(game_vote.time, "time", return_value=time.time() + WEEK)

    async def test_one_vote_that_can_change_and_be_taken_back(self):
        game = str(self.game["id"])
        await self.put("vote", {"game": game})
        await self.put("vote", {"game": game})
        body = await self.read()
        self.assertEqual((body["own"], body["last"]), (game, None))
        self.assertEqual({entry["id"]: entry["votes"] for entry in body["games"]}[game], 1)
        await self.put("vote", {"game": None})
        self.assertIsNone((await self.read())["own"])
        await self.put("vote", {"game": "999999"}, 409)
        await self.put("vote", {"game": 5}, 400)

    async def test_votes_of_members_who_left_do_not_count(self):
        game_vote.vote(self.other, self.game["id"])
        self.assertEqual(game_vote.current(self.guild, self.member)[0][self.game["id"]], 1)
        self.other.joined_at = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.assertEqual(game_vote.current(self.guild, self.member)[0][self.game["id"]], 0)
        game_vote.forget(self.guild.id, self.other.id)
        self.assertIsNone(game_vote.current(self.guild, self.other)[1])

    async def test_a_new_week_starts_empty_and_the_team_hears_once(self):
        channel = SimpleNamespace(send=AsyncMock())
        with patch.object(suggestions, "inbox", return_value=channel) as inbox:
            self.assertFalse(await game_vote.report(self.guild))
            game_vote.vote(self.member, self.game["id"])
            game_vote.vote(self.other, self.game["id"])
            self.assertFalse(await game_vote.report(self.guild))  # the week is not over
            with self.next_week():
                inbox.side_effect = ServerMessageError("not ready")
                with self.assertRaises(ServerMessageError):
                    await game_vote.report(self.guild)
                inbox.side_effect = None
                self.assertTrue(await game_vote.report(self.guild))
                self.assertFalse(await game_vote.report(self.guild))
                counts, own, last = game_vote.current(self.guild, self.member)
        self.assertEqual((sum(counts.values()), own, last), (0, None, {"games": [self.game["id"]], "votes": 2}))
        text = channel.send.await_args.args[0]
        self.assertIn("with 2 votes", text)
        self.assertNotIn(str(self.member.id), text)

    async def test_a_week_without_votes_is_not_reported(self):
        game_vote.vote(self.member, self.game["id"])
        game_vote.vote(self.member, None)
        with self.next_week(), patch.object(suggestions, "inbox") as inbox:
            self.assertFalse(await game_vote.report(self.guild))
            inbox.assert_not_called()


if __name__ == "__main__":
    unittest.main()
