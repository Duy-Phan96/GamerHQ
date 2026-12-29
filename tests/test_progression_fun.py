"""Collector signal, member texts and the extended catalogue (Progression 0.6.0)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from services import progression_fun as fun

class CollectorTests(unittest.TestCase):
    def test_collector_needs_ten_games(self):
        self.assertEqual(fun.collector_signal(1, 7, 9, 10, 5)['provider'], 'profile')
        self.assertIsNone(fun.collector_signal(1, 7, 10, 11, 5))
        self.assertIsNone(fun.collector_signal(1, 7, 3, 9, 5))


class CelebrationTests(unittest.IsolatedAsyncioTestCase):
    def test_only_special_unlocks_have_a_public_text(self):
        member = SimpleNamespace(mention='<@7>')
        self.assertIsNone(fun.celebration_text(member, {'name': 'Test Owl', 'emoji': '🧪', 'kind': 'hidden'}))
        self.assertIsNone(fun.celebration_text(member, {'name': 'Collector', 'kind': 'standard'}))
        self.assertIn('GamerHQ Legend', fun.celebration_text(member, {'name': 'GamerHQ Legend', 'kind': 'special'}))

    async def test_hidden_unlocks_stay_private_and_legend_is_posted_without_pings(self):
        from cogs import progression_activity
        channel = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(id=1, get_member=lambda _: SimpleNamespace(mention='<@7>'))
        response = {'unlockedAchievements': (
            {'id': 'collector', 'name': 'Collector', 'kind': 'standard'},
            {'id': 'test-find', 'name': 'Test Find', 'kind': 'hidden'},
            {'id': 'gamerhq-legend', 'name': 'GamerHQ Legend', 'kind': 'special'})}
        with patch('services.progression_structure.find_channel', return_value=channel):
            sent = await progression_activity.celebrate_unlocks(guild, {'memberId': 7}, response)
        self.assertEqual(sent, 1)
        args, kwargs = channel.send.call_args
        self.assertIn('GamerHQ Legend', args[0])
        self.assertNotIn('Test Find', args[0])
        self.assertFalse(kwargs['allowed_mentions'].users)

    async def test_a_hidden_find_is_told_privately_once(self):
        from cogs import progression_activity
        member = SimpleNamespace(id=7, bot=False, display_name='Mina', mention='<@7>', send=AsyncMock())
        guild = SimpleNamespace(id=1, name='GamerHQ', get_member={7: member}.get)
        hidden = {'id': 'test-find', 'name': 'Test Find', 'emoji': '🧪', 'kind': 'hidden', 'xp': 25, 'totalOccurrences': 1}
        response = {'unlockedAchievements': ({'id': 'collector', 'name': 'Collector', 'kind': 'standard'}, hidden)}
        with patch('services.server_log_service.emit', AsyncMock(return_value=True)) as staff_log:
            await progression_activity.emit_progression_award_notice(guild, {'memberId': 7}, response)
            text = member.send.await_args.args[0]
            self.assertIn('You discovered a hidden achievement in **GamerHQ**', text)
            self.assertIn('🧪 **Test Find** · +25 XP', text)
            self.assertNotIn('Collector', text)
            # An achievement reached again is no discovery any more; closed DMs change nothing else.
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
        runtime = self.runtime((fun.CATALOG_SETUP_API,), added=('test-owl', 'gamerhq-legend'))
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
