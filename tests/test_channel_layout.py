"""One-time channel layout step (owner decision 2026-12-22); no Discord login."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import test_onboarding as fixtures
from cogs import owner_changelog
from database import db
from services import channel_layout as layout
from services import onboarding_service as onboarding
from services import owner_change_feed as feed
from services import server_setup_service as setup
from services import structure_adoption_service as structure


class TextChannel(fixtures.FakeChannel):
    __class__ = discord.TextChannel


class Guild(fixtures.FakeGuild):
    def add_channel(self, name, category):
        self.sequence += 1
        channel = TextChannel(self, name, category, self.sequence)
        self.text_channels.append(channel)
        return channel

    def add_category(self, name):
        category = super().add_category(name)
        category.position = len(self.categories) - 1
        return category


OLD = (
    ('📊 SERVER STATS', None, ()),
    ('👋 START HERE', 'start-here', (
        '👋・welcome', '📜・rules', '📢・announcements', '🎮・choose-your-games', '👤・choose-your-roles',
        '📘・guide', '❓・faq', '🏆・xp-progression', '💡・suggestions', '🆘・need-support', '📋・applications')),
    ('🎮 GAMES', 'games', ('valorant',)),
    ('💬 COMMUNITY', 'community', (
        '🌱・newbies', '💬・general', '👋・introductions', '🤖・bot-commands', '🎮・gaming-chat', '📇・membercards')),
    ('🛒 MARKETPLACE', 'partners-benefits', ('📰・gaming-news',)),
    ('🔒 STAFF', None, ('💬・staff-chat',)),
    ('💜 SUPPORT GAMERHQ', 'support-area', ('💎・server-boosters', '📣・server-promotion', '💝・donations')),
    ('🏆 EVENTS', 'events', (
        '📅・create-event', '🌐・public-events', '📅・event-calendar', '🎉・community-events', '🏆・tournaments',
        '🎁・giveaways')),
    ('🔊 VOICE CHANNELS', 'voice-channels', ('⚙️・manage-voice',)),
    ('🎥 STREAMERS', 'streamers', (
        '📖・streamer-guide', '📅・streamer-calendar', '🔴・streamer-events', '🎙️・streamer-cards')),
    # Created by the template right before the layout step, at the bottom.
    ('⚙️ SET UP YOUR PROFILE', 'set-up-your-profile', ()),
    ('🆘 HELP & FEEDBACK', 'help-feedback', ()),
)


class LayoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db'),
                        patch.object(structure, '_announce', AsyncMock())):
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        self.guild = Guild()
        self.guild.owner_id = 7
        self.channels, self.categories = {}, {}
        for name, key, children in OLD:
            category = self.guild.add_category(name)
            self.categories[key or name] = category
            if key:
                db.set_setting(f'managed_category:1:{key}', category.id)
            for child in children:
                channel = self.guild.add_channel(child, category)
                logical = onboarding.alias(child)
                self.channels[logical] = channel
                if logical not in {'newbies', 'valorant', 'staff-chat'}:
                    db.set_setting(f'managed_channel:1:{logical}', channel.id)
        self.staff_view = discord.PermissionOverwrite(view_channel=False)
        self.categories['🔒 STAFF'].overwrites[self.guild.default_role] = self.staff_view

    def tree(self):
        result = []
        for category in sorted(self.guild.categories, key=lambda c: c.position):
            children = sorted((c for c in self.guild.text_channels if c.category is category),
                              key=lambda c: c.position)
            result.append((category.name, [c.name.split('・')[-1] for c in children]))
        return result

    async def apply(self):
        changed, failed = [], []
        await layout.ensure(self.guild, changed, failed, actor_id=7)
        return changed, failed

    async def test_target_layout_keeps_ids_overwrites_and_runs_once(self):
        rights = {self.guild.custom: discord.PermissionOverwrite(view_channel=True, attach_files=False)}
        self.channels['faq'].overwrites = dict(rights)
        ids = {name: channel.id for name, channel in self.channels.items()}
        notes = layout.pending(self.guild)
        self.assertTrue(any('MARKETPLACE to 🛍️ DEALS & SHOPPING' in n for n in notes), notes)
        self.assertTrue(any('to HELP & FEEDBACK' in n and 'faq' in n for n in notes), notes)
        changed, failed = await self.apply()
        self.assertEqual(failed, [])
        self.assertTrue(changed)
        self.assertEqual(self.tree(), [
            ('📊 SERVER STATS', []),
            ('👋 START HERE', ['welcome', 'rules', 'announcements', 'guide']),
            ('⚙️ SET UP YOUR PROFILE', ['choose-your-games', 'choose-your-roles', 'xp-progression']),
            ('💬 COMMUNITY', ['general', 'gaming-chat', 'introductions', 'membercards', 'bot-commands', 'newbies']),
            ('🏆 EVENTS', ['event-calendar', 'events', 'suggest-event', 'tournaments', 'giveaways',
                          'community-events']),
            ('🔊 VOICE CHANNELS', ['manage-voice']),
            ('🎥 STREAMERS', ['streamer-schedule', 'streamer-cards', 'streamer-guide', 'streamer-events']),
            ('🎮 GAMES', ['valorant']),
            ('🛍️ DEALS & SHOPPING', ['gaming-news']),
            ('💜 SUPPORT GAMERHQ', ['server-boosters', 'vote-for-gamerhq', 'donations']),
            ('🆘 HELP & FEEDBACK', ['faq', 'need-support', 'suggestions', 'applications']),
            ('🔒 STAFF', ['staff-chat']),
        ])
        self.assertEqual(ids, {name: channel.id for name, channel in self.channels.items()})
        self.assertEqual(self.channels['faq'].overwrites, rights)
        # The result is the stored layout, so no repair moves anything back.
        state = structure.runtime_state(self.guild, 'channel', 'faq')
        self.assertEqual(state['category_id'], self.categories['help-feedback'].id)
        # Later owner changes win: the step never runs a second time.
        self.channels['faq'].category = self.categories['start-here']
        self.assertEqual(layout.pending(self.guild), [])
        self.assertEqual(await self.apply(), ([], []))
        self.assertIs(self.channels['faq'].category, self.categories['start-here'])

    async def test_one_undo_restores_the_old_layout(self):
        old = self.tree()
        await self.apply()
        changes = structure.recent_changes(self.guild)
        self.assertEqual([c['action'] for c in changes], ['layout_update'])
        self.assertTrue(feed.can_undo(changes[0]))
        text = owner_changelog.details(changes[0])
        self.assertIn('DEALS &', text)
        self.assertIn('Undo restores', text)
        self.assertLess(len(feed.render_notice(changes[0])), 2000)
        self.channels['donations'].name = 'my-donations'  # changed by hand afterwards
        await structure.undo_change(self.guild, SimpleNamespace(id=self.guild.owner_id), changes[0]['id'])
        restored = self.tree()
        self.assertEqual([name for name, _ in restored], [name for name, _ in old])
        self.assertEqual(dict(restored)['👋 START HERE'], dict(old)['👋 START HERE'])
        self.assertEqual(dict(restored)['💜 SUPPORT GAMERHQ'], ['server-boosters', 'server-promotion', 'my-donations'])
        self.assertEqual(structure.get_change(self.guild, changes[0]['id'])['status'], 'UNDONE')
        self.assertEqual(layout.pending(self.guild), [])

    async def test_owner_names_and_private_channels_stay(self):
        self.channels['create-event'].name = 'event-ideen'
        self.channels['suggestions'].overwrites[self.guild.default_role] = self.staff_view
        _, failed = await self.apply()
        self.assertEqual(failed, [])
        self.assertEqual(self.channels['create-event'].name, 'event-ideen')
        self.assertIs(self.channels['suggestions'].category, self.categories['start-here'])

    async def test_missing_category_is_reported_and_retried(self):
        self.guild.categories.remove(self.categories['help-feedback'])
        _, failed = await self.apply()
        self.assertTrue(any('HELP & FEEDBACK is missing' in f for f in failed), failed)
        self.assertIs(self.channels['faq'].category, self.categories['start-here'])
        self.assertFalse(layout.done(self.guild))
        self.guild.categories.append(self.categories['help-feedback'])
        _, failed = await self.apply()
        self.assertEqual(failed, [])
        self.assertIs(self.channels['faq'].category, self.categories['help-feedback'])

    async def test_new_category_is_placed_once_and_only_it_moves(self):
        await self.apply()
        old = [name for name, _ in self.tree()]
        category = self.guild.add_category('🎲 MINIGAMES')  # Discord appends it below STAFF
        db.set_setting('managed_category:1:minigames', category.id)
        self.assertEqual([name for name, _ in self.tree()][-1], '🎲 MINIGAMES')
        self.assertTrue(layout.pending_new(self.guild, 'minigames', '🎲 MINIGAMES'))
        changed, failed = [], []
        await layout.place_new(self.guild, 'minigames', changed, failed, actor_id=7)
        self.assertEqual((failed, len(changed)), ([], 1))
        names = [name for name, _ in self.tree()]
        self.assertEqual(names[names.index('🏆 EVENTS') + 1], '🎲 MINIGAMES')
        self.assertEqual([name for name in names if name != '🎲 MINIGAMES'], old)
        # The owner moves it afterwards: the step never touches it again.
        category.position = 99
        await layout.place_new(self.guild, 'minigames', changed, failed, actor_id=7)
        self.assertEqual(category.position, 99)
        self.assertEqual(layout.pending_new(self.guild, 'minigames', '🎲 MINIGAMES'), [])

    async def test_new_channels_are_placed_once_below_the_hobbies_forum(self):
        await self.apply()
        community = self.categories['community']
        def add(label, key):
            channel = self.guild.add_channel(label, community)
            channel.position = max(c.position for c in self.guild.text_channels) + 1
            db.set_setting(f'managed_channel:1:{key}', channel.id)
            return channel
        add('🌍・hobbies', 'hobbies')
        add('🤖・extra', 'extra')
        order = lambda: [c.name for c in sorted((c for c in self.guild.text_channels if c.category is community),
                                                key=lambda c: c.position)]
        old = order()
        names = ('pets', 'food', 'memes-and-clips')
        for name in names:
            add(name, name)
        changed, failed = [], []
        await layout.place_channels(self.guild, 'hobby-channels', names, changed, failed, actor_id=7)
        self.assertEqual((failed, len(changed)), ([], 1))
        at = old.index('🌍・hobbies') + 1
        self.assertEqual(order(), [*old[:at], *names, *old[at:]])
        self.assertTrue(layout.placed(self.guild, 'hobby-channels'))
        await layout.place_channels(self.guild, 'hobby-channels', names, changed, failed, actor_id=7)
        self.assertEqual(len(changed), 1)


class NameTests(unittest.TestCase):
    def test_old_and_new_names_are_the_same_resource(self):
        from cogs.server import _channel_alias
        for old, new in (('📅・create-event', '✨・suggest-event'), ('📣・server-promotion', '🗳️・vote-for-gamerhq'),
                         ('📅・streamer-calendar', '📅・streamer-schedule'),
                         ('🛒 MARKETPLACE', '🛍️ DEALS & SHOPPING')):
            self.assertEqual(onboarding.alias(old), onboarding.alias(new))
            self.assertEqual(setup.normalize_name(old), setup.normalize_name(new))
        self.assertEqual(_channel_alias('✨・suggest-event'), 'create-event')
        # The #events channel is never mistaken for the EVENTS category.
        for name in (onboarding.alias, setup.normalize_name, _channel_alias):
            self.assertEqual(name('🎉・events'), 'public-events')
        self.assertEqual(onboarding.alias('🏆 EVENTS'), 'events')
        self.assertEqual(setup.normalize_name('🏆 EVENTS'), 'events')
        self.assertEqual(onboarding.shown_name('create-event'), 'suggest-event')

    def test_blueprint_matches_the_layout(self):
        blueprint = {setup.normalize_name(c.name): [onboarding.alias(s.name) for s in c.channels]
                     for c in setup.SERVER_BLUEPRINT}
        self.assertNotIn('newbies', blueprint['community'])
        self.assertEqual(blueprint['events'], ['public-events', 'create-event', 'tournaments', 'giveaways'])
        for name in ('start-here', 'set-up-your-profile', 'community'):
            self.assertEqual(blueprint[name], list(layout.CHANNEL_ORDER[name]))
        self.assertEqual([*blueprint['help-feedback'], 'applications'], list(layout.CHANNEL_ORDER['help-feedback']))


if __name__ == '__main__':
    unittest.main()
