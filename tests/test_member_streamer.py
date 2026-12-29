"""A signed-in streamer edits only their own Streamer Card."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_member_api as fixtures
from database import db
from services import streamer_area, website_consent

CARD = {"link": "https://twitch.tv/fixture", "games": "Example Game", "when": "Wed, 8 PM", "about": "Hello",
        "languages": ["en", "de"]}
EXTRA = {"links": [{"platform": "twitch", "name": "Twitch", "url": CARD["link"]}], "gameList": [CARD["games"]],
         "liveTimes": [], "timeZone": None, "nextStreams": []}


class MemberStreamerTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    open_client = fixtures.MemberApiTests.open_client
    call = fixtures.MemberApiTests.call
    put = fixtures.MemberApiTests.put

    async def asyncSetUp(self):
        await fixtures.MemberApiTests.asyncSetUp(self)
        self.message = SimpleNamespace(id=900, author=self.guild.me, edit=AsyncMock(),
                                       jump_url="https://discord.com/channels/1/50/900")
        self.target = SimpleNamespace(id=50, send=AsyncMock(return_value=self.message),
                                      fetch_message=AsyncMock(return_value=self.message))
        self.streamer = True
        for name, value in (("is_streamer", lambda member: self.streamer), ("channel", lambda guild, name: self.target)):
            replaced = patch.object(streamer_area, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)

    async def get(self):
        response = await self.call("GET", "streamer-card")
        self.assertEqual(response.status, 200)
        return await response.json()

    async def test_first_save_posts_the_card_and_the_next_one_edits_it(self):
        self.assertIsNone((await self.get())["card"])
        answer = await self.put("streamer-card", CARD)
        self.assertEqual(answer, {"saved": True, "url": self.message.jump_url})
        await self.put("streamer-card", {**CARD, "about": "New"})
        self.assertEqual((self.target.send.await_count, self.message.edit.await_count), (1, 1))
        body = await self.get()
        self.assertEqual(body["card"], {**CARD, **EXTRA, "about": "New",
                                        "url": f"https://discord.com/channels/{self.guild.id}/50/900"})
        self.assertFalse(body["visible"])
        await self.keeps_what_only_discord_knows()
        self.assertIn({"code": "de", "name": "German"}, body["languages"])
        self.assertEqual(body["limits"], {"link": 200, "games": 100, "when": 100, "about": 300, "languages": 2})

    async def keeps_what_only_discord_knows(self):
        def change(data):
            data["links"]["instagram"] = "https://www.instagram.com/fixture"
            data["times"], data["clips"] = [{"days": [2], "start": "20:00", "end": None}], True
        await streamer_area.change_card(self.guild, self.member, change)
        card = (await self.get())["card"]
        self.assertEqual(card["when"], "Wed 20:00 (Berlin time)")
        await self.put("streamer-card", {**{key: card[key] for key in CARD}, "link": "https://kick.com/fixture"})
        stored = streamer_area.load_card(self.guild.id, self.member.id)
        self.assertEqual(stored["links"], {"kick": "https://kick.com/fixture",
                                           "instagram": "https://www.instagram.com/fixture"})
        self.assertEqual((stored["times"][0]["days"], stored["clips"]), ([2], True))
        self.assertEqual(self.target.send.await_count, 1)

    async def test_refused_changes_never_reach_discord(self):
        for change, code in (({"link": "https://example.com/x"}, "link"), ({"link": "javascript:alert(1)"}, "link"),
                             ({"games": "  "}, "missing"), ({"about": "x" * 301}, "too_long"),
                             ({"languages": ["xx"]}, "invalid"), ({"languages": ["en", "en"]}, "invalid"),
                             ({"languages": ["en", "de", "fr"]}, "invalid"), ({"when": 8}, "invalid"),
                             ({"message_id": 1}, "invalid")):
            self.assertEqual((await self.put("streamer-card", {**CARD, **change}, 400))["code"], code, change)
        self.target.send.assert_not_awaited()

    async def test_only_streamers(self):
        self.streamer = False
        self.assertEqual(await self.get(), {"streamer": False, "visible": False})
        self.assertEqual((await self.put("streamer-card", CARD, 403))["code"], "not_streamer")
        self.assertEqual((await self.put("streamer-card-visible", {"visible": True}, 403))["code"], "not_streamer")
        self.assertEqual(await self.put("streamer-card-visible", {"visible": False}), {"saved": True})
        self.target.send.assert_not_awaited()

    async def test_public_only_after_the_own_choice(self):
        await self.put("streamer-card", CARD)
        self.assertFalse(website_consent.given(website_consent.STREAMER, self.member))
        await self.put("streamer-card-visible", {"visible": True})
        self.assertTrue((await self.get())["visible"])
        await self.put("streamer-card-visible", {"visible": False})
        self.assertFalse(website_consent.given(website_consent.STREAMER, self.member))

    async def test_missing_channel_is_named(self):
        self.target = None
        self.assertFalse((await self.get())["ready"])
        self.assertEqual((await self.put("streamer-card", CARD, 409))["code"], "not_ready")

    async def test_older_card_without_languages(self):
        old = {key: value for key, value in CARD.items() if key != "languages"}
        db.set_setting(streamer_area.card_key(self.guild.id, self.member.id), json.dumps({**old, "message_id": 900}))
        self.assertEqual((await self.get())["card"]["languages"], [])


if __name__ == "__main__":
    unittest.main()
