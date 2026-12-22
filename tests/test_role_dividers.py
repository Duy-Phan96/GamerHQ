import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import discord

from database import db
from services import role_dividers

N = {d.key: d.name for d in role_dividers.DIVIDERS}


class Role:
    def __init__(self, ident, name, position, perms=0, colour=0):
        self.id, self.name, self.position = ident, name, position
        self.permissions = discord.Permissions(perms)
        self.managed, self.hoist, self.mentionable = False, False, False
        self.colour = discord.Colour(colour)

    def is_default(self):
        return self.position == 0

    def __lt__(self, other):
        return self.position < other.position

    def __ge__(self, other):
        return self.position >= other.position

    def __hash__(self):
        return self.id

    def __eq__(self, other):
        return getattr(other, 'id', None) == self.id

    async def edit(self, **kw):
        for key, value in kw.items():
            setattr(self, key, value)


class Member:
    def __init__(self, guild, ident, roles=()):
        self.guild, self.id, self.bot = guild, ident, False
        self.roles = list(roles)

    async def add_roles(self, *roles, reason=None):
        self.roles.extend(roles)

    async def remove_roles(self, *roles, reason=None):
        for role in roles:
            self.roles.remove(role)


class Guild:
    def __init__(self):
        self.id = 7
        self.everyone = Role(7, '@everyone', 0)
        self.bot_role = Role(1, 'GamerHQ', 20, perms=8)
        self.staff = Role(2, 'Staff', 21, perms=8)
        self.rank = Role(3, '🥉 Bronze', 9, colour=0xCD7F32)
        self.roles = [self.everyone, self.bot_role, self.staff, self.rank]
        self.me = SimpleNamespace(top_role=self.bot_role)
        self.members = []
        self.position_calls = []

    def get_role(self, ident):
        return next((r for r in self.roles if r.id == ident), None)

    async def create_role(self, *, name, permissions, **_):
        role = Role(100 + len(self.roles), name, 1, perms=permissions.value)
        self.roles.append(role)
        return role

    async def edit_role_positions(self, *, positions, reason=None):
        self.position_calls.append(positions)
        for role, pos in positions.items():
            role.position = pos


class DividerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.guild = g = Guild()
        self.pc = Role(10, '🖥️ PC', 5)
        self.male = Role(11, '♂️ Male', 8)
        self.events = Role(12, '🏆 Community Events', 7)
        self.minecraft = Role(13, 'Minecraft', 6, colour=0x123456)
        self.unrelated = Role(14, 'Muted', 4)
        g.roles += [self.pc, self.male, self.events, self.minecraft, self.unrelated]
        db.upsert_managed_role(role_id=10, role_kind='base', role_key='pc', role_group='🖥️ Platform')
        db.upsert_managed_role(role_id=11, role_kind='base', role_key='gender-male', role_group='Gender')
        db.upsert_managed_role(role_id=12, role_kind='base', role_key='community-events',
                               role_group='🔔 Notifications')
        game = db.upsert_custom_game('Testcraft Unique', '⛏️', 'Other')
        game_id = game['id'] if isinstance(game, dict) else game
        db.set_game_role(game_id, 13)
        from services import progression_structure
        db.set_setting(progression_structure.role_key(g, progression_structure.RANKS[0]), str(g.rank.id))

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def order(self):
        return [r.name for r in sorted(self.guild.roles, key=lambda r: r.position, reverse=True)]

    async def test_ensure_creates_sorts_colours_and_is_idempotent(self):
        member = Member(self.guild, 50, [self.pc, self.minecraft, self.guild.rank])
        self.guild.members = [member]
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        await role_dividers._backfills[self.guild.id]
        self.assertEqual(failed, [])
        order = self.order()
        # Staff/bot/rank/unrelated stay above, block below in fixed order.
        self.assertEqual(order[:7], ['Staff', 'GamerHQ', N['team'], N['rank'], '🥉 Bronze', 'Muted',
                                     N['profile']])
        self.assertEqual(order[7:], ['♂️ Male', N['platform'], '🖥️ PC', N['games'],
                                     'Minecraft', N['hobbies'], N['notifications'],
                                     '🏆 Community Events', '@everyone'])
        self.assertEqual(self.pc.colour.value, 0)  # no group colours (they recoloured names)
        self.assertEqual(self.minecraft.colour.value, 0x123456)  # owner colour kept
        names = {r.name for r in member.roles}
        self.assertIn(N['platform'], names)
        self.assertIn(N['games'], names)
        self.assertNotIn(N['profile'], names)
        self.assertNotIn(N['hobbies'], names)
        self.assertIn(N['rank'], names)  # holds Bronze
        count = len(self.guild.roles)
        calls = len(self.guild.position_calls)
        await role_dividers.ensure(self.guild, [], [])
        self.assertEqual(len(self.guild.roles), count)
        self.assertEqual(len(self.guild.position_calls), calls)

    async def test_group_colour_from_first_version_is_removed(self):
        # Owner 2026-12-21 (RC46): member names turned green/purple.
        self.pc.colour = discord.Colour(0x3498DB)
        self.male.colour = discord.Colour(0x9B59B6)
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        self.assertEqual((self.pc.colour.value, self.male.colour.value), (0, 0))
        self.assertEqual(self.minecraft.colour.value, 0x123456)
        self.assertEqual(self.guild.rank.colour.value, 0xCD7F32)
        self.assertTrue(any('Removed the group colour from 2' in line for line in changed), changed)

    async def test_other_bots_roles_are_never_sent_and_keep_their_slot(self):
        # RC46 Production: Discord refused the reorder that included DISBOARD etc.
        disboard = Role(15, 'DISBOARD.org', 3)
        disboard.managed = True
        self.guild.roles.append(disboard)
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        self.assertEqual(failed, [])
        sent = self.guild.position_calls[-1]
        self.assertNotIn(disboard, sent)
        # Exactly one slot is left free for it; everything else moves around it.
        count = len(sent) + 1
        self.assertEqual(len(set(range(1, count + 1)) - set(sent.values())), 1)

    async def test_sort_refusal_names_discords_reason(self):
        async def refuse(**_):
            raise discord.HTTPException(SimpleNamespace(status=403, reason='Forbidden'),
                                        {'code': 50013, 'message': 'Missing Permissions'})
        self.guild.edit_role_positions = refuse
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        self.assertTrue(any('403/50013' in line and 'Missing Permissions' in line for line in failed), failed)

    async def test_old_divider_is_adopted_and_renamed_to_full_width(self):
        # Owner 2026-12-21 (RC48): inline "━━ … ━━" pills looked messy.
        old = Role(60, '━━ 🎮 Games ━━', 2)
        self.guild.roles.append(old)
        await role_dividers.ensure(self.guild, [], [])
        self.assertEqual(old.name, N['games'])
        self.assertTrue(old.name.endswith(role_dividers.LINE * 24))
        self.assertLessEqual(max(len(n) for n in N.values()), 100)  # Discord role name limit
        self.assertEqual(sum(r.name == N['games'] for r in self.guild.roles), 1)
        old.name = '━━ 🎮 Games ━━'
        self.assertIn('longer heading style', ' '.join(role_dividers.pending(self.guild)))

    async def test_preview_keeps_apply_active_for_colours_and_order(self):
        # Owner 2026-12-21 (RC47): all dividers existed, so Apply Template was grey.
        await role_dividers.ensure(self.guild, [], [])
        self.assertEqual(role_dividers.pending(self.guild), [])
        self.pc.colour = discord.Colour(0x3498DB)
        self.assertIn('remove the group colour from 1', ' '.join(role_dividers.pending(self.guild)))
        self.pc.colour = discord.Colour(0)
        self.pc.position, self.male.position = self.male.position, self.pc.position  # out of order
        self.assertIn('sort grouped roles', ' '.join(role_dividers.pending(self.guild)))

    async def test_member_sync_adds_and_removes(self):
        await role_dividers.ensure(self.guild, [], [])
        member = Member(self.guild, 51, [self.male])
        self.assertTrue(await role_dividers.sync_member(member))
        self.assertIn(N['profile'], [r.name for r in member.roles])
        member.roles.remove(self.male)
        self.assertTrue(await role_dividers.sync_member(member))
        self.assertEqual(member.roles, [])
        self.assertFalse(await role_dividers.sync_member(member))

    async def test_no_dividers_before_apply_template(self):
        member = Member(self.guild, 52, [self.pc])
        self.assertFalse(await role_dividers.sync_member(member))
        self.assertEqual(member.roles, [self.pc])
        self.assertEqual(len(role_dividers.pending(self.guild)), 1)


