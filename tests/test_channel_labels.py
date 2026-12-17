import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services import channel_labels


class ChannelLabelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=1)
        self.channels = {
            'newbies': SimpleNamespace(name='👋・newbies', edit=AsyncMock()),
            'gaming-chat': SimpleNamespace(name='my-own-chat', edit=AsyncMock()),
            'membercards': SimpleNamespace(name='🪪・membercards', edit=AsyncMock(side_effect=RuntimeError)),
        }

    def lookup(self, guild, key):
        return self.channels.get(key)

    async def test_renames_only_old_defaults(self):
        changed, failed = [], []
        with patch.object(channel_labels, 'core_channel', self.lookup):
            notes = channel_labels.pending(self.guild)
            await channel_labels.ensure(self.guild, changed, failed)
        self.assertEqual(len(notes), 2)
        self.channels['newbies'].edit.assert_awaited_once()
        self.assertEqual(self.channels['newbies'].edit.await_args.kwargs['name'], '🌱・newbies')
        self.channels['gaming-chat'].edit.assert_not_awaited()
        self.assertEqual(len(changed), 1)
        self.assertEqual(len(failed), 1)


if __name__ == '__main__':
    unittest.main()
