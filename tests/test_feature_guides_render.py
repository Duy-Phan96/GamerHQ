import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services import feature_guides


class GuideRenderTests(unittest.IsolatedAsyncioTestCase):
    def test_missing_channel_reads_as_plain_name_never_raw_placeholder(self):
        guild = SimpleNamespace(channels=[], id=1)
        with patch('services.bot_posts.resolve', side_effect=lambda guild, text: text.replace('{known}', '<#5>')):
            text = feature_guides.render(guild, 'See {known} and {streamer-calendar}.')
        self.assertEqual(text, 'See <#5> and #streamer-calendar.')

    async def test_refresh_only_edits_posted_guides(self):
        with patch.object(feature_guides, 'sync', new=AsyncMock(return_value=[])) as sync:
            await feature_guides.refresh(SimpleNamespace(id=1))
        sync.assert_awaited_once()
        self.assertEqual(sync.await_args.kwargs, {'create': False})

    async def test_refresh_never_raises(self):
        with patch.object(feature_guides, 'sync', new=AsyncMock(side_effect=RuntimeError('x'))):
            self.assertEqual(await feature_guides.refresh(SimpleNamespace(id=1)), [])


if __name__ == '__main__':
    unittest.main()
