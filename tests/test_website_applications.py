"""Visitors without membership can apply; their contact stays in one private message."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from aiohttp.test_utils import TestClient, TestServer

import test_tickets as fixtures
from cogs import website_applications as cog
from database import db
from hosts.gamerhq import open_applications, public_api
from services import ticket_service as tickets, website_applications as website
from services.server_service import ServerMessageError

SECRET = "p" * 40
KIND = "STREAMER_APPLICATION"
BODY = {"position": KIND, "motivation": "Fun <@123456789012345678> @everyone", "contribution": "twitch.tv/example",
        "email": "Someone@example.com"}


class WebsiteApplicationTests(unittest.IsolatedAsyncioTestCase):
    member = fixtures.TicketTests.member

    async def asyncSetUp(self):
        await fixtures.TicketTests.asyncSetUp(self)
        website._accepted.clear()
        self.owner = self.member(99)
        db.set_setting(tickets.recruitment_key(self.guild, KIND), "1")
        self.verified = AsyncMock(return_value=777)
        verified = patch.object(public_api, "verified_user_id", self.verified)
        verified.start()
        self.addCleanup(verified.stop)
        bot = SimpleNamespace(get_guild=lambda _: self.guild,
                              fetch_user=AsyncMock(return_value=SimpleNamespace(name="new_streamer")))
        self.client = TestClient(TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=MagicMock(), guild_id=self.guild.id, secret=SECRET, client_id="5",
            member_writes=True)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def on(self, days=30):
        await website.configure(self.guild, self.owner, True, days)
        return website.saved_channel(self.guild)

    async def call(self, method="PUT", token=None, secret=SECRET, **changes):
        headers = {"Authorization": f"Bearer {secret}"}
        if token:
            headers[public_api.SIGN_IN_HEADER] = token
        response = await self.client.request(method, open_applications.PATH, headers=headers,
                                             json={**BODY, **changes} if method == "PUT" else None)
        answer = await response.json()
        return response.status, answer.get("code", answer)

    def posts(self):
        return list(website.saved_channel(self.guild).messages.values())

    async def test_off_by_default_and_needs_the_website_secret(self):
        for method in ("GET", "PUT"):
            self.assertEqual(await self.call(method), (404, "off"))
            self.assertEqual((await self.call(method, secret="wrong"))[0], 401)
        self.assertIsNone(website.saved_channel(self.guild))

    async def test_only_the_owner_switches_and_the_channel_is_private_and_created_once(self):
        with self.assertRaises(ValueError):
            await website.configure(self.guild, self.mod, True, 30)
        for days in (0, 185):
            with self.assertRaises(ValueError):
                await website.configure(self.guild, self.owner, True, days)
        channel = await self.on()
        self.assertIs(await self.on(10), channel)
        db.set_setting(website._key(self.guild, "channel"), "")  # Discord's answer was lost.
        self.assertIs(await self.on(), channel)
        tickets.check_private(channel)
        self.assertIsNone(channel.overwrites_for(self.a).view_channel)
        self.assertEqual(await self.call("GET"), (200, {"applications": [
            {"position": KIND, "label": "Streamer", "question": tickets.TEAM_APPLICATIONS[KIND][1]}], "streamer": {"open": True}}))

    async def test_email_application_arrives_once_with_one_ping_and_only_there(self):
        channel = await self.on()
        logs = tickets.mapped(self.guild, "ticket-logs")
        before = logs.sends
        with patch.object(channel, "send", AsyncMock(wraps=channel.send)) as send:
            self.assertEqual(await self.call(), (200, {"saved": True}))
        sent = send.await_args.kwargs
        self.assertEqual([user.id for user in sent["allowed_mentions"].users], [99])
        self.assertFalse(sent["allowed_mentions"].everyone or sent["allowed_mentions"].roles)
        self.assertTrue(sent["suppress_embeds"])
        self.assertIn("`Someone@example.com`", sent["content"])
        for mention in ("@everyone", "<@123456789012345678>"):
            self.assertNotIn(mention, sent["content"])
        self.assertEqual(sent["content"].count("<@99>"), 1)
        self.assertEqual(await self.call(email="someone@EXAMPLE.com"), (429, "too_many"))
        self.assertEqual((len(self.posts()), logs.sends, tickets.list_tickets(self.guild.id)), (1, before, []))
        with db.connect() as conn:
            self.assertNotIn("example.com", "\n".join(conn.iterdump()).casefold())

    async def test_contact_is_an_address_or_a_confirmed_sign_in(self):
        await self.on()
        for email in (None, "", "name", "a@b", "a b@example.com", "x`y@example.com", "a@example.com\n@here",
                      "a" * 65 + "@example.com"):
            self.assertEqual(await self.call(email=email), (400, "contact_missing"), email)
        self.assertEqual(await self.call(email=5), (400, "invalid"))
        self.assertEqual(await self.call(token="t", email="typo"), (400, "contact_missing"))
        self.verified.assert_awaited()
        self.assertEqual(await self.call(token="t", email=None), (200, {"saved": True}))
        text = self.posts()[0].content
        self.assertIn("`777`", text)
        self.assertIn("streamer", text)
        self.assertNotIn("E-mail", text)
        self.verified.return_value = None
        self.assertEqual(await self.call(token="t"), (403, "sign_in_required"))

    async def test_answers_positions_and_setup_are_checked(self):
        channel = await self.on()
        self.assertEqual(await self.call(motivation=" "), (400, "invalid"))
        self.assertEqual(await self.call(motivation="x" * 251), (400, "too_long"))
        self.assertEqual(await self.call(extra="1"), (400, "invalid"))
        for kind in ("OWNER", "MODERATOR_APPLICATION"):
            self.assertEqual(await self.call(position=kind), (409, "closed"))
        self.assertEqual(self.posts(), [])
        channel.overwrites[self.a] = discord.PermissionOverwrite(view_channel=True)
        with self.assertLogs(open_applications.log, "WARNING"):
            self.assertEqual(await self.call(), (409, "not_ready"))

    async def test_failed_delivery_is_not_logged_with_contact_and_can_be_repeated(self):
        channel = await self.on()
        with (patch.object(channel, "send", AsyncMock(side_effect=RuntimeError(BODY["email"]))),
              self.assertLogs(level="WARNING") as logged):
            self.assertEqual(await self.call(), (503, "unavailable"))
        self.assertNotIn("example.com", "\n".join(logged.output))
        self.assertEqual((await self.call())[0], 200)

    async def test_server_wide_limit(self):
        await self.on()
        for number in range(website.PER_HOUR):
            self.assertEqual((await self.call(email=f"a{number}@example.com"))[0], 200)
        self.assertEqual(await self.call(email="next@example.com"), (429, "too_many"))

    async def test_longest_answers_fit_into_one_message(self):
        await self.on()
        text = website._text(self.guild, "EVENT_MANAGER_APPLICATION", "*" * 250, "@" * 250,
                             "a" * 64 + "@" + "b" * 63 + ".example.com", 10 ** 19, "_" * 32)
        self.assertLessEqual(len(text), 2000)

    async def test_expiry_keeps_the_promised_time_and_runs_while_off(self):
        await self.on(30)
        await self.call()
        message, = self.posts()
        message.author, message.delete = self.guild.me, AsyncMock()
        now = datetime.now(timezone.utc)
        message.created_at = now
        self.assertEqual(await website.delete_expired(self.guild), 0)
        await website.configure(self.guild, self.owner, False, 90)  # Longer never applies to older ones.
        with patch.object(website.time, "time", return_value=(now + timedelta(days=31)).timestamp()):
            self.assertEqual(await website.delete_expired(self.guild), 1)
        await website.configure(self.guild, self.owner, False, 5)
        message.created_at = now - timedelta(days=6)
        self.assertEqual(await website.delete_expired(self.guild), 1)
        message.author = self.a
        self.assertEqual(await website.delete_expired(self.guild), 0)

    async def test_only_staff_deletes_after_a_confirmation(self):
        await self.on()
        await self.call()
        message, = self.posts()
        message.author, message.delete = self.guild.me, AsyncMock()

        def click(member):
            member.guild_permissions = SimpleNamespace(administrator=False)
            return SimpleNamespace(guild=self.guild, guild_id=self.guild.id, user=member, message=message,
                                   response=SimpleNamespace(defer=AsyncMock()), edit_original_response=AsyncMock(),
                                   followup=SimpleNamespace(send=AsyncMock()))
        actions, refused = cog.WebsiteApplicationActions(), click(self.a)
        await actions.delete.callback(refused)
        self.assertIn("Staff only", refused.followup.send.await_args.args[0])
        asked = click(self.mod)
        await actions.delete.callback(asked)
        message.delete.assert_not_awaited()
        confirm = asked.followup.send.await_args.kwargs["view"]
        await confirm.confirm.callback(click(self.other_mod))
        message.delete.assert_not_awaited()
        await confirm.confirm.callback(click(self.mod))
        message.delete.assert_awaited_once()

    async def test_switch_shows_a_preview_first(self):
        source = SimpleNamespace(guild=self.guild, guild_id=self.guild.id, user=self.owner,
                                 response=SimpleNamespace(defer=AsyncMock()), edit_original_response=AsyncMock(),
                                 followup=SimpleNamespace(send=AsyncMock()))
        await cog.show_switch(source, True, 30)
        self.assertFalse(website.enabled(self.guild))
        await source.followup.send.await_args.kwargs["view"].confirm.callback(source)
        self.assertTrue(website.enabled(self.guild))
        self.assertEqual(website.keep_days(self.guild), 30)

    async def test_missing_channel_is_reported(self):
        await self.on()
        db.set_setting(website._key(self.guild, "channel"), "1")
        with self.assertRaises(ServerMessageError):
            website.destination(self.guild)
