"""Follow from member cards: consent, one message per event, public events only."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import contact_settings, contact_switch, member_card_buttons, member_follows as follows, say_hi
from services.contact_settings import ContactSettingsView

NOW = 1_798_538_400


def event(ident, *, visibility="public", status="active", revoked=()):
    return {"id": ident, "status": status, "revokedAccess": list(revoked),
            "config": {"name": f"Event {ident}", "visibility": visibility}}


def session(ident, *players, start=NOW + 86400):
    return {"eventId": ident, "startAt": start, "status": "scheduled", "participants": [str(p) for p in players]}


class FollowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.links = lambda _guild, ident: f"https://discord.com/channels/100/5/{ident}"
        for patcher in (patch.object(db, "DB_PATH", Path(temp.name) / "test.db"),
                        patch.object(contact_switch, "MEMBER_CARDS", True),
                        patch("services.event_reminders.public_card_url", side_effect=lambda *a: self.links(*a)),
                        patch("services.profile_directory_service.card_link", AsyncMock(return_value=None))):
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        self.people = {i: MagicMock(spec=discord.Member, id=i, bot=False, display_name=f"M{i}", send=AsyncMock())
                       for i in range(1, 6)}
        self.guild = SimpleNamespace(id=100, name="GamerHQ", unavailable=False,
                                     fetch_member=AsyncMock(side_effect=lambda i: self.people[i]))
        contact_switch.set_available(100, True)
        follows.set_allowed(100, 1, True)
        follows.toggle(100, 2, 1)

    async def cycle(self, events, sessions, now):
        with patch("services.event_calendar.read_snapshot",
                   AsyncMock(return_value={"events": events, "occurrences": sessions})):
            await follows.sync(None, self.guild, now=now)

    def sent(self, member=2):
        return self.people[member].send.await_count

    async def test_one_message_after_the_delay_even_when_joining_again(self):
        await self.cycle([event("a")], [session("a")], NOW)
        await self.cycle([event("a")], [session("a", 1)], NOW + 30)
        self.assertEqual(self.sent(), 0)
        await self.cycle([event("a")], [session("a", 1)], NOW + 90)
        self.assertEqual(self.sent(), 1)
        call = self.people[2].send.await_args
        self.assertIn("**M1** joined **Event a**", call.args[0])
        self.assertEqual(call.kwargs["view"].children[0].url, "https://discord.com/channels/100/5/a")
        self.assertEqual(call.kwargs["allowed_mentions"].to_dict(), {"parse": []})
        await self.cycle([event("a")], [session("a")], NOW + 120)
        for later in (150, 300, 86400 * 2):  # again, and the next date of a recurring event
            await self.cycle([event("a")], [session("a", 1, start=NOW + later + 9000)], NOW + later)
        self.assertEqual(self.sent(), 1)

    async def test_known_private_left_and_shared_events_stay_silent(self):
        first = [event("old")], [session("old", 1)]
        await self.cycle(*first, NOW)  # already joined when the switch was turned on
        events = [event("old"), event("private", visibility="private"), event("left"), event("shared"),
                  event("out", revoked=("1",))]
        await self.cycle(events, [session("old", 1), session("private", 1), session("left", 1),
                                  session("shared", 1, 2), session("out", 1)], NOW + 30)
        for later in (100, 200):
            await self.cycle(events, [session("old", 1), session("private", 1), session("left"),
                                      session("shared", 1, 2), session("out", 1)], NOW + later)
        self.assertEqual(self.sent(), 0)

    async def test_hosting_counts_like_joining_and_says_so(self):
        hosted, assisted = {**event("a"), "ownerId": "1"}, event("b")
        db.set_setting("event_cohosts:100:b", "[1]")
        await self.cycle([], [], NOW)
        for later in (30, 100):
            await self.cycle([hosted, assisted], [session("a"), session("b", 1)], NOW + later)
        self.assertEqual(sorted(call.args[0].splitlines()[0] for call in self.people[2].send.await_args_list),
                         ["⭐ **M1** hosts **Event a** on GamerHQ.", "⭐ **M1** hosts **Event b** on GamerHQ."])

    async def test_waits_for_the_public_card_and_never_retries(self):
        await self.cycle([event("a")], [], NOW)
        ready, self.links = self.links, lambda *_: None
        await self.cycle([event("a")], [session("a", 1)], NOW + 30)
        await self.cycle([event("a")], [session("a", 1)], NOW + 200)
        self.assertEqual(self.sent(), 0)
        self.links = ready
        self.people[2].send.side_effect = RuntimeError("lost answer")
        for later in (230, 260):
            await self.cycle([event("a")], [session("a", 1)], NOW + later)
        self.assertEqual(self.sent(), 1)

    async def test_unfollow_switch_off_and_departure(self):
        follows.toggle(100, 3, 1)
        self.assertEqual(follows.count(100, 1), 2)
        self.assertFalse(follows.toggle(100, 3, 1))
        follows.forget(100, 2)
        self.assertEqual(follows.count(100, 1), 0)
        follows.toggle(100, 2, 1)
        follows.set_allowed(100, 1, False)
        with self.assertRaisesRegex(follows.FollowError, "can't be followed"):
            follows.toggle(100, 2, 1)
        follows.set_allowed(100, 1, True)
        self.assertEqual(follows.count(100, 1), 0)
        with patch.object(follows, "FOLLOW_LIMIT", 0), self.assertRaisesRegex(follows.FollowError, "up to"):
            follows.toggle(100, 2, 1)

    async def test_leaving_ends_follows_without_a_card_and_deletes_the_say_hi_switch(self):
        from cogs.progression_activity import ProgressionActivity
        say_hi.set_enabled(100, 2, False)
        say_hi.set_enabled(100, 3, False)
        # Member 2 follows someone but has no member card record.
        await ProgressionActivity.on_raw_member_remove(
            MagicMock(), SimpleNamespace(guild_id=100, user=SimpleNamespace(id=2, bot=False)))
        self.assertEqual(follows.count(100, 1), 0)
        self.assertTrue(say_hi.enabled(100, 2))
        self.assertFalse(say_hi.enabled(100, 3))

    async def test_departures_missed_while_offline(self):
        for member in (3, 4, 5):
            follows.toggle(100, member, 1)
        follows.set_allowed(100, 5, True)
        for member in (2, 4):
            say_hi.set_enabled(100, member, False)
        now = datetime.now(timezone.utc)
        for member in (1, 4):
            self.people[member].joined_at = now - timedelta(days=9)
        self.people[3].joined_at = now + timedelta(minutes=5)  # left and is back already
        self.people[5].joined_at = None
        gone = discord.NotFound(MagicMock(status=404), {"code": 10007, "message": "Unknown Member"})

        async def fetch(ident):
            if ident == 2:
                raise gone
            return self.people[ident]
        self.guild.get_member, self.guild.fetch_member = lambda _ident: None, fetch
        await contact_settings.forget_departed(self.guild)
        self.assertEqual(follows._load(100)["followers"], {"1": ["4", "5"], "5": []})
        self.assertEqual(say_hi.switched_off(100), {"4"})
        gone.code = 0  # an unclear answer deletes nothing and is tried again
        follows.toggle(100, 2, 1)
        with self.assertRaises(discord.NotFound):
            await contact_settings.forget_departed(self.guild)
        self.assertEqual(follows.count(100, 1), 3)

    async def test_server_switch_hides_follow_and_never_reports_joins_from_the_pause(self):
        await self.cycle([event("a")], [], NOW)
        contact_switch.set_available(100, False)
        self.assertFalse(follows.allowed(100, 1))
        with self.assertRaisesRegex(follows.FollowError, "can't be followed"):
            follows.toggle(100, 3, 1)
        self.assertEqual([item.label for item in member_card_buttons.view(100, 1).children], ["Message"])
        interaction = SimpleNamespace(response=SimpleNamespace(edit_message=AsyncMock()))
        self.assertFalse(await ContactSettingsView(100, 1).interaction_check(interaction))
        for later in (30, 200):
            await self.cycle([event("a")], [session("a", 1)], NOW + later)
        contact_switch.set_available(100, True)
        self.assertEqual(follows.count(100, 1), 1)
        for later in (230, 400):
            await self.cycle([event("a")], [session("a", 1)], NOW + later)
        self.assertEqual(self.sent(), 0)

    async def test_button_shows_only_with_consent(self):
        def labels(member):
            return [item.item.label if hasattr(item, "item") else item.label
                    for item in member_card_buttons.view(100, member).children]
        self.assertEqual(labels(1), ["Message", "Say Hi", "Follow"])
        self.assertEqual(labels(2), ["Message", "Say Hi"])
        view = ContactSettingsView(100, 2)
        self.assertEqual(view.follow.label, "Let Members Follow Me")
        interaction = SimpleNamespace(guild=self.guild, response=SimpleNamespace(edit_message=AsyncMock()))
        with patch("services.profile_directory_service.sync_card", AsyncMock()) as card, \
                patch("services.streamer_area.refresh_cards", AsyncMock()):
            await view.follow.callback(interaction)
        card.assert_awaited_once_with(self.guild, 2)
        self.assertTrue(follows.allowed(100, 2))
        self.assertIn("0 followers", interaction.response.edit_message.await_args.kwargs["content"])

    async def test_frozen_member_cards_leave_follow_to_streamers(self):
        with patch.object(contact_switch, "MEMBER_CARDS", False), \
                patch("services.streamer_area.is_streamer", side_effect=lambda member: member is self.people[1]):
            self.assertEqual([item.label for item in member_card_buttons.view(100, 1).children], ["Message"])
            self.assertEqual([item.label for item in ContactSettingsView(100, 1).children],
                             ["Stop Letting Members Follow Me"])
            self.assertNotIn("Say Hi", ContactSettingsView(100, 1).text())
            with self.assertRaisesRegex(say_hi.SayHiError, "not enabled"):
                await say_hi.send(self.guild, self.people[2], 1)
            follows.set_allowed(100, 3, True)
            follows.toggle(100, 2, 3)
            self.guild.get_member = self.people.get
            for member, answer in ((1, "no longer follow"), (1, "You follow"), (3, "can't be followed")):
                click = SimpleNamespace(guild=self.guild, user=self.people[2],
                                        response=SimpleNamespace(send_message=AsyncMock()))
                await follows.FollowButton(member).callback(click)
                self.assertIn(answer, click.response.send_message.await_args.args[0])
            await self.cycle([event("a"), event("b")], [], NOW)
            for later in (30, 100):
                await self.cycle([event("a"), event("b")], [session("a", 1), session("b", 3)], NOW + later)
            self.assertEqual(self.sent(), 1)
            self.assertIn("Event a", self.people[2].send.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
