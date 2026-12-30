"""Streamer cards reach the public website only with the streamer's own consent."""
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import config
from hosts.gamerhq import public_api
from services import event_cohosts, streamer_area as area, website_consent as consent

GUILD = 4242
CARD = {"link": "https://twitch.tv/x", "games": "Rust", "when": "Wed", "about": "Hi"}
EXTRA = {"links": [{"platform": "twitch", "name": "Twitch", "url": CARD["link"]}], "gameList": [CARD["games"]],
         "liveTimes": [], "timeZone": None, "nextStreams": [], "events": []}


class WebsiteStreamerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        settings = {}
        for target, name, value in (
                (area.db, "get_setting", settings.get), (area.db, "set_setting", settings.__setitem__),
                (area, "role_id", lambda _: 9),
                (config, "GAMERHQ_PUBLIC_API_ENABLED", True), (config, "GUILD_ID", GUILD)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.members = {}
        self.guild = SimpleNamespace(id=GUILD, get_member=self.members.get)
        self.first, self.second = self.member(1, "zoe"), self.member(2, "Alex")

    def member(self, ident, name, card=True):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.display_name = ident, self.guild, False, name
        member.joined_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        member.roles = [SimpleNamespace(id=9)]
        self.members[ident] = member
        if card:
            area.db.set_setting(area.card_key(GUILD, ident), area.json.dumps({**CARD, "message_id": 555}))
        return member

    def interaction(self, member):
        return SimpleNamespace(guild=self.guild, user=member, response=SimpleNamespace(
            send_message=AsyncMock(), edit_message=AsyncMock()))

    async def listed(self, snapshot=None):
        read = patch.object(public_api.event_calendar, "read_snapshot", AsyncMock(
            return_value=snapshot, side_effect=snapshot if isinstance(snapshot, Exception) else None))
        with read:
            return (await public_api.streamers(None, self.guild))["streamers"]

    async def test_only_consenting_streamers_are_listed_without_ids(self):
        self.assertEqual(await self.listed(), [])
        consent.set_consent(consent.LEADERBOARD, self.first, True)
        self.assertEqual(await self.listed(), [], "the leaderboard is a separate choice")
        for member in (self.first, self.second):
            consent.set_consent(consent.STREAMER, member, True)
        self.assertEqual(await self.listed(), [{"name": name, **CARD, **EXTRA, "languages": []} for name in ("Alex", "zoe")])
        area.db.set_setting(area.card_key(GUILD, 1), area.json.dumps({**CARD, "languages": ["de", "xx"]}))
        self.assertEqual((await self.listed())[1]["languages"], ["de"])

    async def test_cards_carry_the_public_events_the_streamer_hosts_or_cohosts(self):
        third = self.member(3, "No consent")
        for member in (self.first, self.second):
            consent.set_consent(consent.STREAMER, member, True)
        start = int(time.time()) + 3600

        def event(ident, owner, visibility="public"):
            return {"id": ident, "status": "active", "ownerId": str(owner),
                    "config": {"name": ident, "visibility": visibility, "kind": "once", "durationMinutes": 60, "maxPlayers": 5}}
        events = [event("own", 1), event("secret", 1, "private"), event("shared", third.id), event("other", 99)]
        event_cohosts.set_hosts(GUILD, "shared", [1, 2])
        snapshot = {"events": events, "occurrences": [
            {"eventId": item["id"], "status": "scheduled", "startAt": start + index, "participants": []}
            for index, item in enumerate(events)]}
        cards = await self.listed(snapshot)
        shared = {"title": "shared", "startsAt": public_api._iso(start + 2)}
        self.assertEqual({card["name"]: card["events"] for card in cards}, {
            "zoe": [{"title": "own", "startsAt": public_api._iso(start)}, shared], "Alex": [shared]})

    async def test_cards_stay_when_events_cannot_be_read(self):
        consent.set_consent(consent.STREAMER, self.first, True)
        with self.assertLogs(public_api.log, "WARNING"):
            cards = await self.listed(RuntimeError("down"))
        self.assertEqual([(card["name"], card["events"]) for card in cards], [("zoe", [])])

    async def test_losing_the_role_or_leaving_removes_the_card(self):
        for member in (self.first, self.second):
            consent.set_consent(consent.STREAMER, member, True)
        self.first.roles = []
        consent.forget(GUILD, self.second.id)
        self.assertEqual(await self.listed(), [])

    async def test_button_asks_before_showing_and_hides_again(self):
        view = area.StreamerGuideView()
        for expected, label in ((True, "Show on Website"), (False, "Hide from Website")):
            asked = self.interaction(self.first)
            await view.website.callback(asked)
            sent = asked.response.send_message.await_args.kwargs
            self.assertTrue(sent["ephemeral"])
            self.assertEqual(sent["view"].confirm.label, label)
            self.assertEqual(consent.given(consent.STREAMER, self.first), not expected)
            await sent["view"].confirm.callback(self.interaction(self.first))
            self.assertEqual(consent.given(consent.STREAMER, self.first), expected)

    async def test_button_needs_a_streamer_with_a_card_and_the_website(self):
        view = area.StreamerGuideView()
        no_card, no_role = self.member(3, "new", card=False), self.member(4, "member")
        no_role.roles = []
        for member in (no_card, no_role):
            asked = self.interaction(member)
            await view.website.callback(asked)
            self.assertNotIn("view", asked.response.send_message.await_args.kwargs)
        with patch.object(config, "GAMERHQ_PUBLIC_API_ENABLED", False):
            asked = self.interaction(self.first)
            await view.website.callback(asked)
        self.assertNotIn("view", asked.response.send_message.await_args.kwargs)
        self.assertEqual(len(area.StreamerGuideView(website=False).children), 5)


if __name__ == "__main__":
    unittest.main()
