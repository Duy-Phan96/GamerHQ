"""Streamer Hub weekly schedule projection (offline)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import streamer_schedule as schedule
from services.public_event_cards import PublicCard


def card(event_id, owner, start, *, official=True, recurring=True, title="Live with X", game="Valorant"):
    return PublicCard(event_id=event_id, title=title, game=game, description="", owner_id=str(owner),
                      start_at=start, registered=1, capacity=10, recurring=recurring, official=official)


class StreamerScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.guild = SimpleNamespace(id=5150)
        streamer = SimpleNamespace(roles=[SimpleNamespace(id=95)])
        member = SimpleNamespace(roles=[])
        self.guild.get_member = {60: streamer, 70: member}.get
        db.set_setting("managed_role:5150:streamer", "95")

    def test_only_official_events_hosted_by_streamers_are_slots(self):
        cards = {"a": card("a", 60, 2000), "b": card("b", 70, 1000), "c": card("c", 60, 500, official=False),
                 "d": card("d", 60, 1500)}
        self.assertEqual([c.event_id for c in schedule.slots(self.guild, cards)], ["d", "a"])
        db.set_setting("managed_role:5150:streamer", "")
        self.assertEqual(schedule.slots(self.guild, cards), [])

    def test_render_escapes_and_never_pings(self):
        text = schedule.render(self.guild, [card("a", 60, 1_800_000_000, title="@everyone **raid**")],
                               links={"a": "https://discord.com/channels/1/2/3"})
        self.assertTrue(text.startswith(schedule.HEADER))
        self.assertNotIn("@everyone", text.replace("@\u200beveryone", ""))
        self.assertIn("🎥 <@60>", text)
        self.assertIn("[Join](https://discord.com/channels/1/2/3)", text)
        self.assertIn("every week", text)
        empty = schedule.render(self.guild, [])
        self.assertIn("No streamer slots yet", empty)

    def test_slot_names_the_repeat_day_not_the_day_of_the_first_session(self):
        # 2027-01-15 is a Friday; the event repeats on Wednesdays.
        slot = card("a", 60, 1_800_000_000)
        days = schedule.repeat_days({"events": [{"id": "a", "config": {"weekdays": [2]}}, {"id": "b", "config": {}}]})
        self.assertIn("**Wednesday · ", schedule.render(self.guild, [slot], days=days))
        self.assertIn("**Monday + Thursday · ", schedule.render(self.guild, [slot], days={"a": [0, 3]}))
        self.assertIn("**Friday · ", schedule.render(self.guild, [slot]))

    def test_many_slots_keep_whole_lines_and_the_footer(self):
        cards = [card(str(i), 60, 10**9 + i, title="T" * 80) for i in range(40)]
        links = {str(i): "https://discord.com/channels/1350808662276444291/1583153129841492219/1583153129841492219"
                 for i in range(40)}
        text = schedule.render(self.guild, cards, links=links, applications="<#7>")
        self.assertLessEqual(len(text), 1990)
        self.assertEqual(text.count("[Join]("), text.count("1583153129841492219)"))
        self.assertIn(f"… and {40 - text.count('[Join](')} more", text)
        self.assertTrue(text.endswith("in <#7>. Streamers request their slot in the streamer guide."))

    async def test_sync_without_channel_does_nothing(self):
        runtime = MagicMock()
        runtime.call_management = AsyncMock()
        self.guild.get_channel = lambda _id: None
        db.set_setting(schedule.channel_key(self.guild.id), "")
        self.assertIsNone(await schedule.sync(runtime, self.guild))
        runtime.call_management.assert_not_awaited()

    async def test_sync_publishes_once_and_skips_unchanged(self):
        target = MagicMock(spec=discord.TextChannel)
        target.id = 777
        guide = SimpleNamespace(id=778, mention="<#778>")
        self.guild.text_channels = [target, guide]
        self.guild.get_channel = {777: target, 778: guide}.get
        db.set_setting("managed_channel:5150:streamer-guide", "778")
        db.set_setting(schedule.channel_key(self.guild.id), "777")
        db.set_setting(schedule.digest_key(self.guild.id), "")
        runtime = MagicMock()
        runtime.registry.contains.return_value = True
        runtime.state.is_enabled = AsyncMock(return_value=True)
        runtime.manager.is_running.return_value = True
        runtime.call_management = AsyncMock(return_value={"events": [], "occurrences": []})

        async def upsert(channel, **kwargs):
            db.set_setting(kwargs["setting_key"], "999")
        with patch("hosts.gamerhq.event_cutover.owns_events", return_value=True), \
             patch.object(schedule, "upsert_fixed_message", AsyncMock(side_effect=upsert)) as publish, \
             patch("services.community_structure_service.core_channel", return_value=None):
            self.assertEqual(await schedule.sync(runtime, self.guild), "PUBLISHED")
            self.assertEqual(await schedule.sync(runtime, self.guild), "UNCHANGED")
        publish.assert_awaited_once()
        self.assertIn("Streamers request their slot in <#778>.", publish.call_args.kwargs["content"])
        self.assertIsInstance(publish.call_args.kwargs["allowed_mentions"], discord.AllowedMentions)
