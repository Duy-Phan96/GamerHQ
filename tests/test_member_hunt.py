"""Monster Hunt for the app: the same game as in Discord."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

import test_member_api as fixtures
from cogs import monster_hunt as cog
from hosts.gamerhq import public_api
from services import monster_hunt as hunt
from services import website_consent


class MemberHuntTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    call = fixtures.MemberApiTests.call

    async def asyncSetUp(self):
        await fixtures.MemberApiTests.asyncSetUp(self)
        cog.LOCKS.clear()
        self.permissions = discord.Permissions.all()
        self.edit = AsyncMock()
        self.channel = SimpleNamespace(id=60, guild=self.guild, permissions_for=lambda _: self.permissions,
                                       get_partial_message=lambda _: SimpleNamespace(edit=self.edit))
        for target, name, value in ((hunt, "channel", lambda _guild: self.channel),
                                    (website_consent, "members", lambda kind, guild: self.hidden)):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.hidden = []
        self.now = int(time.time())
        self.state = hunt.load(self.guild)
        self.state["monster"] = dict(key="lag-snail", at=self.now, hp=100, max=120, hunters={"4001": 20},
                                     last=[["4001", 20, False]], message=77, posted=self.now, stale=False,
                                     until=self.now + 5000)
        hunt.save(self.guild, self.state)

    async def open_client(self, **switches):
        self.activity = SimpleNamespace(count_daily=AsyncMock())
        self.runtime = SimpleNamespace(call_management=AsyncMock(return_value={"awardedXp": 2}))
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None,
                              skill_runtime=self.runtime, get_cog=lambda _: self.activity)
        client = fixtures.TestClient(fixtures.TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=self.runtime, guild_id=self.guild.id, secret=fixtures.SECRET,
            client_id=fixtures.CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def get(self, status=200):
        response = await self.call("GET", "hunt")
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    async def hit(self, status=200, body=None):
        response = await self.call("PUT", "hunt-hit", {} if body is None else body)
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    def other(self):
        real = self.guild.get_member
        found = SimpleNamespace(id=4001, display_name="Nova")
        return patch.object(self.guild, "get_member", lambda ident: found if ident == 4001 else real(ident))

    async def test_state_with_names_but_no_member_ids(self):
        with self.other():
            body = await self.get()
            self.assertEqual(body, {
                "monster": {"key": "lag-snail", "name": "Lag Snail", "rank": "F", "line": "It moved. Three seconds ago.",
                            "health": 100, "maxHealth": 120, "reward": 10, "hunters": 1,
                            "lastHits": [{"name": "Nova", "damage": 20, "isMe": False}], "leavesAt": self.now + 5000},
                "nextAt": None, "readyAt": None, "hitsPerHour": 1, "awayUntil": None,
                "url": f"https://discord.com/channels/{self.guild.id}/60"})
            self.hidden = [SimpleNamespace(id=4001)]
            self.assertIsNone((await self.get())["monster"]["lastHits"][0]["name"])

    async def test_hit_counts_like_in_discord_and_only_once(self):
        body = await self.hit()
        self.assertEqual((body["xp"], body["defeated"]), (2, False))
        self.assertEqual(body["hunt"]["monster"]["health"], 100 - body["damage"])
        self.assertTrue(body["hunt"]["monster"]["lastHits"][0]["isMe"])
        self.assertGreater(body["hunt"]["readyAt"], self.now)
        self.edit.assert_awaited_once()
        self.activity.count_daily.assert_awaited_once_with(self.guild, self.member.id, "hunt")
        self.assertEqual((await self.hit(409))["code"], "resting")
        self.edit.assert_awaited_once()

    async def test_defeat_shows_when_the_next_one_comes(self):
        self.state["monster"]["hp"] = 1
        hunt.save(self.guild, self.state)
        body = await self.hit()
        self.assertTrue(body["defeated"])
        self.assertEqual((body["hunt"]["monster"]["health"], body["hunt"]["monster"]["leavesAt"]), (0, None))
        self.assertGreater(body["hunt"]["nextAt"], self.now)

    async def test_hit_stands_when_the_rest_fails(self):
        self.activity.count_daily.side_effect = RuntimeError("down")
        self.assertIn("damage", await self.hit())

    async def test_away_and_no_monster(self):
        self.state["away"][str(self.member.id)] = [self.now + 900, 3]
        hunt.save(self.guild, self.state)
        self.assertEqual((await self.get())["awayUntil"], self.now + 900)
        self.assertEqual((await self.hit(409))["code"], "away")
        self.state["away"] = {}
        self.state["monster"]["until"] = self.now - 1  # Got away; the minute loop brings the next one.
        hunt.save(self.guild, self.state)
        self.assertIsNone((await self.get())["monster"])
        self.assertEqual((await self.hit(409))["code"], "no_monster")

    async def test_only_for_members_who_see_the_channel(self):
        self.permissions = discord.Permissions.none()
        self.assertEqual((await self.get(409))["code"], "hunt_off")
        self.assertEqual((await self.hit(409))["code"], "hunt_off")
        self.channel = None
        self.assertEqual((await self.get(409))["code"], "hunt_off")

    async def test_body_must_be_empty(self):
        self.assertEqual((await self.hit(400, {"member": 1}))["code"], "invalid")
        self.edit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
