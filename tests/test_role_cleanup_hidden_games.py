"""Cleanup Roles: hidden-game roles and moderator duplicates (owner wish 2026-12-20).

Temporary DB and synthetic fakes only; no live Discord.
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import role_service
from services.game_channel_service import hidden_key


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

    def __ge__(self, other):
        return self.position >= other.position

    def __hash__(self):
        return self.id

    def __eq__(self, other):
        return getattr(other, 'id', None) == self.id


class CleanupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.top = Role(1, 'GamerHQ', 90)
        self.hidden_role = Role(20, '🎮 Brawl Stars', 5)
        self.visible_role = Role(21, '🎮 Minecraft', 6)
        self.legacy_role = Role(22, '🎮 Legacy Game', 7)
        self.roles = [self.top, self.hidden_role, self.visible_role, self.legacy_role]
        self.hidden_chat = SimpleNamespace(id=300)
        self.legacy_chat = SimpleNamespace(id=302)
        channels = {300: self.hidden_chat, 302: self.legacy_chat}
        self.guild = SimpleNamespace(
            id=7, roles=self.roles, channels=[], me=SimpleNamespace(top_role=self.top),
            get_role=lambda rid: next((r for r in self.roles if r.id == rid), None),
            get_channel=lambda cid: channels.get(cid))
        self.hidden = db.upsert_custom_game('Brawl Stars', '🎮', 'Test')['id']
        self.visible = db.upsert_custom_game('Minecraft', '🎮', 'Test')['id']
        self.legacy = db.upsert_custom_game('Legacy Game', '🎮', 'Test')['id']
        with db.connect() as conn:
            conn.execute('UPDATE games SET role_id=?, channel_id=300, selectable=0 WHERE id=?', (20, self.hidden))
            conn.execute('UPDATE games SET role_id=?, selectable=1 WHERE id=?', (21, self.visible))
            # Not selectable, but its chat is not deliberately hidden: leave it alone.
            conn.execute('UPDATE games SET role_id=?, channel_id=302, selectable=0 WHERE id=?', (22, self.legacy))
        db.set_setting(hidden_key(self.guild, self.hidden), '1')
        no_mod = patch('services.bot_group_service.moderator_duplicates', return_value=(None, []))
        no_mod.start()
        self.addCleanup(no_mod.stop)

    def candidates(self):
        return {role.id: reason for role, reason in role_service.cleanup_candidates(self.guild)}

    async def test_only_hidden_game_role_is_offered_and_mapping_cleared(self):
        found = self.candidates()
        self.assertEqual(set(found), {20})
        self.assertIn('hidden game Brawl Stars', found[20])
        deleted, failed = await role_service.delete_cleanup_candidates(self.guild, {20, 21})
        self.assertEqual((deleted, failed), (['🎮 Brawl Stars'], []))
        self.hidden_role.delete.assert_awaited_once()
        self.visible_role.delete.assert_not_awaited()
        self.assertIsNone(db.get_game_by_id(self.hidden)['role_id'])
        self.assertEqual(db.get_game_by_id(self.visible)['role_id'], 21)

    async def test_nothing_is_deleted_without_selection(self):
        deleted, failed = await role_service.delete_cleanup_candidates(self.guild, set())
        self.assertEqual((deleted, failed), ([], []))
        self.hidden_role.delete.assert_not_awaited()

    def test_role_above_bot_or_shared_is_skipped(self):
        self.hidden_role.position = 95
        self.assertNotIn(20, self.candidates())
        self.hidden_role.position = 5
        with db.connect() as conn:
            conn.execute('UPDATE games SET role_id=20 WHERE id=?', (self.legacy,))
        self.assertNotIn(20, self.candidates())

    def test_missing_chat_counts_as_archived(self):
        with db.connect() as conn:
            conn.execute('UPDATE games SET channel_id=NULL WHERE id=?', (self.legacy,))
        self.assertIn(22, self.candidates())

    async def test_moderator_duplicate_is_merged_not_just_deleted(self):
        mapped = Role(30, 'Community Moderator', 10)
        duplicate = Role(31, 'Community Mod', 11)
        self.roles += [mapped, duplicate]
        merge = AsyncMock(return_value=['✅ Merged Community Mod into Community Moderator'])
        with patch('services.bot_group_service.moderator_duplicates', return_value=(mapped, [duplicate])), \
                patch('services.bot_group_service.merge_moderators', merge):
            self.assertIn('members and channel access move over', self.candidates()[31])
            deleted, failed = await role_service.delete_cleanup_candidates(self.guild, {31})
        merge.assert_awaited_once_with(self.guild, only={31})
        duplicate.delete.assert_not_awaited()
        self.assertEqual(deleted, ['Community Mod'])


class ModeratorAliasTests(unittest.TestCase):
    def test_community_mod_counts_as_moderator_name(self):
        from services.bot_group_service import MODERATOR_NAMES
        from services.onboarding_service import alias
        for name in ('Community Mod', '🛡️ Community Mods', 'Mod', 'Community Moderator', '⛏ Moderator', '⛏️ Moderator'):
            self.assertIn(alias(name), MODERATOR_NAMES, name)


if __name__ == '__main__':
    unittest.main()


class PreviewLengthTests(unittest.TestCase):
    def test_preview_with_25_long_roles_fits_discord_limit(self):
        from cogs.server import render_cleanup_preview
        selected = []
        for n in range(25):
            role = Role(100 + n, f'🎮 League of Legends: Wild Rift Variant {n:02d}', n)
            role.members = [SimpleNamespace(id=n)]
            selected.append((role, f'role of hidden game League of Legends: Wild Rift Variant {n:02d} (chat and history stay)'))
        text = render_cleanup_preview(selected)
        self.assertLessEqual(len(text), 2000)
        self.assertIn('25 role(s)', text)
        self.assertIn('more', text)

    def test_short_preview_lists_every_role(self):
        from cogs.server import render_cleanup_preview
        text = render_cleanup_preview([(Role(1, '⛏ Moderator', 1), 'duplicate')])
        self.assertIn('⛏ Moderator', text)
        self.assertNotIn('more', text)
