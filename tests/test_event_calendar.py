"""Event calendar projection, rendering and channel creation (offline)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import event_calendar as calendar

NOW = 1_800_000_000  # Friday 2027-01-15 08:00 UTC


def event(event_id, *, name="Game Night", kind="recurring", visibility="public", status="active",
          official=False, owner="60", game="Valorant", players=10):
    return {"id": event_id, "status": status, "ownerId": owner, "official": official,
            "config": {"name": name, "kind": kind, "visibility": visibility, "game": game,
                       "maxPlayers": players, "durationMinutes": 60}}


def occ(event_id, start, *, status="scheduled", participants=("1",)):
    return {"eventId": event_id, "startAt": start, "status": status, "participants": list(participants)}


class EventCalendarTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.guild = SimpleNamespace(id=6160, get_member=lambda _id: None, text_channels=[])
        self.guild.get_channel = lambda _id: None

    def test_sessions_lists_every_public_session_in_window(self):
        snapshot = {"events": [event("a"), event("p", visibility="private"), event("x", status="paused"),
                               event("o", kind="once", official=True)],
                    "occurrences": [occ("a", NOW + 3600), occ("a", NOW + 7 * 86400), occ("a", NOW + 20 * 86400),
                                    occ("a", NOW - 7200), occ("a", NOW - 1800, participants=("1", "1", "2")),
                                    occ("a", NOW + 99, status="cancelled"),
                                    occ("p", NOW + 60), occ("x", NOW + 60), occ("o", NOW + 120)]}
        items = calendar.sessions(snapshot, now=NOW)
        self.assertEqual([(s.event_id, s.start_at) for s in items],
                         [("a", NOW - 1800), ("o", NOW + 120), ("a", NOW + 3600), ("a", NOW + 7 * 86400)])
        self.assertEqual(items[0].registered, 2)
        self.assertTrue(items[1].official)
        self.assertFalse(items[1].recurring)

    def test_render_groups_days_escapes_and_links(self):
        items = calendar.sessions({"events": [event("a", name="@everyone **raid**"), event("b", official=True)],
                                   "occurrences": [occ("a", NOW + 3600), occ("b", NOW + 86400)]}, now=NOW)
        text = calendar.render(self.guild, items, links={"a": "https://discord.com/channels/1/2/3"}, now=NOW)
        self.assertTrue(text.startswith(calendar.HEADER))
        self.assertNotIn("@everyone", text.replace("@\u200beveryone", ""))
        self.assertIn("**Today · Friday, 15 Jan**", text)
        self.assertIn("**Tomorrow · Saturday, 16 Jan**", text)
        self.assertIn(f"<t:{NOW + 3600}:t>", text)
        self.assertIn("[Join](https://discord.com/channels/1/2/3)", text)
        self.assertIn("🏆 Game Night", text)
        self.assertIn("🔁", text)
        self.assertIn("<@60>", text)
        self.assertIn("👥 1/10", text)
        self.assertIn("No events planned yet", calendar.render(self.guild, [], now=NOW))

    def test_render_stays_under_discord_limit(self):
        snapshot = {"events": [event(str(i), name="X" * 100) for i in range(60)],
                    "occurrences": [occ(str(i), NOW + i * 3600) for i in range(60)]}
        text = calendar.render(self.guild, calendar.sessions(snapshot, now=NOW), now=NOW,
                               links={str(i): "https://discord.com/channels/1/2/3" for i in range(60)})
        self.assertLessEqual(len(text), 2000)
        self.assertIn("more in #public-events", text)
        self.assertTrue(text.rstrip().endswith("#suggest-event."))

    async def test_ensure_channel_needs_events_category_and_never_duplicates(self):
        db.set_setting(calendar.channel_key(self.guild.id), "")
        db.set_setting(f"managed_category:{self.guild.id}:events", "")
        self.assertIsNone(await calendar.ensure_channel(self.guild))
        parent = MagicMock(spec=discord.CategoryChannel)
        parent.id, parent.overwrites = 50, {}
        created = MagicMock(spec=discord.TextChannel)
        created.id = 51
        parent.create_text_channel = AsyncMock(return_value=created)
        self.guild.get_channel = {50: parent, 51: created}.get
        self.guild.default_role, self.guild.me = object(), object()
        db.set_setting(f"managed_category:{self.guild.id}:events", "50")
        with patch("services.feature_guides.refresh", AsyncMock()):
            self.assertIs(await calendar.ensure_channel(self.guild), created)
            self.assertIs(await calendar.ensure_channel(self.guild), created)
        parent.create_text_channel.assert_awaited_once()
        self.assertEqual(db.get_setting(calendar.channel_key(self.guild.id)), "51")

    async def test_ensure_channel_refuses_two_named_channels(self):
        db.set_setting(calendar.channel_key(self.guild.id), "")
        parent = MagicMock(spec=discord.CategoryChannel)
        parent.id = 50
        self.guild.get_channel = {50: parent}.get
        db.set_setting(f"managed_category:{self.guild.id}:events", "50")
        self.guild.text_channels = [SimpleNamespace(name="📅・event-calendar", category_id=50),
                                    SimpleNamespace(name="event-calendar", category_id=50)]
        with self.assertRaises(ValueError):
            await calendar.ensure_channel(self.guild)

    async def test_sync_publishes_once_and_skips_unchanged(self):
        target = MagicMock(spec=discord.TextChannel)
        target.id = 777
        self.guild.get_channel = {777: target}.get
        db.set_setting(calendar.channel_key(self.guild.id), "777")
        db.set_setting(calendar.digest_key(self.guild.id), "")
        runtime = MagicMock()
        runtime.registry.contains.return_value = True
        runtime.state.is_enabled = AsyncMock(return_value=True)
        runtime.manager.is_running.return_value = True
        runtime.call_management = AsyncMock(return_value={"events": [], "occurrences": []})

        async def upsert(channel, **kwargs):
            db.set_setting(kwargs["setting_key"], "999")
        with patch("hosts.gamerhq.event_cutover.owns_events", return_value=True), \
             patch.object(calendar, "upsert_fixed_message", AsyncMock(side_effect=upsert)) as publish, \
             patch("services.streamer_schedule.card_links", return_value={}):
            self.assertEqual(await calendar.sync(runtime, self.guild), "PUBLISHED")
            self.assertEqual(await calendar.sync(runtime, self.guild), "UNCHANGED")
        publish.assert_awaited_once()
        self.assertIsInstance(publish.call_args.kwargs["allowed_mentions"], discord.AllowedMentions)

    async def test_sync_does_nothing_without_running_event_manager(self):
        runtime = MagicMock()
        runtime.registry.contains.return_value = False
        runtime.call_management = AsyncMock()
        self.assertIsNone(await calendar.sync(runtime, self.guild))
        runtime.call_management.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
