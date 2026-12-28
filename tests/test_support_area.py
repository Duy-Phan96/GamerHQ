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
        self.assertIn('🔒 **7 boosts:** Server Level 2, so we can add small game icons', text)
        self.assertIn('🔒 **14 boosts:** Server Level 3, so GamerHQ can get its own invite link', text)
        self.assertIn('**Boosts:** 3 / 14', text)
        self.assertIn('**2,500 XP**', text)
        self.assertIn('**VIP**', text)
        self.assertLessEqual(len(text), 2000)

    def test_boosters_text_marks_reached_goals(self):
        for count, reached in ((6, 0), (7, 1), (13, 1), (14, 2), (15, 2)):
            with self.subTest(count=count):
                text = support_area.boosters_text(SimpleNamespace(premium_subscription_count=count))
                self.assertEqual((text.count('✅'), text.count('🔒')), (reached, 2 - reached))
                self.assertEqual('We reached all' in text, reached == 2)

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

    def test_donations_text_says_what_the_money_is_for(self):
        for items in ([], [{'label': 'PayPal', 'url': 'https://paypal.example/x', 'emoji': None}]):
            with patch.object(support_area, 'links', return_value=items):
                text = support_area.donations_text()
            self.assertIn('Everything goes back into the community', text)
            for use in ('**Server and bot:**', '**Community events:**', '**Our team:**'):
                self.assertIn(use, text)
            self.assertLessEqual(len(text), 2000)

    def test_follow_us_is_hidden_without_links(self):
        with patch('services.streamer_reach.links', return_value={}):
            self.assertNotIn('Follow us', support_area.promotion_text())
            self.assertFalse([b for b in support_area.link_view('promotion').children if b.label.startswith('Follow')])

    def test_follow_us_shows_known_channels_in_their_own_row(self):
        found = {'twitch': 'https://www.twitch.tv/gamerhq', 'youtube': 'https://www.youtube.com/@gamerhq'}
        with patch('services.streamer_reach.links', return_value=found):
            self.assertIn('## 📣 Follow us', support_area.promotion_text())
            buttons = [b for b in support_area.link_view('promotion').children if b.label.startswith('Follow')]
            self.assertEqual([(b.label, b.url, b.row) for b in buttons],
                             [('Follow on Twitch', found['twitch'], 1), ('Follow on YouTube', found['youtube'], 1)])
            self.assertIsNone(support_area.link_view('donations'))

    def test_shipped_follow_links_are_all_valid(self):
        self.assertEqual([item['label'] for item in support_area.follow_links()],
                         ['Follow on Twitch', 'Follow on TikTok', 'Follow on YouTube', 'Follow on Reddit'])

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


class FakeChannel:
    def __init__(self, guild, ident, name, category, position):
        self.guild, self.id, self.name, self.category, self.position = guild, ident, name, category, position
        self.category_id = category.id if category else None
        self.overwrites = {}

    async def edit(self, position=None, **_):
        if position is not None:
            self.position = position
        return self

    def overwrites_for(self, target):
        return discord.PermissionOverwrite()


class FakeCategory:
    def __init__(self, guild, ident, name, private=False):
        self.guild, self.id, self.name, self.private = guild, ident, name, private

    def overwrites_for(self, target):
        return discord.PermissionOverwrite(view_channel=False if self.private else None)

    @property
    def text_channels(self):
        return [c for c in self.guild.text_channels if c.category_id == self.id]

    async def create_text_channel(self, name, overwrites=None, reason=None):
        created = FakeChannel(self.guild, 900 + len(self.guild.text_channels), name, self,
                              10 + len(self.guild.text_channels))
        self.guild.text_channels.append(created)
        return created


