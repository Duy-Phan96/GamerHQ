"""Event calendar projection, rendering and channel creation (offline)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import event_calendar as calendar
from services.server_service import upsert_fixed_message

NOW = 1_800_000_000  # Friday 2027-01-15 08:00 UTC


def event(event_id, *, name="Game Night", kind="recurring", visibility="public", status="active",
          official=False, owner="60", game="Valorant", players=10):
    return {"id": event_id, "status": status, "ownerId": owner, "official": official,
            "config": {"name": name, "kind": kind, "visibility": visibility, "game": game,
                       "maxPlayers": players, "durationMinutes": 60}}


def occ(event_id, start, *, status="scheduled", participants=("1",)):
    return {"eventId": event_id, "startAt": start, "status": status, "participants": list(participants)}


def body(view):
    return "\n".join(item.content for item in view.walk_children() if isinstance(item, discord.ui.TextDisplay))


def buttons(view):
    return [item for item in view.walk_children() if isinstance(item, discord.ui.Button)]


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
        view = calendar.render(self.guild, items, links={"a": "https://discord.com/channels/1/2/3"}, now=NOW)
        text = body(view)
        self.assertTrue(text.startswith(calendar.HEADER))
        self.assertNotIn("@everyone", text.replace("@\u200beveryone", ""))
        self.assertIn("## Today · Friday, 15 Jan", text)
        self.assertIn("## Tomorrow · Saturday, 16 Jan", text)
        self.assertIn(f"### Game Night\n🕒 **<t:{NOW + 86400}:t>** · 🎮 Valorant\n"
                      "-# 👤 <@60> · 👥 1/10 · 🏆 official · 🔁 weekly", text)
        self.assertEqual([(b.label, b.url) for b in buttons(view)], [("Details", "https://discord.com/channels/1/2/3")])
        self.assertIn("No events planned yet", body(calendar.render(self.guild, [], now=NOW)))

    def test_render_stays_under_discord_limits(self):
        for step in (3600, 86400 // 4, 86400):
            snapshot = {"events": [event(str(i), name="X" * 100, game="Y" * 100) for i in range(60)],
                        "occurrences": [occ(str(i), NOW + i * step) for i in range(60)]}
            view = calendar.render(self.guild, calendar.sessions(snapshot, now=NOW), now=NOW,
                                   links={str(i): "https://discord.com/channels/1/2/3" for i in range(60)})
            self.assertLessEqual(view.total_children_count, 40)
            self.assertLessEqual(view.content_length(), 4000)
            self.assertGreaterEqual(len(buttons(view)), 9)
            self.assertIn("more in #events", body(view))
            self.assertTrue(body(view).endswith("#suggest-event."))

    def test_calendar_message_is_recognised_in_both_formats(self):
        layout = SimpleNamespace(content="", components=[SimpleNamespace(content=calendar.HEADER + "\nText")])
        self.assertTrue(calendar.is_calendar(layout))
        self.assertTrue(calendar.is_calendar(SimpleNamespace(content=calendar.HEADER + "\nold", components=[])))
        self.assertFalse(calendar.is_calendar(SimpleNamespace(content="", components=[])))
        self.assertFalse(calendar.is_calendar(SimpleNamespace(content="Hi", components=[SimpleNamespace()])))

    async def test_old_text_message_is_edited_into_the_layout(self):
        old = SimpleNamespace(id=999, author=SimpleNamespace(id=1), type=discord.MessageType.default,
                              content=calendar.HEADER + "\nold", components=[], embeds=[], attachments=[],
                              edit=AsyncMock(return_value=None))
        channel = SimpleNamespace(id=777, guild=SimpleNamespace(id=6160, me=SimpleNamespace(id=1)),
                                  fetch_message=AsyncMock(return_value=old), send=AsyncMock())
        db.set_setting(calendar.message_key(6160), "999")
        view = calendar.render(self.guild, [], now=NOW)
        with patch("services.message_reconciliation.history_snapshot", AsyncMock(return_value=({999: old}, 1))), \
             patch("services.managed_message_service.specs", return_value={}):
            await upsert_fixed_message(channel, setting_key=calendar.message_key(6160), content=None, view=view,
                                       recover_match=calendar.is_calendar)
        channel.send.assert_not_awaited()
        self.assertIsNone(old.edit.await_args.kwargs["content"])
        self.assertIs(old.edit.await_args.kwargs["view"], view)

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
