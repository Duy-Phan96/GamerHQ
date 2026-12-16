"""Owner-approved release announcements: preview once, owner-only send, no resend."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import release_announcement as service

ROOT = Path(__file__).resolve().parents[1]
VERSION = '9.9.9-rc1'
TEXT = '# 🚀 Update\n\n## Community\nHello members\n\n## Technical\nFixed #1\n'


class ReleaseAnnouncementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = patch.object(db, 'DB_PATH', Path(self.temp.name) / 'announce.db')
        store.start()
        self.addCleanup(store.stop)
        db.init_db()
        self.root = Path(self.temp.name) / 'announcements'
        self.root.mkdir()
        (self.root / f'{VERSION}.md').write_text(TEXT, encoding='utf-8')
        root = patch.object(service, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)
        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id, self.guild.owner_id = 1, 71
        self.guild.me = SimpleNamespace(id=999)
        self.log = SimpleNamespace(send=AsyncMock())
        self.target = MagicMock(spec=discord.TextChannel)
        self.target.mention = '#announcements'
        self.target.send = AsyncMock(return_value=SimpleNamespace(id=555, jump_url='https://discord/x'))
        self.target.permissions_for.return_value = SimpleNamespace(
            view_channel=True, send_messages=True, embed_links=True)
        db.set_setting('managed_channel:1:announcements', '42')
        self.guild.get_channel.side_effect = lambda value: self.target if value == 42 else None

    def interaction(self, user_id=71, version=VERSION):
        embed = discord.Embed()
        embed.set_footer(text=f'Release {version}')
        response = SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock())
        message = SimpleNamespace(author=self.guild.me, embeds=[embed])
        return SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=user_id), message=message,
                               response=response)

    async def offer(self):
        with patch('services.server_log_service.channel', return_value=self.log):
            return await service.offer(self.guild, VERSION)

    def test_load_parses_sections_and_rejects_incomplete_or_unsafe_files(self):
        announcement = service.load(VERSION)
        self.assertEqual((announcement.title, announcement.community, announcement.technical),
                         ('🚀 Update', 'Hello members', 'Fixed #1'))
        (self.root / 'bad.md').write_text('# Title only\n', encoding='utf-8')
        self.assertIsNone(service.load('bad'))
        self.assertIsNone(service.load('../secret'))
        self.assertIsNone(service.load('1.0.0-missing'))
        self.assertEqual(service.embeds(announcement)[-1].footer.text, f'Release {VERSION}')

    async def test_preview_is_private_and_offered_once(self):
        self.assertTrue(await self.offer())
        self.assertFalse(await self.offer())
        self.log.send.assert_awaited_once()
        kwargs = self.log.send.await_args.kwargs
        self.assertIn('nothing has been posted yet', kwargs['content'])
        self.assertEqual(kwargs['allowed_mentions'].everyone, False)
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, VERSION), 'offered')

    async def test_no_preview_without_text_or_private_log(self):
        with patch('services.server_log_service.channel', return_value=None):
            self.assertFalse(await service.offer(self.guild, VERSION))
        self.assertIsNone(service.state(1, VERSION))
        with patch('services.server_log_service.channel', return_value=self.log):
            self.assertFalse(await service.offer(self.guild, '1.0.0-none'))

    async def test_only_owner_can_send(self):
        await self.offer()
        view = service.AnnouncementReviewView()
        interaction = self.interaction(user_id=72)
        await view.send.callback(interaction)
        self.target.send.assert_not_awaited()
        self.assertIn('Only the server owner', interaction.response.send_message.await_args.args[0])
        self.assertEqual(service.state(1, VERSION), 'offered')

    async def test_owner_send_posts_once_without_pings(self):
        await self.offer()
        view = service.AnnouncementReviewView()
        await view.send.callback(self.interaction())
        self.target.send.assert_awaited_once()
        kwargs = self.target.send.await_args.kwargs
        self.assertEqual([e.title for e in kwargs['embeds']], ['🚀 Update', '🔧 Technical details'])
        self.assertEqual(kwargs['allowed_mentions'].everyone, False)
        self.assertEqual(service.state(1, VERSION), 'sent:555')
        again = self.interaction()
        await view.send.callback(again)
        self.target.send.assert_awaited_once()
        self.assertIn('no longer open', again.response.send_message.await_args.args[0])

    async def test_failed_send_is_not_retried(self):
        await self.offer()
        self.target.send.side_effect = RuntimeError('http')
        view = service.AnnouncementReviewView()
        first = self.interaction()
        await view.send.callback(first)
        self.assertEqual(service.state(1, VERSION), 'failed')
        self.assertIn('will not resend', first.response.edit_message.await_args.kwargs['content'])
        await view.send.callback(self.interaction())
        self.assertEqual(self.target.send.await_count, 1)

    async def test_missing_channel_keeps_offer_open(self):
        await self.offer()
        db.set_setting('managed_channel:1:announcements', '')
        view = service.AnnouncementReviewView()
        await view.send.callback(self.interaction())
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, VERSION), 'offered')

    async def test_skip_closes_offer_without_posting(self):
        await self.offer()
        view = service.AnnouncementReviewView()
        await view.skip.callback(self.interaction())
        self.target.send.assert_not_awaited()
        self.assertEqual(service.state(1, VERSION), 'skipped')

    async def test_outdated_preview_cannot_send(self):
        await self.offer()
        interaction = self.interaction(version='9.9.8-rc1')
        await service.AnnouncementReviewView().send.callback(interaction)
        self.target.send.assert_not_awaited()


class ShippedAnnouncementTests(unittest.TestCase):
    def test_shipped_files_parse_within_discord_limits(self):
        files = sorted((ROOT / 'data' / 'release_announcements').glob('*.md'))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path.name):
                announcement = service.load(path.stem, root=path.parent)
                self.assertIsNotNone(announcement)
                self.assertLess(len(path.read_text(encoding='utf-8')), 5000)
                self.assertNotIn('@everyone', path.read_text(encoding='utf-8'))

    def test_announcements_ship_in_both_images(self):
        self.assertIn('!data/release_announcements/*.md', (ROOT / '.dockerignore').read_text())
        for name in ('Dockerfile', 'deploy/production/Dockerfile.host-overlay'):
            self.assertIn('data/release_announcements/ ./data/release_announcements/', (ROOT / name).read_text())