class RankAndOtherGamesTests(DividerTests):
    """Owner 2026-12-21 after RC49: "Other Games" under Games, a Rank heading over Bronze."""

    async def test_other_games_joins_games_last_and_rank_divider_heads_ranks(self):
        other = Role(15, '🎮 Other Games', 12)
        self.guild.roles.append(other)
        member = Member(self.guild, 51, [other])
        self.guild.members = [member]
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        await role_dividers._backfills[self.guild.id]
        self.assertEqual(failed, [])
        order = self.order()
        games = order.index(N['games'])
        self.assertEqual(order[games:games + 3], [N['games'], 'Minecraft', '🎮 Other Games'])
        self.assertEqual(order.index(N['rank']) + 1, order.index('🥉 Bronze'))
        self.assertEqual({r.name for r in member.roles}, {'🎮 Other Games', N['games']})

    async def test_xp_rank_ordering_keeps_the_rank_divider_on_top(self):
        from services import progression_structure
        await role_dividers.ensure(self.guild, [], [])
        divider = role_dividers.rank_divider(self.guild)
        self.assertIsNotNone(divider)
        with patch.object(progression_structure, '_anchor', return_value=self.guild.bot_role):
            wanted = progression_structure.desired_positions(self.guild, [self.guild.rank, divider])
        if wanted:
            self.assertGreater(wanted[divider], wanted[self.guild.rank])
        # And the profile sort agrees: nothing left to move.
        groups = role_dividers.grouped_roles(self.guild)
        self.assertIsNone(role_dividers.desired_positions(self.guild, groups, role_dividers.divider_roles(self.guild)))


    async def test_team_divider_heads_team_roles_without_moving_them(self):
        import json
        mod = Role(16, '⛏ Moderator', 15, perms=0x2000)  # Manage Messages
        events = Role(17, 'Event Manager', 16)
        self.guild.roles += [mod, events]
        db.set_setting(f'team_recruitment_role:{self.guild.id}:MODERATOR_APPLICATION', json.dumps({'role_id': 16}))
        db.set_setting(f'team_recruitment_role:{self.guild.id}:EVENT_MANAGER_APPLICATION',
                       json.dumps({'role_id': 17}))
        member = Member(self.guild, 52, [mod, self.guild.rank])
        self.guild.members = [member]
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        await role_dividers._backfills[self.guild.id]
        self.assertEqual(failed, [])
        order = self.order()
        self.assertEqual(order[:7], ['Staff', 'GamerHQ', N['team'], 'Event Manager', '⛏ Moderator',
                                     N['rank'], '🥉 Bronze'])
        self.assertEqual({r.name for r in member.roles} >= {N['team'], N['rank']}, True)


class RetiredLfgTests(DividerTests):
    """Owner 2026-12-21: delete the old 🔔 LFG roles without Cleanup Roles passes."""

    async def test_apply_deletes_retired_lfg_roles_and_preview_lists_them(self):
        deleted = []
        lfg = Role(30, '🔔 Testcraft LFG', 3)

        async def delete(reason=None):
            deleted.append(lfg)
            self.guild.roles.remove(lfg)
        lfg.delete = delete
        self.guild.roles.append(lfg)
        db.upsert_managed_role(role_id=30, role_kind='lfg', role_key='lfg-testcraft', role_group='LFG')
        self.assertIn('Roles: delete 1 retired LFG ping role(s)', role_dividers.pending(self.guild))
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        self.assertEqual(failed, [])
        self.assertEqual(deleted, [lfg])
        self.assertIn('[ROLES] Deleted 1 retired LFG ping role(s)', changed)
        self.assertEqual(db.get_managed_roles('lfg'), [])
        self.assertFalse(any('LFG' in n for n in role_dividers.pending(self.guild)))

    def test_apply_template_deletes_lfg_before_rank_roles(self):
        import inspect
        from services import server_templates
        src = inspect.getsource(server_templates)
        self.assertLess(src.index('remove_retired_lfg(guild'), src.index('await sync_progression('))


