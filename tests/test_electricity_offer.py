"""Weekly electricity card and the Awin bot's access in #random-coupons; no Discord login."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import test_bot_organization as fixtures

from cogs import electricity_offer as screen
from cogs.tickets import SupportOffers
from database import db
from services import amazon_integration_service as access
from services import deals_area as deals
from services import electricity_offer as offer
from services import structure_adoption_service as structure
from services import support_service as support
from services.health_service import scan
from services.server_setup_service import repair_server


def berlin(day, hour, month=1):
    return datetime(2027, month, day, hour, tzinfo=offer.BERLIN).timestamp()


class OfferTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.BotOrganizationTests.setUp

    async def asyncSetUp(self):
        await fixtures.BotOrganizationTests.asyncSetUp(self)
        for patcher in (patch.object(structure, '_announce', AsyncMock()),
                        patch.object(type(self.guild.categories[0]), 'position', 0, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        await repair_server(self.guild, self.bot)
        self.board = support.resource(self.guild, 'electricity')

    def sending(self):
        """Record cards instead of sending; message IDs 501, 502, …"""
        self.cards, self.deleted = [], []

        async def send(**card):
            self.cards.append(card)
            return SimpleNamespace(id=500 + len(self.cards))

        def partial(message_id):
            return SimpleNamespace(delete=AsyncMock(side_effect=lambda: self.deleted.append(message_id)))
        return patch.multiple(self.board, send=send, get_partial_message=partial, create=True)

    async def test_apply_template_posts_the_first_card_once(self):
        self.assertTrue(any('electricity offer' in line for line in deals.pending(self.guild)))
        with self.sending():
            for _ in range(2):
                changed, failed = [], []
                await offer.ensure(self.guild, changed, failed)
                self.assertEqual(failed, [])
            self.assertEqual((len(self.cards), changed), (1, []))
            self.assertEqual(offer.pending(self.guild), [])
            await offer.turn_off(self.guild)
            await offer.ensure(self.guild, changed, failed)  # The owner's decision stays.
        self.assertEqual((len(self.cards), self.deleted), (1, [501]))
        card = self.cards[0]
        self.assertEqual(card['embed'].image.url, 'attachment://electricity-offer.webp')
        self.assertEqual(card['content'], '**Anzeige · Ad**')
        self.assertIn('commission', card['embed'].footer.text)
        self.assertNotIn('teleson', str(card['embed'].to_dict()).casefold())
        text = str(card['embed'].to_dict())
        for part in ('10 € voucher', 'Amazon', 'Instant Gaming', 'once our commission has arrived'):
            self.assertIn(part, text)

    async def test_refused_first_post_is_reported_and_stays_open(self):
        refused = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403, reason=''), 'Missing Access'))
        changed, failed = [], []
        with patch.object(self.board, 'send', refused):
            await offer.ensure(self.guild, changed, failed)
        self.assertEqual((changed, len(failed)), ([], 1))
        self.assertTrue(offer.pending(self.guild))

    async def test_weekly_rhythm_keeps_one_card(self):
        with self.sending():
            await offer.turn_on(self.guild, berlin(1, 12))  # Friday: the next Sunday is too close.
            self.assertFalse(await offer.send_due(self.guild, berlin(3, 19)))
            self.assertFalse(await offer.send_due(self.guild, berlin(10, 17)))
            self.assertTrue(await offer.send_due(self.guild, berlin(10, 18)))
            self.assertFalse(await offer.send_due(self.guild, berlin(10, 19)))
            self.assertTrue(await offer.send_due(self.guild, berlin(18, 9)))  # Offline on Sunday.
            self.assertTrue(await offer.send_due(self.guild, berlin(24, 18)))
            await offer.turn_off(self.guild)
            self.assertFalse(await offer.send_due(self.guild, berlin(31, 18)))
        self.assertEqual((len(self.cards), self.deleted), (4, [501, 502, 503, 504]))

    async def test_uncertain_weekly_send_is_not_repeated(self):
        offer.save(self.guild, enabled=True)
        with patch.object(self.board, 'send', AsyncMock(side_effect=TimeoutError)) as send:
            with self.assertRaises(TimeoutError):
                await offer.send_due(self.guild, berlin(10, 18))
            self.assertFalse(await offer.send_due(self.guild, berlin(10, 19)))
        self.assertEqual(send.await_count, 1)

    async def test_button_works_on_the_current_card_only(self):
        offer.save(self.guild, message=700)

        def press(message_id, channel_id=self.board.id):
            message = SimpleNamespace(id=message_id, author=self.guild.me, webhook_id=None, guild=self.guild,
                                      type=discord.MessageType.default, channel=self.board)
            return SimpleNamespace(guild=self.guild, message=message, channel_id=channel_id, user=MagicMock(),
                                   response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        self.assertFalse(offer.is_current(press(701)))
        self.assertFalse(offer.is_current(press(700, channel_id=1)))
        with patch('cogs.tickets.tickets.open_ticket', AsyncMock(return_value=({}, True))) as opened, \
                patch('cogs.tickets.reply_opened_ticket', AsyncMock()), \
                patch('cogs.ticket_entry_repair.reject', AsyncMock()) as rejected:
            await SupportOffers().request(press(700), 'ELECTRICITY_REQUEST')
            opened.assert_awaited_once()
            await SupportOffers().request(press(701), 'ELECTRICITY_REQUEST')
            opened.assert_awaited_once()
            rejected.assert_awaited_once()

    async def test_settings_screen(self):
        def labels():
            return [item.label for item in screen.SettingsView(self.guild, 1).children if hasattr(item, 'label')]
        self.assertEqual(labels(), ['Turn On', 'Preview', 'Back to Management'])
        interaction = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
                                      edit_original_response=AsyncMock())
        with self.sending(), patch.object(screen, 'check_admin', AsyncMock(return_value=True)):
            view = screen.SettingsView(self.guild, 1)
            await view.turn_on(interaction)
            self.assertEqual(labels(), ['Post Now', 'Turn Off', 'Preview', 'Back to Management'])
            view.day._values = ['2']
            await view.choose_day(interaction)
            await view.preview(interaction)
        self.assertEqual(offer.config(self.guild)['weekday'], 2)
        self.assertIn('Wednesday', interaction.edit_original_response.await_args.kwargs['content'])
        self.assertNotIn('view', interaction.response.send_message.await_args.kwargs)
        with patch.object(screen, 'check_admin', AsyncMock(return_value=False)):
            await screen.SettingsView(self.guild, 1).turn_off(interaction)
        self.assertTrue(offer.config(self.guild)['enabled'])


class AwinAccessTests(unittest.IsolatedAsyncioTestCase):
    setUp = OfferTests.setUp
    asyncSetUp = OfferTests.asyncSetUp

    async def test_selected_bot_may_post_only_in_random_coupons(self):
        bot = self.members['awin']
        self.assertTrue(all(getattr(self.board.overwrites_for(bot), bit) is True for bit in access.BOT_RIGHTS))
        self.assertFalse(self.board.overwrites_for(bot).manage_messages)
        self.assertIsNot(self.board.overwrites_for(self.members['amazon']).send_messages, True)
        for name in support.PARTNER_CHANNELS:
            if name != 'electricity':
                self.assertIsNot(support.resource(self.guild, name).overwrites_for(bot).send_messages, True, name)

    async def test_lost_access_is_shown_and_restored_by_apply_template(self):
        offer.save(self.guild, enabled=False)
        bot = self.members['awin']
        await deals.ensure(self.guild, [], [], actor_id=7)
        self.board.overwrites[bot] = discord.PermissionOverwrite(send_messages=False)
        self.assertIn('Deals: set the Awin bot access', deals.pending(self.guild))
        row = next(f for f in await scan(self.guild, self.bot, messages=False) if f.name == access.AWIN_LABEL)
        self.assertEqual(row.state, 'REPAIRABLE')
        failed = []
        await deals.ensure(self.guild, [], failed, actor_id=7)
        self.assertEqual((failed, deals.pending(self.guild)), ([], []))
        self.assertEqual(access.awin_diagnostics(self.guild)[1], 'PASS')

    async def test_without_a_selected_bot_nothing_is_reported(self):
        with patch('config.AWIN_BOT_ID', 0):
            db.set_setting(f'bot_member:{self.guild.id}:awin', '')
            self.assertIsNone(access.awin_diagnostics(self.guild))
            self.assertFalse(any(f.name == access.AWIN_LABEL for f in await scan(self.guild, self.bot, messages=False)))


if __name__ == '__main__':
    unittest.main()
