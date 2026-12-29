"""The own achievement collection and game channel links on the website."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import test_member_api as fixtures
from database import db
from hosts.gamerhq import member_achievements, public_api
from services import progression_ranks

ITEMS = [
    {"name": "First Steps", "description": "Join a voice channel", "kind": "standard", "category": "voice",
     "unlocked": True, "occurrences": 2, "firstUnlockedAt": 1_798_000_000},
    {"name": "Voice Regular", "description": "100 minutes", "kind": "standard", "category": "voice", "unlocked": False,
     "progress": {"current": 40, "target": 100}},
    {"name": "Secret", "kind": "hidden", "unlocked": False},
]


class MemberAchievementTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    asyncSetUp = fixtures.MemberApiTests.asyncSetUp
    call = fixtures.MemberApiTests.call

    async def open_client(self, **switches):
        async def page(**call):
            if call["contract_id"] == progression_ranks.GET_CONFIG_API:
                self.counted += 1
                return {"config": {"achievements": [dict(item, id=item["name"], enabled=True) for item in ITEMS]}}
            self.calls.append(call)
            number = call["payload"]["page"]
            return {"page": number, "pageCount": 3, "catalogCount": 2, "earnedCount": 1, "hiddenLockedCount": 1,
                    "entries": [ITEMS[number]]}
        self.calls, self.counted = [], 0
        self.guild.members = [SimpleNamespace(id=ident, bot=False) for ident in (self.member.id, 1, 2)]
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_storage VALUES(?,'progression',?,?,1)", (
                self.guild.id, f"member.v1:{self.member.id}", '{"achievements": ["First Steps"]}'))
        self.state = SimpleNamespace(installed=True, enabled=True, running=True)
        runtime = SimpleNamespace(status=AsyncMock(side_effect=lambda **_: self.state), call_management=page)
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None, skill_runtime=runtime)
        supported = patch.object(member_achievements, "supports_collection", return_value=True)
        supported.start()
        self.addCleanup(supported.stop)
        client = fixtures.TestClient(fixtures.TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=runtime, guild_id=self.guild.id, secret=fixtures.SECRET,
            client_id=fixtures.CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def test_all_pages_of_the_own_collection_without_locked_hidden_ones(self):
        response = await self.call("GET", "achievements")
        body = await response.json()
        self.assertEqual((response.status, body["total"], body["earned"], body["hidden"]), (200, 2, 1, 1))
        first, second = body["achievements"]
        self.assertEqual((first["name"], first["category"], first["times"], first["unlockedAt"], first["progress"]),
                         ("First Steps", "Voice", 2, "2026-12-23T04:26:40Z", None))
        self.assertEqual((second["unlocked"], second["progress"]), (False, {"current": 40, "target": 100}))
        self.assertEqual((first["percent"], second["percent"]), (33.3, 0.0))
        self.assertEqual({call["actor_id"] for call in self.calls}, {self.member.id})
        self.assertNotIn("Secret", await response.text())

    async def test_large_pages_and_shares_counted_once_a_minute(self):
        for _ in range(2):
            self.assertEqual((await self.call("GET", "achievements")).status, 200)
        self.assertEqual([call["payload"]["page"] for call in self.calls], [0, 1, 2] * 2)
        self.assertEqual({call["payload"]["pageSize"] for call in self.calls}, {25})
        self.assertEqual(self.counted, 1)

    async def test_unavailable_while_progression_is_off(self):
        self.state.enabled = False
        self.assertEqual((await self.call("GET", "achievements")).status, 503)

    async def test_game_link_only_for_members_who_can_open_the_channel(self):
        with db.connect() as conn:
            conn.execute("UPDATE games SET channel_id=4321 WHERE id=?", (self.game["id"],))
        channel = MagicMock(id=4321)
        with patch.object(self.guild, "get_channel", return_value=channel, create=True):
            for visible, expected in ((True, f"https://discord.com/channels/{self.guild.id}/4321"), (False, None)):
                channel.permissions_for.return_value.view_channel = visible
                body = await (await self.call("GET", "profile")).json()
                self.assertEqual(body["games"][0]["url"], expected)
