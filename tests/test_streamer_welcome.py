"""Welcome for new streamers in one lasting #streamer-lounge post (owner 2026-12-24)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import test_onboarding as fixtures

from database import db
from services import streamer_area as area
from services import streamer_welcome as welcome


class StreamerWelcomeTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        self.lounge = await self.guild.create_forum('💬・streamer-lounge', category=self.streamers)
        self.guide = self.guild.add_channel('📖・streamer-guide', self.streamers)
        for key, value in {'managed_channel:1:streamer-lounge': self.lounge.id,
                           'managed_channel:1:streamer-guide': self.guide.id,
                           'managed_role:1:streamer': 95, 'streamer_area:1': '1'}.items():
            db.set_setting(key, str(value))
        await welcome.ensure_post(self.guild, self.lounge)
        self.thread = self.lounge.threads[0]
        self.thread.send = AsyncMock()

    def member(self, *roles, mid=50, bot=False):
        return SimpleNamespace(id=mid, guild=self.guild, bot=bot, mention=f'<@{mid}>',
                               roles=[SimpleNamespace(id=role) for role in roles])

    async def test_greets_once_and_pings_only_the_new_streamer(self):
        for before, after in ((self.member(), self.member(95)), (self.member(95), self.member()),
                              (self.member(), self.member(95))):
            await welcome.on_role(before, after)
        self.thread.send.assert_awaited_once()
        sent = self.thread.send.await_args.kwargs
        self.assertIn('<@50>', sent['content'])
        self.assertIn(self.guide.mention, sent['content'])
        self.assertEqual(sent['allowed_mentions'].to_dict(), {'parse': [], 'users': [50]})

    async def test_other_changes_bots_and_inactive_area_stay_silent(self):
        await welcome.on_role(self.member(), self.member(7))
        await welcome.on_role(self.member(95), self.member(95, 7))
        await welcome.on_role(self.member(), self.member(95, bot=True))
        db.set_setting('streamer_area:1', '')
        await welcome.on_role(self.member(), self.member(95))
        self.thread.send.assert_not_awaited()

    async def test_failed_send_is_tried_again_and_post_is_reused(self):
        response = MagicMock(status=500, reason='error')
        self.thread.send.side_effect = discord.HTTPException(response, 'error')
        with self.assertRaises(discord.HTTPException):
            await welcome.on_role(self.member(), self.member(95))
        self.thread.send.side_effect = None
        await welcome.on_role(self.member(), self.member(95))
        self.assertEqual(self.thread.send.await_count, 2)
        await welcome.ensure_post(self.guild, self.lounge)
        self.assertEqual(len(self.lounge.threads), 1)
        self.lounge.threads.clear()  # Deleted by hand: a new post comes with the next welcome.
        self.assertIsNot(await welcome.ensure_post(self.guild, self.lounge), self.thread)


if __name__ == '__main__':
    unittest.main()
