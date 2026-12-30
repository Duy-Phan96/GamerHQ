"""Follower roles per streamer are retired (owner 2026-12-30). Temporary DB and fakes only."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import server_templates, streamer_follower_roles as retired
from tests.test_role_cleanup_hidden_games import Role


class FollowerRoleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.follower = Role(20, '🔴 Streamer • Kamex', 5)
        self.follower.members = [SimpleNamespace(id=1)]
        self.streamer = Role(21, '🎥 Streamer', 6)
        self.other = Role(22, 'Streamer • Friends', 4)
        self.guild = SimpleNamespace(id=7, roles=[self.follower, self.streamer, self.other],
                                     me=SimpleNamespace(top_role=Role(1, 'GamerHQ', 90)))
        with db.connect() as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("INSERT INTO streamer_profiles(guild_id,user_id,platform,channel,main_game_id,approved_at,follower_role_id)"
                         " VALUES(7,99,'Twitch','kamex',1,1,20)")

    async def test_deletes_only_follower_roles_and_clears_the_mapping(self):
        self.assertEqual(retired.pending(self.guild),
                         ['Roles: delete follower role 🔴 Streamer • Kamex (1 member(s) lose it)'])
        changed, failed = [], []
        await retired.ensure(self.guild, changed, failed)
        self.follower.delete.assert_awaited_once()
        self.streamer.delete.assert_not_awaited()
        self.other.delete.assert_not_awaited()
        self.assertEqual((changed, failed), (['[ROLES] Deleted follower role 🔴 Streamer • Kamex'], []))
        self.assertIsNone(db.get_streamer_profile(7, 99)['follower_role_id'])

    async def test_role_with_permissions_or_above_the_bot_is_reported(self):
        above = Role(23, '🔴 Streamer • Above', 95)
        self.guild.roles.append(above)
        self.follower.permissions = discord.Permissions(manage_messages=True)
        changed, failed = [], []
        await retired.ensure(self.guild, changed, failed)
        self.follower.delete.assert_not_awaited()
        above.delete.assert_not_awaited()
        self.assertEqual((changed, len(failed)), ([], 2))

    async def test_refused_deletion_keeps_the_mapping(self):
        self.follower.delete.side_effect = discord.HTTPException(SimpleNamespace(status=403, reason=''), 'no')
        failed = []
        await retired.ensure(self.guild, [], failed)
        self.assertEqual(len(failed), 1)
        self.assertEqual(db.get_streamer_profile(7, 99)['follower_role_id'], 20)

    def test_apply_template_runs_it_before_new_roles(self):
        import inspect
        source = inspect.getsource(server_templates)
        self.assertIn('streamer_follower_roles.pending(guild)', source)
        self.assertLess(source.index('streamer_follower_roles.ensure(guild'), source.index('await sync_progression('))


class StreamerAreaTests(unittest.IsolatedAsyncioTestCase):
    async def test_area_needs_no_role_and_keeps_access_given_by_hand(self):
        from cogs.streamer import Streamer

        class Category(discord.CategoryChannel):
            def __init__(self, overwrites):
                self._given, self.edit, self.id = overwrites, AsyncMock(), 5
            overwrites = property(lambda self: self._given)

        class Voice(discord.VoiceChannel):
            def __init__(self):
                self.id = 6
        everyone, guest, me = 'everyone', 'guest', 'me'
        by_hand = discord.PermissionOverwrite(view_channel=True)
        category, voice = Category({guest: by_hand}), Voice()
        guild = SimpleNamespace(id=7, me=me, default_role=everyone, create_role=AsyncMock(),
                                get_channel=lambda ident: {5: category, 6: voice}.get(ident))
        member = Role(99, 'Kamex', 1)  # hashable
        member.display_name = 'Kamex'
        with patch('cogs.streamer.db.set_streamer_area'):
            await Streamer(None).ensure_streamer_area(
                guild, member, {'user_id': 99, 'category_id': 5, 'create_voice_channel_id': 6})
        guild.create_role.assert_not_awaited()
        overwrites = category.edit.await_args.kwargs['overwrites']
        self.assertEqual(set(overwrites), {everyone, member, guest, me})
        self.assertIs(overwrites[guest], by_hand)
        self.assertFalse(overwrites[everyone].view_channel)
