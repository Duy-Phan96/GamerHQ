"""Owner wish 2026-12-17: one Moderator role instead of two."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from services import bot_group_service as groups


class Role:
    def __init__(self, rid, name, position, value=0):
        self.id, self.name, self.position = rid, name, position
        self.permissions = discord.Permissions(value)
        self.managed = False
        self.members = []
        self.delete = AsyncMock()

        async def edit(**kw):
            if 'permissions' in kw:
                self.permissions = kw['permissions']
            if 'name' in kw:
                self.name = kw['name']
        self.edit = edit

    def is_default(self):
        return False

    def __lt__(self, other):
        return self.position < other.position

    def __hash__(self):
        return self.id

    def __eq__(self, other):
        return getattr(other, 'id', None) == self.id


class MergeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manage = discord.Permissions(manage_messages=True).value
        self.top = Role(1, 'GamerHQ', 50)
        self.mapped = Role(2, 'Community Moderator', 10)
        self.old = Role(3, '🔨 Moderator', 11, value=manage)
        member = SimpleNamespace(roles=[self.old])

        async def add_roles(role, reason=None):
            member.roles.append(role)
        member.add_roles = add_roles
        self.member = member
        self.old.members = [member]
        self.staff = SimpleNamespace(overwrites={self.old: discord.PermissionOverwrite(view_channel=True)},
                                     set_permissions=AsyncMock())
        self.guild = SimpleNamespace(roles=[self.top, self.mapped, self.old], channels=[self.staff],
                                     me=SimpleNamespace(top_role=self.top), get_role=lambda rid: self.mapped)
        self.mapping = patch('services.team_recruitment_roles.mapping', return_value={'role_id': 2})
        self.mapping.start()
        self.addCleanup(self.mapping.stop)

    async def test_members_access_and_name_move_to_mapped_role(self):
        self.assertIn('merge 🔨 Moderator into Community Moderator', groups.pending_moderator_merge(self.guild))
        notes = await groups.merge_moderators(self.guild)
        self.assertIn(self.mapped, self.member.roles)
        self.staff.set_permissions.assert_awaited_once()
        self.assertIs(self.staff.set_permissions.await_args.args[0], self.mapped)
        self.old.delete.assert_awaited_once()
        self.assertEqual(self.mapped.name, '🔨 Moderator')
        self.assertTrue(self.mapped.permissions.manage_messages)
        self.assertTrue(all(n.startswith('✅') for n in notes), notes)

    async def test_broad_permissions_are_never_merged(self):
        self.old.permissions = discord.Permissions(administrator=True)
        notes = await groups.merge_moderators(self.guild)
        self.old.delete.assert_not_awaited()
        self.assertIn('beyond moderation', notes[0])
        self.assertEqual(self.mapped.name, 'Community Moderator')

    async def test_without_mapped_role_nothing_happens(self):
        with patch('services.team_recruitment_roles.mapping', return_value=None):
            self.assertIsNone(groups.pending_moderator_merge(self.guild))
            self.assertEqual(await groups.merge_moderators(self.guild), [])
