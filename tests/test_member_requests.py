"""Website requests end in the same tickets and suggestions as the forms in Discord."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_tickets as fixtures
from cogs import suggestions
from database import db
from hosts.gamerhq import member_requests
from hosts.gamerhq.public_api import Refused
from services import ticket_service as tickets

EVENT = {"title": "Custom Night", "game": "Rocket League", "schedule": "Friday, 8 PM, Berlin",
         "rhythm": "Weekly", "description": "3v3 customs"}


class MemberRequestTests(unittest.IsolatedAsyncioTestCase):
    member = fixtures.TicketTests.member

    async def asyncSetUp(self):
        await fixtures.TicketTests.asyncSetUp(self)
        self.reader, writes = member_requests.actions(SimpleNamespace(skill_runtime=None))
        self.writer = writes["requests"]

    async def read(self, member=None):
        return await self.reader(self.guild, member or self.a, None)

    async def send(self, kind, member=None, **fields):
        return await self.writer(self.guild, member or self.a, {"kind": kind, "fields": fields})

    async def refused(self, kind, **fields):
        with self.assertRaises(Refused) as caught:
            await self.send(kind, **fields)
        return caught.exception.code

    async def test_support_ticket_opens_one_private_chat_only_its_member_sees(self):
        answer = await self.send("support", subject="Voice", text="I cannot join.\r\nPlease help.")
        item, = tickets.list_tickets(self.guild.id)
        self.assertEqual((item["ticket_type"], item["creator_discord_id"], item["description"]),
                         ("GENERAL_SUPPORT", self.a.id, "I cannot join.\nPlease help."))
        self.assertFalse(answer["existing"])
        again = await self.send("support", subject="Second", text="More")
        self.assertTrue(again["existing"])
        self.assertEqual(len(tickets.list_tickets(self.guild.id)), 1)
        shown, = (await self.read())["tickets"]
        self.assertEqual((shown["type"], shown["subject"], shown["status"]), ("General Support", "Voice", "OPEN"))
        self.assertEqual((await self.read(self.b))["tickets"], [])

    async def test_ticket_link_needs_access_to_the_chat(self):
        await self.send("support", subject="Voice", text="Help")
        item, = tickets.list_tickets(self.guild.id)
        channel = self.guild.get_channel(item["channel_id"])
        for allowed in (True, False):
            access = SimpleNamespace(view_channel=allowed, read_message_history=True)
            with patch.object(channel, "permissions_for", return_value=access, create=True):
                url = (await self.read())["tickets"][0]["url"]
            self.assertEqual(url, f"https://discord.com/channels/{self.guild.id}/{channel.id}" if allowed else None)

    async def test_event_idea_uses_the_request_service(self):
        with patch.object(tickets, "open_event_request", AsyncMock(return_value=({"channel_id": None}, True))) as opened:
            self.assertEqual(await self.send("event", **EVENT), {"saved": True, "existing": False, "url": None})
        self.assertEqual(opened.await_args.args, (self.guild, self.a, *EVENT.values()))
        self.assertEqual(await self.refused("event", **{**EVENT, "rhythm": "Hourly"}), "invalid")
        with patch.object(tickets, "open_event_request", AsyncMock(side_effect=ValueError("Please wait before opening"))):
            self.assertEqual(await self.refused("event", **EVENT), "wait")
        # No Event Manager role on this server yet.
        self.assertFalse((await self.read())["eventRequests"])
        self.assertEqual(await self.refused("event", **EVENT), "not_ready")

    async def test_applications_only_while_recruiting(self):
        fields = {"position": "STREAMER_APPLICATION", "motivation": "Fun", "contribution": "twitch.tv/example"}
        self.assertEqual((await self.read())["applications"], [])
        self.assertEqual(await self.refused("application", **fields), "closed")
        self.assertEqual(await self.refused("application", **{**fields, "position": "OWNER"}), "closed")
        db.set_setting(tickets.recruitment_key(self.guild, "STREAMER_APPLICATION"), "1")
        self.assertEqual([item["label"] for item in (await self.read())["applications"]], ["Streamer"])
        await self.send("application", **fields)
        item, = tickets.list_tickets(self.guild.id)
        self.assertEqual(tickets.application_answers(item), ["Fun", "twitch.tv/example"])

    async def test_suggestions_and_games(self):
        inbox = SimpleNamespace(id=5, send=AsyncMock(side_effect=[SimpleNamespace(id=77), SimpleNamespace(id=78)]))
        db.set_game_selectable(db.upsert_custom_game("Known Game", "🎮", "Other")["id"], True)
        with patch.object(suggestions, "inbox", return_value=inbox):
            self.assertEqual(await self.refused("game", name="known game"), "game_exists")
            self.assertEqual(await self.send("game", name="New Game"), {"saved": True, "pending": False})
            self.assertEqual(await self.refused("suggestion", title="More", idea="Ideas", reason=""), "too_many")
            await self.send("suggestion", member=self.b, title="More", idea="Ideas", reason="")
        self.assertEqual(inbox.send.await_count, 2)
        shown, = (await self.read())["suggestions"]
        self.assertEqual((shown["title"], shown["status"]), ("Game: New Game", "NEW"))
        with patch.object(suggestions, "inbox", side_effect=suggestions.ServerMessageError("internal")):
            self.assertEqual(await self.refused("game", name="Third"), "not_ready")

    async def test_only_known_complete_requests(self):
        good = {"subject": "Voice", "text": "Help"}
        for body in (None, {}, {"kind": "admin", "fields": {}}, {"kind": "support", "fields": {**good, "member": "11"}},
                     {"kind": "support", "fields": {**good, "text": " "}}, {"kind": "support", "fields": {**good, "text": 5}},
                     {"kind": "support", "fields": {**good, "subject": "two\nlines"}}):
            with self.subTest(body=body), self.assertRaises(Refused) as caught:
                await self.writer(self.guild, self.a, body)
            self.assertEqual(caught.exception.code, "invalid")
        self.assertEqual(await self.refused("support", subject="Voice", text="😀" * 451), "too_long")
        self.assertEqual(tickets.list_tickets(self.guild.id), [])
