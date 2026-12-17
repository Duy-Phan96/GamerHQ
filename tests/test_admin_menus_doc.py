"""docs/ADMIN_MENUS.md must name every top-level admin button that exists in code."""
from pathlib import Path
from types import SimpleNamespace
import unittest

import discord
from tests import test_onboarding

DOC = (Path(__file__).resolve().parents[1] / 'docs' / 'ADMIN_MENUS.md').read_text(encoding='utf-8')


class AdminMenusDocTests(unittest.IsolatedAsyncioTestCase):
    setUp = test_onboarding.OnboardingTests.setUp

    def owner(self):
        self.guild.owner_id = 42
        owner = SimpleNamespace(id=42, guild_permissions=discord.Permissions(administrator=True))
        self.guild.members = [owner]
        return owner

    def assert_documented(self, view):
        labels = [child.label for child in view.children if isinstance(child, discord.ui.Button) and child.label]
        self.assertTrue(labels)
        missing = [label for label in labels if f'**{label}**' not in DOC]
        self.assertEqual(missing, [], 'Update docs/ADMIN_MENUS.md for these buttons')

    async def test_manage_dev_and_structure_buttons_are_documented(self):
        from cogs.server_management import (
            MANAGE_AREAS, DeveloperView, ManageAreaView, ManagementView, StructureView)
        owner = self.owner()
        views = [ManagementView(self.guild, owner.id), DeveloperView(self.guild, owner.id),
                 StructureView(self.guild, owner.id)]
        views += [ManageAreaView(self.guild, owner.id, area) for area in MANAGE_AREAS]
        for view in views:
            self.assert_documented(view)

    async def test_manage_start_screen_has_five_areas_and_admins_lose_owner_buttons(self):
        from cogs.server_management import MANAGE_AREAS, ManageAreaView, ManagementView
        owner = self.owner()
        labels = [b.label for b in ManagementView(self.guild, owner.id).children]
        self.assertEqual(labels, ['Server & Structure', 'Members', 'Community Features', 'Logs', 'Help'])
        for area in MANAGE_AREAS:
            admin_labels = [b.label for b in ManageAreaView(self.guild, owner.id + 1, area).children]
            for label, _method, owner_only in area[2]:
                self.assertEqual(label in admin_labels, not owner_only)
            self.assertEqual(admin_labels[-1], 'Back to Management')

    async def test_doc_states_there_is_no_update_repair_button(self):
        self.assertIn('There is no "Update/Repair" button', DOC)


if __name__ == '__main__':
    unittest.main()
