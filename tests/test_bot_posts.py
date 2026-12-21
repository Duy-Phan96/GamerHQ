"""Owner-approved bot posts and feature guides: preview once, owner-only send, no duplicates."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from release_info import get_version
from services import bot_posts as service
from services import feature_guides as guides

ROOT = Path(__file__).resolve().parents[1]
VERSION = '9.9.9-rc1'
RELEASE = '# 🚀 Update\n\n## Community\nHello members, see {guide}\n\n## Technical\nFixed #1\n'
TODAY = dt.date(2026, 12, 16)


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = patch.object(db, 'DB_PATH', Path(self.temp.name) / 'posts.db')
        store.start()
        self.addCleanup(store.stop)
        db.init_db()
        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id, self.guild.owner_id = 1, 71
        self.guild.me = SimpleNamespace(id=999)
        self.guild.channels = []
        self.guild.get_channel.side_effect = lambda value: self.channels.get(value)
        self.channels = {}

    def text_channel(self, channel_id, name):
        channel = MagicMock(spec=discord.TextChannel)
        channel.id, channel.mention = channel_id, f'<#{channel_id}>'
        channel.send = AsyncMock(return_value=SimpleNamespace(id=555, jump_url='https://discord/x'))
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True)
        db.set_setting(f'managed_channel:1:{name}', str(channel_id))
        self.channels[channel_id] = channel
        return channel


class BotPostTests(Base):
    def setUp(self):
        super().setUp()
        self.releases = Path(self.temp.name) / 'releases'
        self.posts = Path(self.temp.name) / 'posts'
        self.releases.mkdir()
        self.posts.mkdir()
        (self.releases / f'{VERSION}.md').write_text(RELEASE, encoding='utf-8')
        for name, value in (('RELEASES', self.releases), ('POSTS', self.posts)):
            patcher = patch.object(service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.log = SimpleNamespace(send=AsyncMock())
        self.target = self.text_channel(42, 'announcements')
        resolver = patch('cogs.server.resolve_channel_placeholders', side_effect=lambda g, t: t.replace('{guide}', '<#7>'))
        resolver.start()
        self.addCleanup(resolver.stop)

    def interaction(self, post_id=f'release-{VERSION}', user_id=71):
        embed = discord.Embed()
        embed.set_footer(text=f'GamerHQ post · {post_id}')
        return SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=user_id),
                               message=SimpleNamespace(author=self.guild.me, embeds=[embed]),
                               response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()))

    async def offer(self):
        with patch('services.server_log_service.channel', return_value=self.log):
            return await service.offer(self.guild, VERSION, today=TODAY)

    def test_parse_sections_front_matter_and_rejections(self):
        post = service.release_post(VERSION)
        self.assertEqual((post.channel, post.title, post.technical), ('announcements', '🚀 Update', 'Fixed #1'))
        self.assertIsNone(service.parse('---\nchannel: staff-chat\n---\n# T\nBody', 'post-x'))
        self.assertIsNone(service.parse('# Title only', 'post-x'))
        self.assertIsNone(service.release_post('../secret'))
        self.assertIsNone(service.load('post-../x'))
        expiring = '---\nchannel: general\nexpires: 2026-12-15\n---\n# T\nBody'
        self.assertIsNone(service.parse(expiring, 'post-x', require_expiry=True, today=TODAY))
        self.assertIsNone(service.parse('# T\nBody', 'post-x', require_expiry=True, today=TODAY))
        self.assertEqual(service.parse(expiring.replace('15', '16'), 'post-x', require_expiry=True,
                                       today=TODAY).community, 'Body')

    def test_embeds_resolve_channel_placeholders(self):
        rendered = service.embeds(self.guild, service.release_post(VERSION))
        self.assertEqual(rendered[0].description, 'Hello members, see <#7>')
        self.assertEqual(rendered[-1].footer.text, f'GamerHQ post · release-{VERSION}')

    async def test_previews_are_private_and_offered_once(self):
        (self.posts / 'launch.md').write_text('---\nchannel: general\nexpires: 2027-01-01\n---\n# Launch\nHi',
                                              encoding='utf-8')
        (self.posts / 'old.md').write_text('---\nexpires: 2026-01-01\n---\n# Old\nHi', encoding='utf-8')
        self.assertEqual(await self.offer(), 2)
        self.assertEqual(await self.offer(), 0)
        self.assertEqual(self.log.send.await_count, 2)
        self.assertIn('nothing has been posted yet', self.log.send.await_args.kwargs['content'])
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, 'post-launch'), 'offered')
        self.assertIsNone(service.state(1, 'post-old'))

    async def test_no_preview_without_private_log(self):
        with patch('services.server_log_service.channel', return_value=None):
            self.assertEqual(await service.offer(self.guild, VERSION), 0)
        self.assertIsNone(service.state(1, f'release-{VERSION}'))

    async def test_only_owner_can_send(self):
        await self.offer()
        interaction = self.interaction(user_id=72)
        await service.PostReviewView().send.callback(interaction)
        self.target.send.assert_not_awaited()
        self.assertIn('Only the server owner', interaction.response.send_message.await_args.args[0])

    async def test_owner_send_posts_once_without_pings(self):
        await self.offer()
        view = service.PostReviewView()
        await view.send.callback(self.interaction())
        kwargs = self.target.send.await_args.kwargs
        self.assertEqual([e.title for e in kwargs['embeds']], ['🚀 Update'])  # technical part stays in staff preview
        self.assertIsNone(kwargs['embeds'][-1].footer.text)  # no technical footer for members
        self.assertFalse(kwargs['allowed_mentions'].everyone)
        self.assertEqual(service.state(1, f'release-{VERSION}'), 'sent:555')
        again = self.interaction()
        await view.send.callback(again)
        self.target.send.assert_awaited_once()
        self.assertIn('no longer open', again.response.send_message.await_args.args[0])

    async def test_post_goes_to_its_own_managed_channel(self):
        general = self.text_channel(43, 'general')
        (self.posts / 'launch.md').write_text('---\nchannel: general\nexpires: 2099-01-01\n---\n# Launch\nHi',
                                              encoding='utf-8')
        await self.offer()
        await service.PostReviewView().send.callback(self.interaction('post-launch'))
        general.send.assert_awaited_once()
        self.target.send.assert_not_awaited()

    async def test_failed_send_is_not_retried(self):
        await self.offer()
        self.target.send.side_effect = RuntimeError('http')
        view = service.PostReviewView()
        first = self.interaction()
        await view.send.callback(first)
        self.assertEqual(service.state(1, f'release-{VERSION}'), 'failed')
        self.assertIn('will not resend', first.response.edit_message.await_args.kwargs['content'])
        await view.send.callback(self.interaction())
        self.assertEqual(self.target.send.await_count, 1)

    async def test_missing_channel_keeps_offer_open(self):
        await self.offer()
        db.set_setting('managed_channel:1:announcements', '')
        await service.PostReviewView().send.callback(self.interaction())
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, f'release-{VERSION}'), 'offered')

    async def test_skip_and_unknown_preview(self):
        await self.offer()
        await service.PostReviewView().send.callback(self.interaction('release-9.9.8-rc1'))
        await service.PostReviewView().skip.callback(self.interaction())
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, f'release-{VERSION}'), 'skipped')

    async def test_owner_edits_wording_before_send(self):
        """Owner wish 2026-12-17: adjust the announcement before it goes out."""
        await self.offer()
        opened = self.interaction()
        opened.response.send_modal = AsyncMock()
        await service.PostReviewView().edit.callback(opened)
        modal = opened.response.send_modal.await_args.args[0]
        self.assertEqual(modal.community.default, 'Hello members, see {guide}')
        modal.title_input._value, modal.community._value, modal.technical._value = 'New', 'Better {guide}', ''
        await modal.on_submit(self.interaction())
        await service.PostReviewView().send.callback(self.interaction())
        sent = self.target.send.await_args.kwargs['embeds']
        self.assertEqual([(e.title, e.description) for e in sent], [('New', 'Better <#7>')])
        # A non-owner cannot edit.
        stranger = self.interaction(user_id=72)
        await modal.on_submit(stranger)
        self.assertIn('Only the server owner', stranger.response.send_message.await_args.args[0])

    async def test_open_legacy_preview_is_offered_once_more(self):
        """Previews from before the Edit button get one fresh preview with Edit."""
        db.set_setting(f'bot_post:1:release-{VERSION}', 'offered')
        self.assertEqual(await self.offer(), 1)
        self.assertEqual(await self.offer(), 0)
        db.set_setting(f'bot_post:1:release-{VERSION}', 'skipped')
        db.set_setting(f'bot_post_preview:1:release-{VERSION}', '')


class FeatureGuideTests(Base):
    async def test_sync_creates_once_and_edits_only_changed_guides(self):
        root = Path(self.temp.name) / 'guides'
        root.mkdir()
        (root / '10-xp.md').write_text('# 🏆 XP\nEarn XP', encoding='utf-8')
        (root / 'README.md').write_text('# not a guide', encoding='utf-8')
        channel = self.text_channel(50, 'guide')
        upsert = AsyncMock(return_value=SimpleNamespace(id=60))

        async def fake_upsert(target, *, setting_key, content, **kwargs):
            db.set_setting(setting_key, '60')
            return await upsert(target, setting_key=setting_key, content=content, **kwargs)
        with patch('services.community_structure_service.core_channel', return_value=channel), \
                patch('services.server_service.upsert_fixed_message', new=fake_upsert), \
                patch('cogs.server.resolve_channel_placeholders', side_effect=lambda g, t: t):
            self.assertEqual(await guides.sync(self.guild, root=root), ['xp'])
            self.assertEqual(await guides.sync(self.guild, root=root), [])
            (root / '10-xp.md').write_text('# 🏆 XP\nEarn more XP', encoding='utf-8')
            self.assertEqual(await guides.sync(self.guild, root=root), ['xp'])
        self.assertEqual(upsert.await_count, 2)
        kwargs = upsert.await_args.kwargs
        self.assertEqual(kwargs['setting_key'], 'feature_guide:1:xp')
        self.assertFalse(kwargs['allowed_mentions'].everyone)
        match = kwargs['recover_match']
        self.assertTrue(match(SimpleNamespace(id=60, content='edited')))
        self.assertTrue(match(SimpleNamespace(id=61, content='# 🏆 XP\nold')))
        self.assertFalse(match(SimpleNamespace(id=62, content='# 📘 GamerHQ Guide')))

    async def test_no_guide_channel_writes_nothing(self):
        with patch('services.community_structure_service.core_channel', return_value=None):
            self.assertEqual(await guides.sync(self.guild), [])


class ShippedContentTests(unittest.TestCase):
    def test_shipped_announcements_and_posts_parse(self):
        for path in sorted((ROOT / 'data' / 'release_announcements').glob('*.md')):
            with self.subTest(path=path.name):
                self.assertIsNotNone(service.release_post(path.stem))
                self.assertNotIn('@everyone', path.read_text(encoding='utf-8'))
        for path in sorted((ROOT / 'data' / 'bot_posts').glob('*.md')):
            if path.name != 'README.md':
                with self.subTest(path=path.name):
                    self.assertIsNotNone(service.parse(path.read_text(encoding='utf-8'), 'post-x'))

    def test_current_release_announcement_is_final(self):
        path = ROOT / 'data' / 'release_announcements' / f'{get_version()}.md'
        if path.exists():
            self.assertNotIn('Draft:', path.read_text(encoding='utf-8'))

    def test_no_separate_guide_posts_ship(self):
        # Owner 2026-12-21: #guide is one bot message (guide_text), no feature guide files.
        self.assertEqual(guides.guides(), [])
        files = [p for p in (ROOT / 'data' / 'guides').glob('*.md') if p.name != 'README.md']
        self.assertEqual(files, [])

    def test_content_ships_in_both_images(self):
        ignore = (ROOT / '.dockerignore').read_text()
        for folder in ('release_announcements', 'bot_posts', 'guides'):
            self.assertIn(f'!data/{folder}/*.md', ignore)
            for name in ('Dockerfile', 'deploy/production/Dockerfile.host-overlay',
                         'deploy/staging/Dockerfile.auto-overlay'):
                self.assertIn(f'data/{folder}/ ./data/{folder}/', (ROOT / name).read_text())
