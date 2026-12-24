"""Top 100 Legends for signed-in members on the website and in the app."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_member_api as fixtures
from hosts.gamerhq import member_legends, public_api
from services import progression_legends, progression_member_ui, website_consent
from services.progression_ranks import Rank

LADDER = (Rank(1, 11, "Bronze"), Rank(100, 99, "Legend"))


class MemberLegendsTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    asyncSetUp = fixtures.MemberApiTests.asyncSetUp
    call = fixtures.MemberApiTests.call

    async def open_client(self, **switches):
        self.state = SimpleNamespace(installed=True, enabled=True, running=True)
        self.status = AsyncMock(return_value={"level": 101, "totalXp": 987654})
        runtime = SimpleNamespace(status=AsyncMock(side_effect=lambda **_: self.state), call_management=self.status)
        self.standings = AsyncMock(return_value=(
            progression_legends.Legend(1, 4001, "First", 104), progression_legends.Legend(2, self.member.id, "Me", 101)))
        self.ladder = AsyncMock(return_value=LADDER)
        self.hidden = []
        for target, name, value in (
                (progression_member_ui, "supports_member_progression", lambda _: True),
                (member_legends.progression_ranks, "load_ladder", self.ladder),
                (progression_legends, "standings", self.standings),
                (website_consent, "members", lambda kind, guild: self.hidden if kind == website_consent.CARD_HIDDEN else [])):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None, skill_runtime=runtime)
        client = fixtures.TestClient(fixtures.TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=runtime, guild_id=self.guild.id, secret=fixtures.SECRET,
            client_id=fixtures.CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def get(self, status=200):
        response = await self.call("GET", "legends")
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    async def test_places_names_and_levels_without_xp_or_ids(self):
        body = await self.get()
        self.assertEqual(body, {"rank": {"name": "Legend", "level": 100}, "level": 101, "place": 2, "entries": [
            {"place": 1, "name": "First", "level": 104, "isMe": False},
            {"place": 2, "name": "Me", "level": 101, "isMe": True}]})
        self.assertEqual(self.status.await_args.kwargs["actor_id"], self.member.id)

    async def test_list_is_shared_but_hiding_counts_at_once(self):
        await self.get()
        self.hidden = [SimpleNamespace(id=4001), SimpleNamespace(id=self.member.id)]
        self.assertEqual([row["name"] for row in (await self.get())["entries"]], [None, "Me"])
        self.standings.assert_awaited_once()

    async def test_outside_the_list_and_without_ranks(self):
        self.standings.return_value = ()
        self.ladder.return_value = ()
        self.status.return_value = {"level": 7, "totalXp": 5}
        self.assertEqual(await self.get(), {"rank": None, "level": 7, "place": None, "entries": []})

    async def test_only_signed_in_members_while_progression_runs(self):
        self.verified.return_value = None
        self.assertEqual((await self.get(403))["code"], "sign_in_required")
        self.verified.return_value = self.member.id
        self.state.enabled = False
        with self.assertLogs(public_api.log, "WARNING"):
            await self.get(503)
        self.standings.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
