"""Topic deal channels, #ai-news and #random-coupons (owner 2026-12-25); no Discord login."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import amazon_integration_service as amazon
from services import deals_area as deals
from services import electricity_offer
from services import managed_message_service as managed
from services import message_reconciliation as reconcile
from services import onboarding_service as onboarding
from services import structure_adoption_service as structure
from services import support_service as support
from services.server_setup_service import repair_server
import test_bot_organization as fixtures

OLD = {'amazon': '🛒・amazon', 'ai-tools': '🤖・ai-tools', 'electricity': '🇩🇪・electricity'}
# Names between 2026-12-25 and 2026-12-29.
V1 = {'amazon': '🎧・pc-gear-deals', 'tech-deals': '🖥️・tech-deals', 'setup-deals': '🪑・setup-deals'}


class DealsAreaTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.BotOrganizationTests.setUp

    async def asyncSetUp(self):
        await fixtures.BotOrganizationTests.asyncSetUp(self)
        for patcher in (patch.object(structure, '_announce', AsyncMock()),
                        patch.object(type(self.guild.categories[0]), 'position', 0, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        await repair_server(self.guild, self.bot)
        electricity_offer.save(self.guild, enabled=False)  # Has its own tests.
        for name, label in OLD.items():
            support.resource(self.guild, name).name = label

    async def apply(self):
        changed, failed = [], []
        await deals.ensure(self.guild, changed, failed, actor_id=7)
        return changed, failed

    async def test_renames_once_and_keeps_ids_and_pins(self):
        ids = {name: support.resource(self.guild, name).id for name in support.PARTNER_CHANNELS}
        pins = {name: list(support.resource(self.guild, name).messages) for name in ids}
        self.assertEqual(sum('rename' in line for line in deals.pending(self.guild)), 3)
        changed, failed = await self.apply()
        self.assertEqual(failed, [])
        self.assertEqual(len(changed), 3)
        for name, label in support.PARTNER_CHANNELS.items():
            channel = support.resource(self.guild, name)
            self.assertEqual((channel.id, channel.name), (ids[name], label))
            self.assertEqual(list(channel.messages), pins[name])
        self.assertEqual(deals.pending(self.guild), [])
        # Later owner changes win: the step never renames or sorts a second time.
        support.resource(self.guild, 'ai-tools').name = '🤖・ai-tools'
        self.assertEqual(await self.apply(), ([], []))
        self.assertEqual(support.resource(self.guild, 'ai-tools').name, '🤖・ai-tools')

    async def test_gaming_specific_names_follow_once_on_a_server_with_the_first_layout(self):
        await self.apply()
        db.set_setting(deals.version_key(self.guild), '1')
        for name, label in V1.items():
            support.resource(self.guild, name).name = label
        support.resource(self.guild, 'ai-tools').name = '🤖・ai-tools'  # renamed back by the owner
        ids = {name: support.resource(self.guild, name).id for name in V1}
        self.assertEqual(sum('rename' in line for line in deals.pending(self.guild)), 3)
        changed, failed = await self.apply()
        self.assertEqual((len(changed), failed), (3, []))
        for name in V1:
            channel = support.resource(self.guild, name)
            self.assertEqual((channel.id, channel.name), (ids[name], support.PARTNER_CHANNELS[name]))
        self.assertEqual(support.resource(self.guild, 'ai-tools').name, '🤖・ai-tools')
        self.assertEqual(deals.pending(self.guild), [])
        self.assertEqual(await self.apply(), ([], []))

    async def test_creates_new_channels_once_unless_the_owner_removed_them(self):
        # DEALS & SHOPPING is optional: the template itself never creates these (Staging 2026-12-25).
        for name in deals.NEW_BOARDS:
            channel = support.resource(self.guild, name)
            self.guild.text_channels.remove(channel)
            db.set_setting(support.channel_key(self.guild, name), '')
        db.set_setting(f'managed_channel_removed:{self.guild.id}:setup-deals', '1')
        self.assertEqual([line for line in deals.pending(self.guild) if 'create' in line],
                         ['Deals: create #🌸・anime-deals', 'Deals: create #🔧・pc-parts-deals',
                          'Deals: create #🎮・controller-deals', 'Deals: create #🖥️・monitor-deals'])
        changed, failed = await self.apply()
        self.assertEqual(failed, [])
        self.assertEqual(sum('Created' in line for line in changed), 4)
        for name in ('anime-deals', 'tech-deals', 'controller-deals', 'monitor-deals'):
            channel = support.resource(self.guild, name)
            self.assertEqual(channel.name, support.PARTNER_CHANNELS[name])
            self.assertIs(channel.overwrites_for(self.guild.default_role).send_messages, False)
            self.assertTrue(channel.overwrites_for(self.members['amazon']).send_messages)
            self.assertTrue(channel.messages)
        self.assertIsNone(support.resource(self.guild, 'setup-deals'))
        self.assertEqual(deals.pending(self.guild), [])
        self.assertEqual(await self.apply(), ([], []))

    async def test_owner_name_stays_and_adopted_old_name_is_dropped(self):
        from services.channel_adoption_service import key, stored
        support.resource(self.guild, 'amazon').name = '🛍️・my-shop'
        board = support.resource(self.guild, 'electricity')
        db.set_setting(key(self.guild, 'electricity'), json.dumps({'channel_id': board.id, 'name': board.name}))
        self.assertEqual((await self.apply())[1], [])
        self.assertEqual(support.resource(self.guild, 'amazon').name, '🛍️・my-shop')
        self.assertEqual(board.name, '🎟️・random-coupons')
        self.assertNotIn('name', stored(self.guild, 'electricity'))

    async def test_amazon_bot_may_post_only_in_topic_channels(self):
        publisher = self.members['amazon']
        for name in support.AMAZON_BOARDS:
            support.resource(self.guild, name).overwrites.pop(publisher, None)
        self.assertEqual(amazon.diagnostics(self.guild)[1], 'REPAIRABLE')
        self.assertEqual((await self.apply())[1], [])
        self.assertEqual(amazon.diagnostics(self.guild)[1], 'PASS')
        for name in support.PARTNER_CHANNELS:
            allowed = support.resource(self.guild, name).overwrites_for(publisher).send_messages is True
            self.assertEqual(allowed, name in support.AMAZON_BOARDS, name)

    async def test_amazon_rights_never_name_a_right_the_host_lacks(self):
        # Discord answers 403 otherwise (Staging 2026-12-25: bot without Administrator).
        own = discord.Permissions(manage_channels=True, manage_roles=True, manage_messages=True)
        support.resource(self.guild, 'tech-deals').overwrites.pop(self.members['amazon'], None)
        with patch.object(self.guild.me, 'guild_permissions', own):
            self.assertEqual((await self.apply())[1], [])
            value = support.resource(self.guild, 'tech-deals').overwrites_for(self.members['amazon'])
        self.assertTrue(value.send_messages)
        self.assertIs(value.manage_channels, False)
        self.assertIsNone(value.manage_roles)  # only administrators may set it in a channel
        self.assertIsNone(value.ban_members)
        self.assertIsNone(value.administrator)

    async def test_host_without_administrator_sets_access_target_by_target(self):
        # Staging 2026-12-26: 403 for the full edit, because threads are denied on these boards.
        await self.apply()
        publisher = self.members['amazon']
        own = discord.Permissions(view_channel=True, read_message_history=True, manage_roles=True, manage_messages=True,
                                  send_messages=True, embed_links=True, attach_files=True)
        board = support.resource(self.guild, 'tech-deals')
        board.overwrites.pop(publisher)
        board.overwrites[self.guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        write = type(board).set_permissions

        async def discord_rule(channel, target, *, overwrite, **kwargs):
            for (bit, old), (_, new) in zip(channel.overwrites_for(target), overwrite):
                if old != new and (bit == 'manage_roles' or not getattr(own, bit)):
                    raise RuntimeError(f'403 {bit}')
            await write(channel, target, overwrite=overwrite, **kwargs)

        with patch.object(type(board), 'set_permissions', discord_rule), \
                patch.object(self.guild.me, 'guild_permissions', own), \
                patch.object(type(board), 'permissions_for', lambda channel, member: own), \
                patch.object(type(board), 'edit', AsyncMock(side_effect=RuntimeError('403 full edit'))):
            await amazon.repair(board, 'tech-deals')
        self.assertTrue(all(getattr(board.overwrites_for(publisher), bit) for bit in amazon.BOT_RIGHTS))
        self.assertIsNone(board.overwrites_for(publisher).create_public_threads)
        self.assertTrue(board.overwrites_for(self.guild.me).manage_messages)
        self.assertEqual(deals.pending(self.guild), [])

        board.overwrites.pop(publisher)
        own.embed_links = False
        with patch.object(type(board), 'permissions_for', lambda channel, member: own):
            with self.assertRaisesRegex(RuntimeError, 'GamerHQ itself lacks embed_links'):
                await amazon.repair(board, 'tech-deals')

    async def test_texts_are_posted_even_when_amazon_access_fails(self):
        for name in support.AMAZON_BOARDS:
            support.resource(self.guild, name).messages.clear()
        with patch.object(amazon, 'repair', AsyncMock(side_effect=RuntimeError('Missing Permissions'))):
            failed = (await self.apply())[1]
        self.assertEqual(len(failed), len(support.PUBLISHER_BOARDS))
        self.assertIn('Missing Permissions', failed[0])
        self.assertTrue(all(support.resource(self.guild, name).messages for name in support.AMAZON_BOARDS))

    def forget(self, section):
        """The runtime DB no longer knows this board's message."""
        key = support.message_key(self.guild, section)
        db.set_setting(key, '')
        with db.connect() as conn:
            conn.execute('DELETE FROM managed_message_content WHERE setting_key=?', (key,))

    async def test_long_history_adopts_the_pin_and_one_board_never_stops_the_others(self):
        # Production 2026-12-28: #free-games came first, had a long history and no stored message.
        await self.apply()
        boards = {name: support.resource(self.guild, name) for name in ('free-games', 'amazon', 'electricity', 'setup-deals')}
        old = {name: next(iter(boards[name].messages.values())) for name in ('free-games', 'amazon')}
        old['free-games'].content = '# 🎁 Free Games\n\nAn older text.'
        old['amazon'].content = '# 🛒 Amazon\n\nAn older text.'
        boards['electricity'].messages.clear()
        boards['setup-deals'].messages.clear()
        for section in ('free_games', 'amazon', 'household', 'setup_deals'):
            self.forget(section)
        for name in ('free-games', 'amazon', 'electricity'):
            for _ in range(reconcile.SCAN_LIMIT + 1):
                await boards[name].send(content='A deal')
        sends = {name: board.sends for name, board in boards.items()}
        failed = (await self.apply())[1]
        # Without a pin the bot cannot know whether an old text exists: it names that board only.
        self.assertEqual(len(failed), 1)
        self.assertIn('#🎟️・random-coupons', failed[0])
        self.assertIn('history scan limit', failed[0])
        self.assertEqual({name: board.sends - sends[name] for name, board in boards.items()},
                         {'free-games': 0, 'amazon': 0, 'electricity': 0, 'setup-deals': 1})
        self.assertEqual(old['free-games'].content, support.FREE_GAMES_TEXT)
        self.assertEqual(old['amazon'].content, support.AMAZON_TEXT)
        self.assertEqual(deals.pending(self.guild), ['Deals: post the text in #🎟️・random-coupons'])

    async def test_customized_text_survives_and_outdated_text_is_announced(self):
        await self.apply()
        key = support.message_key(self.guild, 'amazon')
        board = support.resource(self.guild, 'amazon')
        state = managed.load(key)
        message = board.messages[state['message_id']]
        message.content = '# 🎧 Duys Text'
        state.update(content=message.content, content_hash=managed.digest(message.content), customized=True,
                     default_content='# 🛒 Amazon')
        managed.store(state)
        for _ in range(reconcile.SCAN_LIMIT + 1):
            await board.send(content='A deal')
        self.assertEqual(deals.pending(self.guild), ['Deals: update the text in #🎧・headset-deals'])
        self.assertEqual((await self.apply())[1], [])
        self.assertEqual(message.content, '# 🎧 Duys Text')
        self.assertEqual(deals.pending(self.guild), [])

    async def test_failed_run_keeps_apply_template_available(self):
        await self.apply()
        self.assertEqual(deals.pending(self.guild), [])
        support.resource(self.guild, 'tech-deals').overwrites.pop(self.members['amazon'], None)
        board = support.resource(self.guild, 'setup-deals')
        board.messages.clear()
        db.set_setting(support.message_key(self.guild, 'setup_deals'), '')
        with db.connect() as conn:
            conn.execute('DELETE FROM managed_message_content WHERE setting_key=?', (support.message_key(self.guild, 'setup_deals'),))
        self.assertEqual(deals.pending(self.guild), ['Deals: post the text in #🖱️・mouse-keyboard-deals',
                                                     'Deals: set the Amazon bot access'])
        self.assertEqual((await self.apply())[1], [])
        self.assertEqual(deals.pending(self.guild), [])

    def test_old_and_new_names_are_the_same_resource(self):
        for name, label in support.PARTNER_CHANNELS.items():
            self.assertEqual(onboarding.alias(label), name)
        for name, label in (*OLD.items(), *V1.items()):
            self.assertEqual(onboarding.alias(label), name)
        self.assertEqual(onboarding.shown_name('amazon'), 'headset-deals')


if __name__ == '__main__':
    unittest.main()
