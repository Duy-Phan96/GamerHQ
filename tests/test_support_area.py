import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import support_area


class Role:
    def __init__(self, ident, name, position, perms=0):
        self.id, self.name, self.position = ident, name, position
        self.permissions = discord.Permissions(perms)
        self.managed = False

    def __lt__(self, other):
        return self.position < other.position


class Member:
    def __init__(self, guild, ident, boosting, roles=()):
        self.guild, self.id, self.bot = guild, ident, False
        self.premium_since = object() if boosting else None
        self.roles = list(roles)

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)


class Guild:
    def __init__(self):
        self.id = 5
        self.bot_role = Role(3, 'GamerHQ', 10, perms=8)
        self.roles = [self.bot_role]
        self.me = SimpleNamespace(top_role=self.bot_role)
        self.members = {}
        self.premium_subscription_count = 3
        self.channels = []

    @property
    def premium_subscribers(self):
        return [m for m in self.members.values() if m.premium_since is not None]

    def get_member(self, ident):
        return self.members.get(ident)

    def get_role(self, ident):
        return next((r for r in self.roles if r.id == ident), None)

    def get_channel(self, ident):
        return None

    async def create_role(self, *, name, colour, permissions, **_):
        role = Role(50 + len(self.roles), name, 1, perms=permissions.value)
        self.roles.append(role)
        return role


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.guild = Guild()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()


class VipTests(Base):
    async def test_vip_while_boosting_only_for_bot_grants(self):
        role, created = await support_area.ensure_vip_role(self.guild)
        self.assertTrue(created)
        self.assertEqual((await support_area.ensure_vip_role(self.guild))[0], role)  # idempotent
        booster = Member(self.guild, 1, True)
        manual = Member(self.guild, 2, False, [role])  # staff gave VIP by hand
        self.guild.members = {1: booster, 2: manual}
        self.assertEqual(await support_area.sync_vip(self.guild), (1, 0))
        self.assertIn(role, booster.roles)
        booster.premium_since = None
        self.assertEqual(await support_area.sync_member(booster), 'removed')
        self.assertNotIn(role, booster.roles)
        self.assertEqual(await support_area.sync_vip(self.guild), (0, 0))
        self.assertIn(role, manual.roles)

    async def test_existing_vip_with_permissions_is_manual_review(self):
        self.guild.roles.append(Role(9, 'VIP', 2, perms=8))
        with self.assertRaises(ValueError):
            await support_area.ensure_vip_role(self.guild)

    async def test_vip_above_bot_is_not_touched(self):
        role, _ = await support_area.ensure_vip_role(self.guild)
        role.position = 20
        self.guild.members = {1: Member(self.guild, 1, True)}
        self.assertEqual(await support_area.sync_vip(self.guild), (0, 0))


class TextTests(unittest.TestCase):
    def test_boosters_text_shows_goal_progress_and_rewards(self):
        guild = SimpleNamespace(premium_subscription_count=3)
        text = support_area.boosters_text(guild)
        self.assertTrue(text.startswith('# 💎 Server Boosters'))
        self.assertIn('Help us hit **14 boosts**', text)
        self.assertIn('**Boosts:** 3 / 14', text)
        self.assertIn('**2,500 XP**', text)
        self.assertIn('**VIP**', text)
        self.assertLessEqual(len(text), 2000)
        self.assertIn('We reached', support_area.boosters_text(SimpleNamespace(premium_subscription_count=15)))

    def test_links_only_https_and_empty_means_coming_soon(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / 'empty.json'
            empty.write_text(json.dumps({'promotion': [], 'donations': []}))
            with patch.object(support_area, 'LINKS', empty):
                self.assertIn('not open yet', support_area.donations_text())
                self.assertIn('follow soon', support_area.promotion_text())
            path = Path(tmp) / 'links.json'
            path.write_text(json.dumps({'promotion': [
                {'label': 'Top.gg', 'url': 'https://top.gg/x'}, {'label': 'Bad', 'url': 'http://x'}]}))
            with patch.object(support_area, 'LINKS', path):
                self.assertEqual([i['label'] for i in support_area.links('promotion')], ['Top.gg'])
                self.assertNotIn('follow soon', support_area.promotion_text())
                self.assertIsNone(support_area.link_view('donations'))

    def test_shipped_links_file_is_valid(self):
        raw = json.loads(support_area.LINKS.read_text(encoding='utf-8'))
        self.assertIn('donations', raw)
        self.assertTrue(all(item['url'].startswith('https://') for item in raw['promotion']))
        self.assertEqual(len(support_area.links('promotion')), len(raw['promotion']))


class BlueprintTests(unittest.TestCase):
    def test_support_category_has_own_logical_key(self):
        from services.server_operations import definitions
        guild = SimpleNamespace(id=5)
        with patch('services.team_recruitment_board.requested', return_value=False), \
             patch.object(db, 'get_all_games', return_value=[]), \
             patch.object(db, 'get_setting', return_value=None):
            rows = definitions(guild)
        category = next(r for r in rows if r['kind'] == 'category' and r['name'] == 'support-area')
        self.assertEqual(category['key'], 'managed_category:5:support-area')
        self.assertIn('support-gamerhq', category['aliases'])
        children = {r['name'] for r in rows if r.get('parent') == category['key']}
        self.assertEqual(children, set(support_area.CHANNELS))
        from services.onboarding_service import INTERACTIVE_BOARDS
        self.assertTrue(set(support_area.CHANNELS) <= INTERACTIVE_BOARDS)


if __name__ == '__main__':
    unittest.main()