class MissingChannelTests(Base):
    def setUp(self):
        super().setUp()
        self.guild.text_channels = []
        self.guild.default_role = object()
        self.area = FakeCategory(self.guild, 70, support_area.CATEGORY_LABEL)
        self.guild.get_channel = lambda ident: next(
            (c for c in [self.area, *self.guild.text_channels] if c.id == ident), None)
        db.set_setting(f'managed_category:{self.guild.id}:{support_area.CATEGORY}', self.area.id)
        # Fakes are not discord.CategoryChannel; resolve the stored category directly.
        self.category_patch = patch.object(support_area, 'category', return_value=self.area)
        self.category_patch.start()

        async def bulk(guild_id, payload, **_):
            for entry in payload:
                self.guild.get_channel(entry['id']).position = entry['position']
        self.guild._state = SimpleNamespace(http=SimpleNamespace(bulk_channel_update=bulk))
        self.addCleanup(self.category_patch.stop)

    async def test_missing_channel_is_created_in_the_category(self):
        changed, failed = [], []
        with patch('services.onboarding_service.guide_overwrites', return_value={}):
            created = await support_area.create_missing(self.guild, 'server-promotion', changed, failed)
        self.assertEqual(created.name, '🗳️・vote-for-gamerhq')
        self.assertEqual(created.category_id, self.area.id)
        self.assertEqual(support_area.channel(self.guild, 'server-promotion'), created)
        self.assertFalse(failed)

    async def test_same_name_elsewhere_is_reported_not_duplicated(self):
        other = FakeCategory(self.guild, 71, '💬 COMMUNITY')
        self.guild.text_channels.append(FakeChannel(self.guild, 5, 'server-promotion', other, 1))
        changed, failed = [], []
        created = await support_area.create_missing(self.guild, 'server-promotion', changed, failed)
        self.assertIsNone(created)
        self.assertIn('COMMUNITY', failed[0])
        self.assertEqual(len(self.guild.text_channels), 1)

    async def test_private_staff_channel_with_same_name_is_ignored(self):
        staff = FakeCategory(self.guild, 72, '🔒 STAFF', private=True)
        staff_channel = FakeChannel(self.guild, 6, 'server-promotion', staff, 1)
        self.guild.text_channels.append(staff_channel)
        changed, failed = [], []
        with patch('services.onboarding_service.guide_overwrites', return_value={}):
            created = await support_area.create_missing(self.guild, 'server-promotion', changed, failed)
        self.assertEqual(created.category_id, self.area.id)
        self.assertEqual(staff_channel.category_id, staff.id)
        self.assertFalse(failed)

    async def test_channels_are_ordered_boosters_promotion_donations(self):
        for ident, name, position in ((1, 'donations', 0), (2, 'server-boosters', 1), (3, 'server-promotion', 2)):
            self.guild.text_channels.append(FakeChannel(self.guild, ident, name, self.area, position))
            db.set_setting(support_area.channel_key(self.guild, name), ident)
        changed = []
        await support_area.order_channels(self.guild, changed)
        order = [c.name for c in sorted(self.guild.text_channels, key=lambda c: c.position)]
        self.assertEqual(order, ['server-boosters', 'server-promotion', 'donations'])
        self.assertTrue(changed)


class ThanksTests(Base):
    async def test_each_boost_is_thanked_once_with_mention(self):
        sent = []
        board = SimpleNamespace(send=AsyncMock(side_effect=lambda text, **kw: sent.append((text, kw))))
        member = Member(self.guild, 1, True)
        member.mention = '<@1>'
        with patch.object(support_area, 'channel', return_value=board):
            await support_area.thank_booster(member, 'message:10')
            await support_area.thank_booster(member, 'message:10')
            await support_area.thank_booster(member, 'message:11')
        self.assertEqual(len(sent), 2)
        text, kwargs = sent[0]
        self.assertIn('<@1>', text)
        self.assertIn('**2,500 XP**', text)
        self.assertIn('3 / 14', text)
        self.assertFalse(kwargs['allowed_mentions'].everyone)

    async def test_no_channel_no_message(self):
        member = Member(self.guild, 1, True)
        with patch.object(support_area, 'channel', return_value=None):
            self.assertIsNone(await support_area.thank_booster(member, 'message:12'))


class FollowPublishTests(Base):
    async def test_new_channel_links_update_the_board_once(self):
        upsert = AsyncMock(side_effect=lambda target, *, setting_key, **_: db.set_setting(setting_key, '1'))
        with patch.object(support_area, 'channel', return_value=object()), \
             patch('services.feature_guides.render', side_effect=lambda guild, text: text), \
             patch('services.server_service.upsert_fixed_message', upsert):
            with patch('services.streamer_reach.links', return_value={}):
                self.assertTrue(await support_area.publish(self.guild, 'server-promotion'))
                self.assertFalse(await support_area.publish(self.guild, 'server-promotion'))
            for url in ('https://www.twitch.tv/gamerhq', 'https://www.twitch.tv/gamerhq2'):
                with patch('services.streamer_reach.links', return_value={'twitch': url}):
                    self.assertTrue(await support_area.publish(self.guild, 'server-promotion'))
                    self.assertFalse(await support_area.publish(self.guild, 'server-promotion'))
        self.assertEqual(upsert.await_count, 3)
