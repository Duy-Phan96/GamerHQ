"""Official partner pictures in the deal channels; no Discord login."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import discord
import test_bot_organization as fixtures
from test_electricity_offer import berlin

from cogs import partner_pictures as screen
from services import partner_pictures as pictures
from services import structure_adoption_service as structure
from services import support_service as support
from services.server_service import ServerMessageError
from services.server_setup_service import repair_server


class PartnerPictureTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.BotOrganizationTests.setUp

    async def asyncSetUp(self):
        await fixtures.BotOrganizationTests.asyncSetUp(self)
        for patcher in (patch.object(structure, '_announce', AsyncMock()),
                        patch.object(type(self.guild.categories[0]), 'position', 0, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        await repair_server(self.guild, self.bot)
        self.cards, self.deleted = {name: [] for name in pictures.DAYS}, []
        self.boards = {name: support.resource(self.guild, name) for name in pictures.DAYS}
        for name, board in self.boards.items():
            patcher = patch.multiple(board, create=True, send=self.sender(name), get_partial_message=self.partial)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sender(self, name):
        async def send(**card):
            await asyncio.sleep(0)
            self.cards[name].append(card)
            return SimpleNamespace(id=f'{name}-{len(self.cards[name])}')
        return send

    def partial(self, message_id):
        return SimpleNamespace(delete=AsyncMock(side_effect=lambda: self.deleted.append(message_id)))

    def counts(self):
        return [len(self.cards[name]) for name in pictures.DAYS]

    def test_list_holds_only_official_addresses_with_our_link(self):
        self.assertEqual({name: len(items) for name, items in pictures.PICTURES.items()},
                         {'controller-deals': 9, 'setup-deals': 3, 'ai-tools': 6, 'electricity': 2})
        items = [item for group in pictures.PICTURES.values() for item in group]
        self.assertEqual(len({item['link'] for item in items}), 20)
        self.assertEqual(len({item['image'] for item in items}), 20)
        for item in items:
            link = urlsplit(item['link'])
            self.assertEqual((link.scheme, link.netloc, link.path), ('https', 'www.awin1.com', '/cread.php'))
            self.assertEqual(parse_qs(link.query)['r'], ['3095707'])
            self.assertIn(urlsplit(item['image']).netloc, ('a1.awin1.com', 'cdn.shopify.com'))

    async def test_off_by_default(self):
        self.assertEqual(await pictures.send_due(self.guild, berlin(8, 19)), 0)
        self.assertEqual(self.counts(), [0, 0, 0, 0])

    async def test_post_has_label_first_and_unchanged_picture_and_link(self):
        self.assertEqual(await pictures.turn_on(self.guild, berlin(4, 12)), [])
        self.assertEqual(self.counts(), [1, 1, 1, 1])
        for name, cards in self.cards.items():
            card, item = cards[0], pictures.PICTURES[name][0]
            self.assertTrue(card['content'].startswith('**Anzeige · Ad**'))
            self.assertEqual((card['embed'].image.url, card['embed'].url), (item['image'], item['link']))
            self.assertEqual([button.url for button in card['view'].children], [item['link']])

    async def test_one_picture_per_channel_and_week(self):
        await pictures.turn_on(self.guild, berlin(4, 12))  # Monday; this week's dates are covered.
        self.assertEqual(await pictures.send_due(self.guild, berlin(8, 19)), 0)
        self.assertEqual(await pictures.send_due(self.guild, berlin(12, 17)), 0)
        self.assertEqual(await pictures.send_due(self.guild, berlin(12, 18)), 1)  # Tuesday: controllers.
        self.assertEqual(await pictures.send_due(self.guild, berlin(12, 19)), 0)
        self.assertEqual((self.counts(), self.deleted), ([2, 1, 1, 1], ['controller-deals-1']))
        self.assertEqual(await pictures.send_due(self.guild, berlin(15, 18)), 3)  # Offline until Friday.
        self.assertEqual(await pictures.send_due(self.guild, berlin(22, 18)), 3)  # Mouse pads: the late post still counts.
        # Two pictures in #random-coupons: the third post starts again with the first.
        self.assertEqual([card['embed'].image.url for card in self.cards['electricity']],
                         [pictures.PICTURES['electricity'][index]['image'] for index in (0, 1, 0)])

    async def test_turn_off_removes_the_pictures_and_keeps_the_place_in_the_list(self):
        await pictures.turn_on(self.guild, berlin(4, 12))
        await pictures.turn_off(self.guild)
        self.assertEqual(sorted(self.deleted), sorted(f'{name}-1' for name in pictures.DAYS))
        self.assertEqual(await pictures.send_due(self.guild, berlin(22, 18)), 0)
        await pictures.turn_on(self.guild, berlin(25, 12))
        self.assertEqual(self.cards['ai-tools'][1]['embed'].image.url, pictures.PICTURES['ai-tools'][1]['image'])

    async def test_double_click_posts_once(self):
        await asyncio.gather(pictures.turn_on(self.guild, berlin(4, 12)), pictures.turn_on(self.guild, berlin(4, 12)))
        self.assertEqual(self.counts(), [1, 1, 1, 1])

    async def test_failures_do_not_stop_other_channels(self):
        refused = discord.Forbidden(MagicMock(status=403, reason=''), 'Missing Access')
        with patch.object(self.boards['ai-tools'], 'send', AsyncMock(side_effect=refused)):
            self.assertEqual(await pictures.turn_on(self.guild, berlin(4, 12)), ['ai-tools'])
        broken = AsyncMock(side_effect=TimeoutError)
        with patch.object(self.boards['controller-deals'], 'send', broken):
            self.assertEqual(await pictures.send_due(self.guild, berlin(15, 19)), 3)
            self.assertEqual(await pictures.send_due(self.guild, berlin(15, 20)), 0)
        self.assertEqual(broken.await_count, 1)  # An uncertain send is not repeated.

    async def test_nothing_posted_stays_off(self):
        with patch.object(pictures, 'channel', return_value=None), self.assertRaises(ServerMessageError):
            await pictures.turn_on(self.guild, berlin(4, 12))
        self.assertFalse(pictures.config(self.guild)['enabled'])

    async def test_settings_screen(self):
        def labels():
            return [item.label for item in screen.SettingsView(self.guild, 1).children]
        interaction = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
                                      edit_original_response=AsyncMock())
        self.assertEqual(labels(), ['Turn On', 'Preview', 'Back to Management'])
        with patch.object(screen, 'check_admin', AsyncMock(return_value=True)):
            view = screen.SettingsView(self.guild, 1)
            await view.preview(interaction)
            self.assertEqual(self.counts(), [0, 0, 0, 0])
            shown = interaction.response.send_message.await_args.kwargs
            self.assertEqual((shown['ephemeral'], len(shown['embeds'])), (True, 4))
            await view.turn_on(interaction)
        self.assertEqual(labels(), ['Turn Off', 'Preview', 'Back to Management'])
        with patch.object(screen, 'check_admin', AsyncMock(return_value=False)):
            await view.turn_off(interaction)
        self.assertTrue(pictures.config(self.guild)['enabled'])


if __name__ == '__main__':
    unittest.main()
