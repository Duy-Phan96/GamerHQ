"""Weekly team report: numbers, schedule and privacy (offline fakes)."""
import json
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.weekly_report import SettingsView, WeeklyReport
from database import db
from services import weekly_report as report
from services.server_service import ServerMessageError
from tests import test_onboarding as fixtures


def at(month, day, hour=12, year=2027):
    return datetime(year, month, day, hour, tzinfo=report.BERLIN).timestamp()


class WeeklyReportTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    def private(self, name='team-numbers'):
        room = MagicMock(spec=discord.TextChannel)
        room.id, room.name, room.mention, room.overwrites, room.send = 77, name, '<#77>', {}, AsyncMock()
        room.permissions_for = lambda target: discord.Permissions.all() if target == self.guild.me else discord.Permissions.none()
        return room

    async def asyncSetUp(self):
        self.guild.members, self.guild.voice_channels = [], []
        self.room = self.private()
        original = self.guild.get_channel
        self.guild.get_channel = lambda ident: self.room if ident == 77 else original(ident)
        report.configure(self.guild, channel=77)

    def member(self, joined, *, rejoin=False):
        self.guild.members.append(SimpleNamespace(bot=False, flags=SimpleNamespace(did_rejoin=rejoin),
                                                  joined_at=datetime.fromtimestamp(joined, report.BERLIN)))

    async def test_two_full_weeks_are_compared(self):
        # 2027-01-04 and 2027-01-11 are Mondays.
        report.set_enabled(self.guild, True, at(1, 4, 0))
        report.add(self.guild, at(1, 5), joined=4, left=1, voice=90)
        report.add(self.guild, at(1, 17, 23), joined=6, voice=600)
        for day in (5, 6, 7):
            self.member(at(1, day))
        self.member(at(1, 8), rejoin=True)
        text = report.build(self.guild, at(1, 18, 10), store=True)
        self.assertIn('11 Jan – 17 Jan', text)
        self.assertIn('**New members:** 6 (week before: 4, +2)', text)
        self.assertIn('**Members who left:** 0 (week before: 1, -1)', text)
        self.assertIn('**Hours together in voice:** 10 (week before: 1.5, +8.5)', text)
        self.assertIn('**Still here after a week:** 3 of 4 who joined 4 Jan – 10 Jan', text)
        self.assertNotIn('streamer links', text)
        # The stored 7-day result is next week's comparison.
        self.assertIn('(week before: 3 of 4)', report.build(self.guild, at(1, 25, 10)))

    async def test_first_week_says_that_it_is_incomplete(self):
        report.set_enabled(self.guild, True, at(1, 6))
        report.add(self.guild, at(1, 7), joined=2)
        text = report.build(self.guild, at(1, 11, 10))
        self.assertIn('**New members:** 2', text)
        self.assertNotIn('week before:', text)
        self.assertIn('not complete', text)

    async def test_sent_once_on_the_chosen_day(self):
        report.set_enabled(self.guild, True, at(1, 6))
        report.configure(self.guild, weekday=1)
        self.assertFalse(await report.send_due(self.guild, at(1, 6, 13)))
        self.assertFalse(await report.send_due(self.guild, at(1, 11, 23)))
        self.assertFalse(await report.send_due(self.guild, at(1, 12, 9)))
        self.assertTrue(await report.send_due(self.guild, at(1, 12, 10)))
        self.assertFalse(await report.send_due(self.guild, at(1, 12, 11)))
        self.assertFalse(await report.send_due(self.guild, at(1, 18, 11)))
        self.assertTrue(await report.send_due(self.guild, at(1, 21, 8)))  # Offline on Tuesday: later that week.
        self.assertEqual(self.room.send.await_count, 2)
        self.assertEqual(self.room.send.await_args.kwargs['allowed_mentions'].to_dict(),
                         discord.AllowedMentions.none().to_dict())

    async def test_public_channel_is_refused_also_later(self):
        public = self.private('general')
        public.permissions_for = lambda target: discord.Permissions.all()
        self.guild.get_channel = lambda ident: public
        with self.assertRaises(ServerMessageError):
            report.configure(self.guild, channel=77)
        with self.assertRaises(ServerMessageError):
            report.set_enabled(self.guild, True, at(1, 6))
        self.assertFalse(report.config(self.guild)['enabled'])
        self.guild.get_channel = lambda ident: self.room
        report.set_enabled(self.guild, True, at(1, 6))
        self.guild.get_channel = lambda ident: public
        self.assertFalse(await report.send_due(self.guild, at(1, 11, 10)))
        public.send.assert_not_awaited()
        self.assertIn('@everyone can view', report.status_text(self.guild))

    async def test_events_count_once_when_they_start(self):
        report.set_enabled(self.guild, True, at(1, 5))
        rows = [dict(status='active', startAt=int(at(1, 5, 20)), participants=['1', '2', '3']),
                dict(status='cancelled', startAt=int(at(1, 5, 20)), participants=['1']),
                dict(status='scheduled', startAt=int(at(1, 6, 20)), participants=['1', '2'])]
        for hour in (19, 21, 22):
            report.count_events(self.guild, {'occurrences': rows}, at(1, 5, hour))
        self.assertEqual(report.stats(self.guild)['weeks']['2027-01-04'], {'sessions': 1, 'players': 3})
        report.count_events(self.guild, {'occurrences': rows}, at(1, 6, 21))
        self.assertEqual(report.stats(self.guild)['weeks']['2027-01-04'], {'sessions': 2, 'players': 5})

    async def test_listeners_ignore_bots_and_returning_members_and_store_no_ids(self):
        cog = WeeklyReport(MagicMock())

        def person(ident, *, bot=False, rejoin=False):
            return SimpleNamespace(id=ident, bot=bot, guild=self.guild, flags=SimpleNamespace(did_rejoin=rejoin))
        await cog.on_member_join(person(900001))
        self.assertEqual(report.stats(self.guild)['weeks'], {})  # Off: nothing is counted.
        report.set_enabled(self.guild, True, report.now())
        for found in (person(900001), person(900002, bot=True), person(900003, rejoin=True)):
            await cog.on_member_join(found)
        await cog.on_member_remove(person(900001))
        self.assertEqual(list(report.stats(self.guild)['weeks'].values()), [{'joined': 1, 'left': 1}])
        self.assertNotIn('90000', json.dumps(report.stats(self.guild)))

    async def test_voice_counts_people_who_are_together(self):
        def room(ident, people, bots=0):
            return SimpleNamespace(id=ident, members=[SimpleNamespace(bot=False)] * people + [SimpleNamespace(bot=True)] * bots)
        self.guild.afk_channel = room(3, 5)
        self.guild.voice_channels = [room(1, 3, 1), room(2, 1, 1), self.guild.afk_channel]
        self.assertEqual(report.voice_minutes(self.guild), 3)

    def test_weeks_follow_berlin(self):
        self.assertEqual(report.monday(at(1, 11, 0)), date(2027, 1, 11))
        self.assertEqual(report.monday(at(1, 10, 23)), date(2027, 1, 4))

    async def test_settings_need_an_administrator(self):
        view = SettingsView(self.guild, 5)
        self.assertEqual([b.label for b in view.children if isinstance(b, discord.ui.Button)],
                         ['Turn On', 'Preview', 'Back to Management'])
        interaction = MagicMock()
        interaction.response.edit_message = AsyncMock()
        with patch('cogs.weekly_report.check_admin', AsyncMock(return_value=False)):
            await view.turn_on(interaction)
        self.assertFalse(report.config(self.guild)['enabled'])
        with patch('cogs.weekly_report.check_admin', AsyncMock(return_value=True)):
            await view.turn_on(interaction)
        self.assertTrue(report.config(self.guild)['enabled'])
        self.assertIn('✅ On', interaction.response.edit_message.await_args.kwargs['content'])