class EqualPositionTests(DividerTests):
    async def test_never_sends_a_position_at_or_above_gamerhq(self):
        # Staging 2026-12-22: fresh roles shared positions; the sort was refused (50013).
        g = self.guild
        g.bot_role.position, g.staff.position = 6, 7
        for role in (g.rank, self.pc, self.male, self.events, self.minecraft, self.unrelated):
            role.position = 3
        await role_dividers.ensure(self.guild, [], [])
        self.assertTrue(self.guild.position_calls)
        for call in self.guild.position_calls:
            self.assertTrue(all(1 <= pos < self.guild.bot_role.position for pos in call.values()), call)


class StaleCacheGuild(Guild):
    """Like discord.py: create_role does not touch the cache; Discord puts the
    new role at position 1 and shifts every other role up by one."""

    def __init__(self):
        super().__init__()
        self.created = []

    async def create_role(self, *, name, permissions, **_):
        for role in self.roles + self.created:
            if not role.is_default():
                role.server_position = getattr(role, 'server_position', role.position) + 1
        role = Role(100 + len(self.roles) + len(self.created), name, 1, perms=permissions.value)
        role.server_position = 1
        self.created.append(role)
        return role

    async def fetch_roles(self):
        fresh = []
        for role in self.roles + self.created:
            copy = Role(role.id, role.name, getattr(role, 'server_position', role.position),
                        perms=role.permissions.value, colour=role.colour.value)
            copy.managed = role.managed
            fresh.append(copy)
        return fresh

    async def edit_role_positions(self, *, positions, reason=None):
        self.position_calls.append(positions)
        known = {r.id: r for r in self.roles + self.created}
        for role, pos in positions.items():
            known[role.id].position = known[role.id].server_position = pos


class FirstApplySortsTests(unittest.IsolatedAsyncioTestCase):
    """Owner 2026-12-21: after new dividers the roles were only sorted on the 2nd Apply."""

    def tearDown(self):
        DividerTests.tearDown(self)

    def setUp(self):
        DividerTests.setUp(self)
        old = self.guild
        self.guild = StaleCacheGuild()
        self.guild.roles = old.roles
        self.guild.rank = old.rank
        self.guild.bot_role, self.guild.staff = old.bot_role, old.staff
        self.guild.me = old.me

    async def test_first_apply_places_new_dividers(self):
        await role_dividers.ensure(self.guild, [], [])
        self.assertEqual(len(self.guild.position_calls), 1)
        sent = {r.id for r in self.guild.position_calls[0]}
        self.assertTrue({r.id for r in self.guild.created} <= sent)  # dividers are part of the sort
        everyone = self.guild.roles + self.guild.created
        order = [r.name for r in sorted(everyone, key=lambda r: r.position, reverse=True)]
        self.assertEqual(order[order.index(N['platform']):order.index(N['platform']) + 2], [N['platform'], '🖥️ PC'])
        self.assertEqual(order[order.index(N['games']):order.index(N['games']) + 2], [N['games'], 'Minecraft'])


class DividerRoleLimitTests(DividerTests):
    """Owner 2026-12-21 (RC46): a full server showed only "check Manage Roles"."""

    async def test_full_server_names_the_role_limit_and_creates_nothing(self):
        self.guild.roles += [Role(1000 + i, f'Filler {i}', 0) for i in range(250 - len(self.guild.roles))]
        before = len(self.guild.roles)
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        self.assertEqual(len(self.guild.roles), before)
        self.assertTrue(any('role limit (250)' in line and 'Cleanup Roles' in line for line in failed), failed)
        self.assertFalse(any('Manage Roles' in line for line in failed), failed)

    async def test_discord_limit_error_is_reported_once(self):
        async def refuse(**_):
            import discord
            response = SimpleNamespace(status=400, reason='Bad Request')
            raise discord.HTTPException(response, {'code': 30005, 'message': 'Maximum number of guild roles reached'})

        self.guild.create_role = refuse
        changed, failed = [], []
        await role_dividers.ensure(self.guild, changed, failed)
        notes = [line for line in failed if 'role limit' in line]
        self.assertEqual(len(notes), 1, failed)
        self.assertIn('7 profile divider', notes[0])
