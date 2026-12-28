"""Status per area in `/server manage`, based on the read-only Server Check."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest

import discord

from services import area_status
from services.health_service import Finding
from tests import test_onboarding

DATABASE = Finding('Database', 'PASS', 'ok')


class SummaryTests(unittest.TestCase):
    def test_findings_land_in_the_area_that_can_fix_them(self):
        areas = area_status.summarize([
            DATABASE,
            Finding('Ticket System', 'MANUAL_REVIEW', 'x'),
            Finding('Game role', 'MANUAL_REVIEW', 'one'), Finding('Game role', 'MANUAL_REVIEW', 'two'),
            Finding('Game channel order', 'REPAIRABLE', 'x'),
            Finding('Managed changes: repair_failed', 'CRITICAL', 'x'),
        ])
        self.assertEqual(areas['Server & Structure'], area_status.AreaStatus('✅', ()))
        self.assertEqual(areas['Members'].icon, '⚠️')
        self.assertEqual([title for title, _ in areas['Community Features'].open_points],
                         ['Game role mapping', 'Game channel order'])
        self.assertEqual(areas['Logs'].icon, '❌')

    def test_unchecked_areas_are_not_reported_as_ready(self):
        areas = area_status.summarize([Finding('Database', 'CRITICAL', 'missing')])
        self.assertEqual(list(areas), ['Server & Structure'])

    def test_optional_points_do_not_count_and_unknown_findings_stay_separate(self):
        areas = area_status.summarize([
            DATABASE, Finding('Instant Gaming bot', 'WARN', 'x'),
            Finding('New check A', 'WARN', 'x'), Finding('New check B', 'WARN', 'x')])
        self.assertEqual(areas['Community Features'], area_status.AreaStatus('✅', ()))
        self.assertEqual(len(areas['Server & Structure'].open_points), 2)

    def test_results_expire_and_belong_to_one_server(self):
        self.addCleanup(area_status._results.clear)
        area_status.remember(1, [DATABASE], now=1000)
        self.assertTrue(area_status.is_fresh(1, now=1030))
        self.assertFalse(area_status.is_fresh(1, now=1100))
        self.assertIsNotNone(area_status.latest(1, now=1100))
        self.assertIsNone(area_status.latest(1, now=1000 + area_status.MAX_AGE + 1))
        self.assertIsNone(area_status.latest(2, now=1000))


class MenuTests(unittest.IsolatedAsyncioTestCase):
    setUp = test_onboarding.OnboardingTests.setUp

    def interaction(self):
        self.addCleanup(area_status._results.clear)
        area_status._results.clear()
        self.guild.owner_id = 42
        owner = SimpleNamespace(id=42, guild_permissions=discord.Permissions(administrator=True))
        self.guild.members = [owner]
        return SimpleNamespace(
            guild=self.guild, user=owner, client=SimpleNamespace(),
            response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock(),
                                     is_done=lambda: False),
            followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    async def test_same_points_take_one_line_with_their_number(self):
        from cogs.server_management import ManageAreaView
        self.interaction()
        unknown = [Finding(f'Unknown thing {n}', 'MANUAL_REVIEW', 'x') for n in range(4)]
        area_status.remember(self.guild.id, [DATABASE, *unknown])
        text = ManageAreaView(self.guild, 42, ('Server & Structure', 'Intro', ())).text()
        self.assertIn('**4 to review**', text)
        self.assertEqual(text.count('Additional diagnostic finding'), 1)
        self.assertIn('(4×)', text)
        self.assertNotIn('more', text)

    async def test_menu_opens_first_and_gets_the_status_afterwards(self):
        from cogs.server_management import MANAGE_AREAS, ManageAreaView, open_manage
        interaction = self.interaction()

        async def scan(*_args, **kwargs):
            interaction.edit_original_response.assert_awaited_once()
            self.assertFalse(kwargs['messages'])
            return [DATABASE, Finding('Ticket System', 'MANUAL_REVIEW', 'private detail')]

        with patch('services.health_service.scan', side_effect=scan) as run:
            await open_manage(interaction)
            first, second = interaction.edit_original_response.await_args_list
            self.assertIn('• **Members**', first.kwargs['content'])
            self.assertIn('✅ **Server & Structure**', second.kwargs['content'])
            self.assertIn('⚠️ **Members**', second.kwargs['content'])
            self.assertIn('**1 to review**', second.kwargs['content'])
            self.assertIn('• **Logs**', second.kwargs['content'])
            self.assertNotIn('view', second.kwargs)
            self.assertLess(len(second.kwargs['content']), 2000)
            await open_manage(interaction)
            self.assertEqual(run.call_count, 1)   # a fresh result is reused
        text = ManageAreaView(self.guild, 42, MANAGE_AREAS[1]).text()
        self.assertIn('**Support tickets**', text)
        self.assertNotIn('private detail', text)
        self.assertIn('nothing to do here', ManageAreaView(self.guild, 42, MANAGE_AREAS[0]).text())

    async def test_late_status_never_replaces_an_opened_screen(self):
        from cogs.server_management import open_manage
        interaction = self.interaction()

        async def scan(*_args, **_kwargs):
            view = interaction.edit_original_response.await_args.kwargs['view']
            self.assertTrue(await view.interaction_check(interaction))
            return [DATABASE]

        with patch('services.health_service.scan', side_effect=scan):
            await open_manage(interaction)
        interaction.edit_original_response.assert_awaited_once()

    async def test_failed_check_keeps_the_menu(self):
        from cogs.server_management import open_manage
        interaction = self.interaction()
        with patch('services.health_service.scan', side_effect=TimeoutError), \
                self.assertLogs('cogs.server_management', 'WARNING'):
            await open_manage(interaction)
        interaction.edit_original_response.assert_awaited_once()
        self.assertIsNone(area_status.latest(self.guild.id))
