"""Main game: member-list groups above the ranks, within the role limit."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest

import discord

import test_role_dividers as fixtures
from database import db
from services import main_game, progression_structure, role_dividers, role_service

Role, Member = fixtures.Role, fixtures.Member


class Guild(fixtures.Guild):
    def __init__(self):
        super().__init__()
        self.me = SimpleNamespace(id=1, top_role=self.bot_role,
                                  guild_permissions=discord.Permissions(manage_roles=True))
        self.default_role = self.everyone
        self.created = 0
        self.cache_lag = False
        self.hidden = []

    def get_role(self, ident):
        return next((r for r in self.roles if r.id == ident and r not in self.hidden), None)

    async def create_role(self, *, name, permissions, hoist=False, mentionable=False, **_):
        self.created += 1
        role = Role(1000 + self.created, name, 1, perms=permissions.value)
        role.hoist, role.mentionable, role.delete = hoist, mentionable, self._delete(role)
        self.roles.append(role)
        if self.cache_lag:
            self.hidden.append(role)
        return role

    def _delete(self, role):
        async def delete(reason=None):
            self.roles.remove(role)
            for member in self.members:
                member.roles = [r for r in member.roles if r.id != role.id]
        return delete

    async def fetch_roles(self):
        return list(self.roles)


class MainGameTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixtures.DividerTests.setUp(self)
        self.guild.__class__ = Guild
        Guild.__init__(self.guild)
        db.set_setting(progression_structure.role_key(self.guild, progression_structure.RANKS[0]), '3')
        self.games = {}
        for index, name in enumerate(('Alpha Testgame', 'Beta Testgame', 'Gamma Testgame')):
            game = db.upsert_custom_game(name, '🎲', 'Other')
            game_id = game['id'] if isinstance(game, dict) else game
            role = Role(500 + index, f'🎲 {name}', 2)
            self.guild.roles.append(role)
            db.set_game_role(game_id, role.id)
            db.set_game_selectable(game_id, True)
            self.games[name.split()[0]] = game_id
        self.guild.members = [Member(self.guild, 50 + i, [self.guild.rank]) for i in range(3)]
        self.selection = patch.object(role_service, 'set_game_selection', AsyncMock())
        self.selected = self.selection.start()

    def tearDown(self):
        self.selection.stop()
        fixtures.DividerTests.tearDown(self)

    def names(self, member):
        return [r.name for r in member.roles]

    async def test_choice_groups_member_above_rank_and_below_staff(self):
        member = self.guild.members[0]
        self.assertTrue(await main_game.choose(member, self.games['Beta']))
        self.assertTrue(await main_game.choose(self.guild.members[1], self.games['Alpha']))
        group = next(r for r in member.roles if r.name == '🕹️ Beta Testgame')
        self.assertTrue(group.hoist)
        self.assertFalse(group.mentionable)
        self.assertEqual((group.permissions.value, group.colour.value), (0, 0))
        order = fixtures.DividerTests.order(self)
        self.assertEqual(order[:5], ['Staff', 'GamerHQ', '🕹️ Alpha Testgame', '🕹️ Beta Testgame', '🥉 Bronze'])
        self.assertLess(group.position, self.guild.bot_role.position)
        self.assertIn(self.guild.rank, member.roles)  # the rank stays
        self.selected.assert_awaited_with(self.guild.members[1], [(self.games['Alpha'], 500, True, False)])

    async def test_switch_and_clear_keep_exactly_one_group(self):
        member = self.guild.members[0]
        await main_game.choose(member, self.games['Alpha'])
        await main_game.choose(member, self.games['Beta'])
        self.assertEqual([n for n in self.names(member) if '🕹️' in n], ['🕹️ Beta Testgame'])
        await main_game.choose(member, self.games['Alpha'])
        self.assertEqual(self.guild.created, 2)  # switching back creates nothing new
        await main_game.choose(member, None)
        self.assertEqual(self.names(member), ['🥉 Bronze'])
        await main_game.sync(self.guild)
        self.assertFalse(any('🕹️' in r.name for r in self.guild.roles))
        self.assertEqual(db.get_managed_roles(main_game.KIND), [])

    async def test_group_limit_waits_and_fills_up(self):
        a, b, c = self.guild.members
        with patch.object(main_game, 'MAX_GROUPS', 1):
            self.assertTrue(await main_game.choose(a, self.games['Alpha']))
            self.assertFalse(await main_game.choose(b, self.games['Beta']))
            self.assertEqual(main_game.main_game(b)['name'], 'Beta Testgame')
            self.assertEqual(self.names(b), ['🥉 Bronze'])
            await main_game.choose(a, None)
            await main_game.sync(self.guild)
            self.assertIn('🕹️ Beta Testgame', self.names(b))

    async def test_most_picked_games_get_the_groups(self):
        a, b, c = self.guild.members
        with patch.object(main_game, 'MAX_GROUPS', 1):
            await main_game.choose(a, self.games['Beta'])
            await main_game.choose(b, self.games['Alpha'])
            await main_game.sync(self.guild)  # one each: the existing group stays
            self.assertIn('🕹️ Beta Testgame', self.names(a))
            self.assertFalse(await main_game.choose(c, self.games['Alpha']))  # a click replaces nothing
            self.assertIn('🕹️ Beta Testgame', self.names(a))
            await main_game.sync(self.guild)
        self.assertEqual(self.names(a), ['🥉 Bronze'])
        self.assertIn('🕹️ Alpha Testgame', self.names(b))
        self.assertIn('🕹️ Alpha Testgame', self.names(c))
        self.assertEqual(main_game.main_game(a)['name'], 'Beta Testgame')

    async def test_role_limit_creates_nothing(self):
        failed = []
        main_game._store(self.guild, 50, self.games['Alpha'])
        with patch.object(main_game, 'ROLE_LIMIT', len(self.guild.roles) + main_game.RESERVED_SLOTS):
            await main_game.sync(self.guild, failed=failed)
        self.assertEqual(self.guild.created, 0)
        self.assertIn('Cleanup Roles', failed[0])

    async def test_stale_cache_never_creates_a_second_group(self):
        self.guild.cache_lag = True
        await main_game.choose(self.guild.members[0], self.games['Alpha'])
        await main_game.choose(self.guild.members[1], self.games['Alpha'])
        self.assertEqual(self.guild.created, 1)
        self.assertIn('🕹️ Alpha Testgame', self.names(self.guild.members[1]))
        self.assertEqual(fixtures.DividerTests.order(self)[2], '🕹️ Alpha Testgame')

    async def test_sync_is_idempotent_and_survives_both_orderings(self):
        moderator = Role(20, 'Moderator', 15, perms=2)
        self.guild.roles.append(moderator)
        for target, name, value in ((role_dividers, '_team_roles', [moderator]),
                                    (progression_structure, '_anchor', moderator)):
            patcher = patch.object(target, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        await main_game.choose(self.guild.members[0], self.games['Alpha'])
        await role_dividers.ensure(self.guild, [], [])
        await role_dividers._backfills[self.guild.id]
        await main_game.sync(self.guild)
        order = fixtures.DividerTests.order(self)
        self.assertLess(order.index('Moderator'), order.index('🕹️ Alpha Testgame'))
        self.assertLess(order.index('🕹️ Alpha Testgame'), order.index(fixtures.N['rank']))
        self.assertLess(order.index(fixtures.N['rank']), order.index('🥉 Bronze'))
        calls = len(self.guild.position_calls)
        await main_game.sync(self.guild)
        ranks = [self.guild.rank, role_dividers.rank_divider(self.guild), *main_game.ordered_roles(self.guild)]
        await progression_structure.order_roles(self.guild, ranks, [], [])
        await role_dividers.ensure(self.guild, [], [])
        self.assertEqual(len(self.guild.position_calls), calls)

    async def test_removed_game_departure_and_deleted_role(self):
        member = self.guild.members[0]
        await main_game.choose(member, self.games['Alpha'])
        game_role = self.guild.get_role(500)
        before = SimpleNamespace(roles=[game_role, *member.roles])
        self.assertTrue(await main_game.game_roles_changed(before, member))
        self.assertIsNone(main_game.main_game(member))
        await main_game.choose(member, self.games['Alpha'])
        self.guild.roles.remove(game_role)  # deleted by staff: not the member's decision
        self.assertFalse(await main_game.game_roles_changed(before, member))
        self.assertEqual(main_game.choices(self.guild), {50: self.games['Alpha']})
        await main_game.departed(self.guild, 50)
        self.assertEqual(main_game.choices(self.guild), {})

    async def test_unreadable_choices_change_nothing(self):
        await main_game.choose(self.guild.members[0], self.games['Alpha'])
        db.set_setting(f'main_games:{self.guild.id}', '[broken')
        with self.assertRaises(ValueError):
            await main_game.sync(self.guild)
        self.assertIn('🕹️ Alpha Testgame', self.names(self.guild.members[0]))
        self.assertIsNone(main_game.main_game(self.guild.members[0]))

    async def test_cleanup_roles_never_offers_a_group(self):
        await main_game.choose(self.guild.members[0], self.games['Alpha'])
        self.guild.channels = []
        self.guild.get_channel = lambda _id: None
        self.assertNotIn('🕹️ Alpha Testgame', [r.name for r, _ in role_service.cleanup_candidates(self.guild)])

    async def test_picker_shows_own_games_first_and_saves_one_choice(self):
        from cogs.main_game import MainGameSession
        member = self.guild.members[0]
        member.roles.append(self.guild.get_role(502))
        for role in self.guild.roles:
            role.members = []
        view = MainGameSession(member, db.get_selector_games())
        self.assertEqual(view.children[0].label, '➕ Gamma Testgame')
        interaction = SimpleNamespace(guild=self.guild, user=member, response=SimpleNamespace(
            defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())
        await view.toggle(interaction, self.games['Gamma'])
        self.assertEqual(view.selected, {self.games['Gamma']})
        self.assertIn('Gamma Testgame', view.status_text())
        await view.toggle(interaction, self.games['Alpha'])
        self.assertEqual(view.selected, {self.games['Alpha']})
        await view.toggle(interaction, self.games['Alpha'])
        self.assertEqual(main_game.choices(self.guild), {})


if __name__ == '__main__':
    unittest.main()
