"""Owner wish 2026-12-17: every remaining bot shows under one "Server Bots" group."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import bot_group_service as groups


class Role:
    def __init__(self, rid, name, position, hoist=False, value=0):
        self.id, self.name, self.position, self.hoist = rid, name, position, hoist
        self.permissions = discord.Permissions(value)
        self.managed = False
        self.members = []
        self.edit = AsyncMock()

    def is_default(self):
        return False

    def __lt__(self, other):
        return self.position < other.position


class ServerBotsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.top = Role(9, 'GamerHQ', 50)
        self.music = Role(5, '🎵 Music Bots', 20, hoist=True)
        self.created = []

        def bot(name, *roles, is_bot=True):
            member = SimpleNamespace(bot=is_bot, display_name=name, roles=list(roles))

            async def add_roles(role, reason=None):
                member.roles.append(role)
                role.members.append(member)
            member.add_roles = add_roles
            return member
        self.me = bot('GamerHQ Bot', self.top)
        self.top_bot = bot('DISBOARD')
        self.jockie = bot('Jockie', self.music)
        self.human = bot('Kamex', is_bot=False)
        self.guild = SimpleNamespace(id=1, roles=[self.top, self.music], me=self.me,
                                     members=[self.me, self.top_bot, self.jockie, self.human])
        self.me.top_role = self.top
        self.guild.get_role = lambda rid: next((r for r in self.guild.roles if r.id == rid), None)

        async def create_role(**kw):
            role = Role(77, kw['name'], 1, hoist=kw['hoist'], value=kw['permissions'].value)
            self.guild.roles.append(role)
            self.created.append(kw)
            return role
        self.guild.create_role = create_role

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    async def test_other_bots_join_one_permissionless_group_once(self):
        self.assertIn('2 other bot', groups.pending_server_bots(self.guild))
        notes = await groups.sync_server_bots(self.guild)
        self.assertEqual(len(self.created), 1)
        self.assertEqual(self.created[0]['permissions'].value, 0)
        self.assertTrue(self.created[0]['hoist'])
        role = self.guild.get_role(77)
        self.assertEqual({m.display_name for m in role.members}, {'GamerHQ Bot', 'DISBOARD'})
        self.assertNotIn(role, self.jockie.roles)  # already in its own group
        self.assertNotIn(role, self.human.roles)
        self.assertTrue(all(n.startswith('✅') for n in notes))
        self.assertIsNone(groups.pending_server_bots(self.guild))
        self.assertEqual(await groups.sync_server_bots(self.guild), [])
        self.assertEqual(len(self.created), 1)

    async def test_role_with_permissions_is_not_used(self):
        self.guild.roles.append(Role(88, '🛠️ Server Bots', 2, hoist=True, value=8))
        notes = await groups.sync_server_bots(self.guild)
        self.assertIn('has permissions', notes[-1])
        self.assertEqual(self.top_bot.roles, [])
