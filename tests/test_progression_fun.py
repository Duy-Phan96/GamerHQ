"""Fun and holiday achievement signals (Progression 0.6.0 catalogue)."""
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import discord

from services import progression_fun as fun

BERLIN = ZoneInfo('Europe/Berlin')


def at(*parts):
    return int(datetime(*parts, tzinfo=BERLIN).timestamp())


def minute(*parts):
    return at(*parts) // 60


class CalendarTests(unittest.TestCase):
    def test_easter_dates(self):
        self.assertEqual(fun.easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(fun.easter_sunday(2027), date(2027, 3, 28))
        self.assertEqual(fun.easter_sunday(2028), date(2028, 4, 16))

    def test_holidays_use_local_days(self):
        self.assertEqual(fun.holiday(at(2026, 12, 24, 0, 30)), 'christmas')
        self.assertEqual(fun.holiday(at(2026, 12, 26, 23, 59)), 'christmas')
        self.assertIsNone(fun.holiday(at(2026, 12, 27, 0, 0)))
        self.assertEqual(fun.holiday(at(2027, 10, 31, 20, 0)), 'halloween')
        self.assertEqual(fun.holiday(at(2027, 3, 29, 12, 0)), 'easter')
        self.assertIsNone(fun.holiday(at(2027, 3, 30, 12, 0)))

    def test_new_year_window(self):
        self.assertTrue(fun.is_new_year_moment(at(2027, 1, 1, 0, 0)))
        self.assertTrue(fun.is_new_year_moment(at(2027, 1, 1, 0, 4)))
        self.assertFalse(fun.is_new_year_moment(at(2027, 1, 1, 0, 5)))
        self.assertFalse(fun.is_new_year_moment(at(2026, 12, 31, 23, 59)))


class MessageSignalTests(unittest.TestCase):
    def names(self, stamp):
        return [p['signal'] for p in fun.message_signals(1, 7, datetime.fromtimestamp(stamp, BERLIN))]

    def test_leet_and_blaze_in_summer_and_winter_time(self):
        self.assertEqual(self.names(at(2027, 7, 1, 13, 37, 30)), ['leet_timing'])
        self.assertEqual(self.names(at(2027, 2, 1, 13, 37, 1)), ['leet_timing'])
        self.assertEqual(self.names(at(2027, 2, 1, 4, 20)), ['blaze_it'])
        self.assertEqual(self.names(at(2027, 2, 1, 16, 20, 59)), ['blaze_it'])
        self.assertEqual(self.names(at(2027, 2, 1, 13, 38)), [])

    def test_one_dedupe_key_per_local_day_and_holiday_per_year(self):
        first = fun.message_signals(1, 7, datetime.fromtimestamp(at(2027, 2, 1, 4, 20, 1), BERLIN))
        second = fun.message_signals(1, 7, datetime.fromtimestamp(at(2027, 2, 1, 16, 20, 1), BERLIN))
        self.assertEqual(first[0]['dedupeKey'], second[0]['dedupeKey'])
        xmas = fun.message_signals(1, 7, datetime.fromtimestamp(at(2026, 12, 25, 13, 37), BERLIN))
        self.assertEqual([p['signal'] for p in xmas], ['leet_timing', 'christmas'])
        self.assertTrue(xmas[1]['dedupeKey'].endswith(':2026'))

    def test_early_bird_and_collector(self):
        self.assertEqual(fun.early_bird_signal(1, 7, 'e1', at(2027, 2, 1, 6, 30))['signal'], 'early_bird')
        self.assertIsNone(fun.early_bird_signal(1, 7, 'e1', at(2027, 2, 1, 8, 0)))
        self.assertIsNone(fun.early_bird_signal(1, 7, 'e1', at(2027, 2, 1, 4, 59)))
        self.assertEqual(fun.collector_signal(1, 7, 9, 10, 5)['provider'], 'profile')
        self.assertIsNone(fun.collector_signal(1, 7, 10, 11, 5))
        self.assertIsNone(fun.collector_signal(1, 7, 3, 9, 5))


class VoiceTrackerTests(unittest.TestCase):
    def run_minutes(self, tracker, start, count, present, alone=()):
        out = []
        for offset in range(count):
            out.extend(tracker.sample(1, present, alone, start + offset))
        return out

    def test_night_owl_after_one_hour_once_per_night(self):
        tracker = fun.FunVoiceTracker()
        out = self.run_minutes(tracker, minute(2027, 2, 2, 2, 0), 59, {7, 8})
        self.assertEqual(out, [])
        out = self.run_minutes(tracker, minute(2027, 2, 2, 2, 59), 90, {7, 8})
        self.assertEqual(sorted(p['memberId'] for p in out if p['signal'] == 'night_owl'), [7, 8])
        self.assertEqual(self.run_minutes(tracker, minute(2027, 2, 3, 1, 0), 30, {7}), [])

    def test_marathon_needs_unbroken_day(self):
        tracker = fun.FunVoiceTracker()
        start = minute(2027, 2, 2, 12, 0)
        self.run_minutes(tracker, start, 600, {7})
        tracker.sample(1, set(), set(), start + 600)  # left voice
        out = self.run_minutes(tracker, start + 610, 24 * 60, {7})
        self.assertEqual([p['signal'] for p in out if p['signal'] == 'voice_marathon'], [])
        out = self.run_minutes(tracker, start + 610 + 24 * 60, 3, {7})
        self.assertEqual([p['signal'] for p in out if p['signal'] == 'voice_marathon'], ['voice_marathon'])

    def test_alone_hours_accumulate_across_sessions(self):
        tracker = fun.FunVoiceTracker()
        start = minute(2027, 2, 2, 12, 0)
        self.assertEqual(self.run_minutes(tracker, start, 40, {7}, {7}), [])
        self.run_minutes(tracker, start + 40, 30, {7, 8})  # company does not count
        out = self.run_minutes(tracker, start + 100, 20, {7}, {7})
        self.assertEqual([p['signal'] for p in out], ['alone_voice_hour'])

    def test_new_year_and_holiday_presence_once(self):
        tracker = fun.FunVoiceTracker()
        out = self.run_minutes(tracker, minute(2026, 12, 31, 23, 58), 10, {7})
        self.assertEqual([p['signal'] for p in out], ['new_year'])
        tracker = fun.FunVoiceTracker()
        out = self.run_minutes(tracker, minute(2026, 12, 24, 20, 0), 30, {7, 8})
        self.assertEqual(sorted(p['memberId'] for p in out), [7, 8])
        self.assertEqual({p['signal'] for p in out}, {'christmas'})


class CelebrationTests(unittest.IsolatedAsyncioTestCase):
    def test_only_special_unlocks_have_a_public_text(self):
        member = SimpleNamespace(mention='<@7>')
        self.assertIsNone(fun.celebration_text(member, {'name': 'Night Owl', 'emoji': '🦉', 'kind': 'hidden'}))
        self.assertIsNone(fun.celebration_text(member, {'name': 'Collector', 'kind': 'standard'}))
        self.assertIn('GamerHQ Legend', fun.celebration_text(member, {'name': 'GamerHQ Legend', 'kind': 'special'}))

    async def test_hidden_unlocks_stay_private_and_legend_is_posted_without_pings(self):
        from cogs import progression_activity
        channel = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(id=1, get_member=lambda _: SimpleNamespace(mention='<@7>'))
        response = {'unlockedAchievements': (
            {'id': 'collector', 'name': 'Collector', 'kind': 'standard'},
            {'id': 'marathon', 'name': 'Marathon', 'kind': 'hidden'},
            {'id': 'gamerhq-legend', 'name': 'GamerHQ Legend', 'kind': 'special'})}
        with patch('services.progression_structure.find_channel', return_value=channel):
            sent = await progression_activity.celebrate_unlocks(guild, {'memberId': 7}, response)
        self.assertEqual(sent, 1)
        args, kwargs = channel.send.call_args
        self.assertIn('GamerHQ Legend', args[0])
        self.assertNotIn('Marathon', args[0])
        self.assertFalse(kwargs['allowed_mentions'].users)

    async def test_a_hidden_find_is_told_privately_once(self):
        from cogs import progression_activity
        member = SimpleNamespace(id=7, bot=False, display_name='Mina', mention='<@7>', send=AsyncMock())
        guild = SimpleNamespace(id=1, name='GamerHQ', get_member={7: member}.get)
        hidden = {'id': 'marathon', 'name': 'Marathon', 'emoji': '🏃', 'kind': 'hidden', 'xp': 25, 'totalOccurrences': 1}
        response = {'unlockedAchievements': ({'id': 'collector', 'name': 'Collector', 'kind': 'standard'}, hidden)}
        with patch('services.server_log_service.emit', AsyncMock(return_value=True)) as staff_log:
            await progression_activity.emit_progression_award_notice(guild, {'memberId': 7}, response)
            text = member.send.await_args.args[0]
            self.assertIn('You discovered a hidden achievement in **GamerHQ**', text)
            self.assertIn('🏃 **Marathon** · +25 XP', text)
            self.assertNotIn('Collector', text)
            # A holiday that comes back next year is no discovery any more; closed DMs change nothing else.
            again = {'unlockedAchievements': ({**hidden, 'totalOccurrences': 2},)}
            self.assertFalse(await progression_activity.notify_hidden_finds(guild, {'memberId': 7}, again))
            member.send.assert_awaited_once()
            for refused in (discord.Forbidden(MagicMock(status=403, reason=''), 'closed'), PermissionError('two servers')):
                member.send.side_effect = refused
                self.assertFalse(await progression_activity.notify_hidden_finds(guild, {'memberId': 7}, response))
                self.assertTrue(await progression_activity.emit_progression_award_notice(
                    guild, {'memberId': 7}, response))
        self.assertEqual(staff_log.await_count, 3)

    async def test_missing_or_ambiguous_channel_skips(self):
        from cogs import progression_activity
        guild = SimpleNamespace(id=1, get_member=lambda _: None)
        response = {'unlockedAchievements': ({'name': 'GamerHQ Legend', 'kind': 'special'},)}
        with patch('services.progression_structure.find_channel', side_effect=ValueError('MANUAL_REVIEW')):
            self.assertEqual(await progression_activity.celebrate_unlocks(guild, {}, response), 0)


class CatalogSetupTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self, exposes, added=()):
        manifest = SimpleNamespace(management_apis=SimpleNamespace(
            exposes=tuple(SimpleNamespace(id=item) for item in exposes)))
        registry = SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest))

        async def call(**kwargs):
            if kwargs['contract_id'] == fun.CATALOG_SETUP_API:
                return {'added': added}
            return {'config': {'revision': 9, 'achievements': [{'id': 'gamerhq-legend', 'enabled': True}]}}
        return SimpleNamespace(registry=registry, call_management=AsyncMock(side_effect=call))

    async def test_adds_once_and_reloads_config(self):
        from services import progression_structure
        runtime = self.runtime((fun.CATALOG_SETUP_API,), added=('night-owl', 'gamerhq-legend'))
        changed = []
        config = await progression_structure.ensure_catalog(runtime, SimpleNamespace(id=1), {'revision': 8}, changed)
        self.assertEqual(config['revision'], 9)
        self.assertEqual(len(changed), 1)
        self.assertIn('GamerHQ Legend', progression_structure.hidden_note(config))

    async def test_noop_when_nothing_added_or_old_skill(self):
        from services import progression_structure
        changed = []
        runtime = self.runtime((fun.CATALOG_SETUP_API,))
        self.assertEqual(await progression_structure.ensure_catalog(runtime, SimpleNamespace(id=1),
                                                                    {'revision': 8}, changed), {'revision': 8})
        old = self.runtime(('progression.get-config.v1',))
        self.assertEqual(await progression_structure.ensure_catalog(old, SimpleNamespace(id=1),
                                                                    {'revision': 8}, changed), {'revision': 8})
        old.call_management.assert_not_called()
        self.assertEqual(changed, [])
        self.assertNotIn('Legend', progression_structure.hidden_note({'achievements': []}))


if __name__ == '__main__':
    unittest.main()
