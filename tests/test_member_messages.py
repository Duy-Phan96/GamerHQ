"""Private messages by topic: only for members who chose them, bundled, slow and never twice."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import member_messages as screen
from database import db
from services import member_messages as messages

NOW = datetime(2026, 12, 29, 12, tzinfo=messages.BERLIN).timestamp()
MINUTE = 60


def event(ident, *, visibility="public", status="active", owner="9"):
    return {"id": ident, "status": status, "ownerId": owner, "config": {"name": f"Event {ident}", "visibility": visibility}}


def session(ident, *players, start=NOW + 86400):
    return {"eventId": ident, "startAt": int(start), "status": "scheduled", "participants": [str(p) for p in players]}


class Channel(SimpleNamespace):
    def history(self, *, limit, after, oldest_first):
        found = [m for m in self.posts if m.id > after.id]

        async def rows():
            for item in (found if oldest_first else found[::-1])[:limit]:
                yield item
        return rows()


class MemberMessageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.channel = Channel(id=5, posts=[], last_message_id=0, permissions_for=lambda _who: discord.Permissions.all())
        self.removed = set()
        for patcher in (patch.object(db, "DB_PATH", Path(temp.name) / "test.db"),
                        patch("services.event_reminders.public_card_url", side_effect=self.link),
                        patch("services.instant_gaming_service.resolve", side_effect=lambda *_a, **_k: self.channel)):
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        self.people = {}
        self.guild = SimpleNamespace(id=100, name="GamerHQ", unavailable=False, me=SimpleNamespace(id=77),
                                     get_member=lambda ident: self.people.get(ident),
                                     fetch_member=AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "")),
                                     get_channel=lambda ident: self.channel if ident == 5 else None)
        for ident in range(1, 4):
            self.people[ident] = self.member(ident)

    def link(self, _guild, ident):
        return None if ident in self.removed else f"https://discord.com/channels/100/5/{ord(ident)}"

    def member(self, ident, year=2025):
        member = MagicMock(spec=discord.Member, id=ident, bot=False, guild=self.guild, send=AsyncMock())
        member.joined_at = datetime(year, 1, 1, tzinfo=timezone.utc)
        return member

    def post(self, minutes, title="A game is out", *, author=8, pinned=False, content=""):
        when = datetime.fromtimestamp(NOW + minutes * MINUTE, timezone.utc)
        ident = discord.utils.time_snowflake(when) + len(self.channel.posts)
        self.channel.posts.append(SimpleNamespace(
            id=ident, author=SimpleNamespace(id=author), pinned=pinned, content=content, is_system=lambda: False,
            embeds=[discord.Embed(title=title)] if title else []))
        self.channel.last_message_id = ident

    def on(self, topic, *members):
        messages.offer(100, topic, True)
        for ident in members:
            messages.choose(self.people[ident], topic, True)

    async def cycle(self, minutes=0, events=(), sessions=()):
        with patch("services.event_calendar.read_snapshot",
                   AsyncMock(return_value={"events": list(events), "occurrences": list(sessions)})):
            return await messages.sync(None, self.guild, now=NOW + minutes * MINUTE, pause=0)

    def sent(self, ident=1):
        return self.people[ident].send.await_count

    def text(self, ident=1):
        return self.people[ident].send.await_args.args[0]

    async def test_new_events_are_bundled_and_sent_once_only_to_who_chose_them(self):
        self.on("new-events", 1, 2)
        old, new = event("a"), [event("b"), event("c", visibility="private"), event("d")]
        rows = [session("a"), session("b", 2), session("c"), session("d", 2)]
        await self.cycle(0, [old], rows)
        await self.cycle(1, [old, *new], rows)
        self.assertEqual(self.sent(), 0)
        await self.cycle(12, [old, *new], rows)
        await self.cycle(200, [old, *new], rows)
        self.assertEqual([self.sent(1), self.sent(2), self.sent(3)], [1, 0, 0])  # 2 plays in both
        self.assertIn("New events", self.text())
        self.assertIn("Event b", self.text())
        self.assertIn("Event d", self.text())
        self.assertNotIn("Event a", self.text())
        self.assertNotIn("Event c", self.text())
        links = [item.url for item in self.people[1].send.await_args.kwargs["view"].children]
        self.assertEqual(links, ["https://discord.com/channels/100/5", "https://gamerhq.app/me/notifications"])

    async def test_an_event_that_becomes_public_is_new_and_the_next_message_waits_an_hour(self):
        self.on("new-events", 1)
        rows = [session("a"), session("b")]
        await self.cycle(0, [event("a", visibility="private")], rows)
        await self.cycle(1, [event("a")], rows)
        await self.cycle(12, [event("a"), event("b")], rows)
        await self.cycle(30, [event("a"), event("b")], rows)
        self.assertEqual(self.sent(), 1)
        await self.cycle(73, [event("a"), event("b")], rows)
        self.assertEqual(self.sent(), 2)
        self.assertIn("Event b", self.text())

    async def test_removed_event_is_not_sent_any_more(self):
        self.on("new-events", 1)
        await self.cycle(0)
        with patch.object(messages, "PER_CYCLE", 0):
            await self.cycle(1, [event("a")], [session("a")])
            await self.cycle(12, [event("a")], [session("a")])
        self.removed.add("a")
        await self.cycle(13, [], [])
        self.assertEqual(self.sent(), 0)

    async def test_giveaway_waits_and_ignores_older_posts_and_the_pinned_text(self):
        self.on("giveaways", 1)
        self.post(-5, "Old")
        await self.cycle(0)
        self.post(1, "GamerHQ Giveaways", author=77, pinned=True)
        self.post(2, None, content="# 🎉 @everyone Win a **key**!\nReact below")
        await self.cycle(5)
        self.assertEqual(self.sent(), 0)
        await self.cycle(13)
        await self.cycle(200)
        self.assertEqual(self.sent(), 1)
        self.assertIn("🎉 Win a key!", self.text())
        self.assertNotIn("Old", self.text())
        self.assertNotIn("GamerHQ Giveaways", self.text())

    async def test_deals_once_a_day_in_the_evening_and_marked_as_advertising(self):
        self.on("gaming-deals", 1)
        self.post(-60 * 24, "Yesterday")
        for number in range(7):
            self.post(number, f"Deal {number}")
        await self.cycle(60)
        self.assertEqual(self.sent(), 0)
        await self.cycle(6 * 60)  # 18:00
        await self.cycle(7 * 60)
        self.assertEqual(self.sent(), 1)
        self.assertTrue(self.text().startswith("**Anzeige · Ad** · We earn a commission"))
        for part in ("Deal 6", "and 2 more", "Notifications"):
            self.assertIn(part, self.text())
        for part in ("Deal 1]", "Yesterday"):
            self.assertNotIn(part, self.text())
        await self.cycle(30 * 60)  # next day without new posts
        self.assertEqual(self.sent(), 1)

    async def test_switching_off_or_leaving_stops_open_messages_and_deletes_the_choice(self):
        self.on("gaming-news", 1, 2, 3)
        self.post(0)
        with patch.object(messages, "PER_CYCLE", 0):
            await self.cycle(6 * 60)
        messages.choose(self.people[1], "gaming-news", False)
        self.people[2] = self.member(2, year=2026)  # left and came back while the bot was offline
        del self.people[3]
        await messages.forget_departed(self.guild)
        self.assertEqual(messages.count(100, "gaming-news"), 0)
        self.assertEqual(db.get_setting("member_messages_outbox:100"),
                         db.get_setting("member_messages_outbox:100").replace('"1"', "").replace('"2"', "").replace('"3"', ""))
        self.assertEqual(await self.cycle(6 * 60 + 1), 0)
        self.assertFalse(messages.wants(self.people[2], "gaming-news"))

    async def test_turning_a_topic_off_on_the_server_drops_open_messages(self):
        self.on("gaming-news", 1)
        self.post(0)
        with patch.object(messages, "PER_CYCLE", 0):
            await self.cycle(6 * 60)
        messages.offer(100, "gaming-news", False)
        await self.cycle(6 * 60 + 1)
        self.assertEqual(self.sent(), 0)

    async def test_slow_sending_closed_messages_and_errors(self):
        self.on("gaming-news", 1, 2, 3)
        self.post(0)
        self.people[1].send.side_effect = discord.Forbidden(MagicMock(status=403), "")
        self.people[2].send.side_effect = discord.HTTPException(MagicMock(status=429), "")
        self.assertEqual(await self.cycle(6 * 60), 0)
        self.assertEqual(self.sent(3), 0)  # an error ends this run
        self.assertEqual(await self.cycle(6 * 60 + 1), 1)
        self.assertEqual([self.sent(1), self.sent(2), self.sent(3)], [1, 1, 1])  # nobody is tried twice

    async def test_channels_a_member_cannot_see_are_left_out(self):
        self.on("gaming-news", 1)
        self.post(0)
        self.channel.permissions_for = lambda who: discord.Permissions.all() if who is self.guild.me else discord.Permissions.none()
        await self.cycle(6 * 60)
        self.assertEqual(self.sent(), 0)

    async def test_settings_screen_switches_and_previews(self):
        self.guild.owner_id = 1
        view = screen.SettingsView(self.guild, 1)
        interaction = MagicMock()
        interaction.response.edit_message, interaction.response.defer = AsyncMock(), AsyncMock()
        interaction.followup.send = AsyncMock()
        with patch.object(screen, "check_admin", AsyncMock(return_value=True)):
            view.switch._values = ["gaming-news"]
            await view.toggle(interaction)
            self.assertTrue(messages.offered(100, "gaming-news"))
            self.assertIn("Gaming News:** ✅ On", interaction.response.edit_message.await_args.kwargs["content"])
            view.shown._values = ["gaming-news"]
            with patch.object(screen.time, "time", return_value=NOW):
                await view.preview(interaction)
                self.assertIn("Nothing to show", interaction.followup.send.await_args.args[0])
                self.post(-1, "Fresh")
                await view.preview(interaction)
        self.assertIn("Fresh", interaction.followup.send.await_args.args[0])
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])


if __name__ == "__main__":
    unittest.main()
