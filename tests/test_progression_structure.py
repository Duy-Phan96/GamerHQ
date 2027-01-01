from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import progression_board as board, progression_structure as structure


class Role:
    def __init__(self, ident, name, position, *, perms=0, default=False):
        self.id, self.name, self.position = ident, name, position
        self.permissions = discord.Permissions(perms)
        self.managed, self._default, self.hoist = False, default, False
        self.colour = discord.Colour.default()

    async def edit(self, **changes):
        for name, value in changes.items():
            if name != 'reason':
                setattr(self, name, value)

    def is_default(self):
        return self._default

    def __lt__(self, other):
        return self.position < other.position


class Guild:
    def __init__(self):
        self.id = 1
        self.owner_id = 7
        self.everyone = Role(1, '@everyone', 0, default=True)
        self.member_role = Role(2, 'Valorant', 1)
        self.bot_role = Role(3, 'GamerHQ', 2, perms=8)
        self.roles = [self.everyone, self.member_role, self.bot_role]
        self.me = SimpleNamespace(id=99, top_role=self.bot_role,
                                  guild_permissions=SimpleNamespace(manage_roles=True))
        self.channels, self.text_channels, self.categories = [], [], []
        self.default_role = self.everyone
        self.next_id = 100
        self.edit_role_positions = AsyncMock(side_effect=self._positions)

    def get_role(self, ident):
        return next((r for r in self.roles if r.id == ident), None)

    def get_channel(self, ident):
        return next((c for c in self.channels if c.id == ident), None)

    async def create_role(self, *, name, permissions, hoist=False, colour=None, **_):
        self.next_id += 1
        role = Role(self.next_id, name, 1, perms=permissions.value)
        role.hoist = hoist
        role.colour = colour or discord.Colour.default()
        for other in self.roles:
            if other.position >= 1 and not other.is_default():
                other.position += 1
        self.roles.append(role)
        return role

    async def _positions(self, *, positions, reason=None):
        for role, position in positions.items():
            role.position = position
        ordered = sorted(self.roles, key=lambda r: (r.position, r.id))
        for index, role in enumerate(ordered):
            role.position = index


def config(rewards=(), revision=3):
    return {'revision': revision, 'rewards': list(rewards), 'leaderboard': {'enabled': False},
            'xpSources': {'voice': {'enabled': True, 'xp': 5, 'windowMinutes': 10, 'dailyCap': 180},
                          'chat': {'enabled': True, 'xp': 3},
                          'dailies': {'enabled': True, 'xp': 10, 'dailyCap': 100}},
            'achievements': [
                {'id': 'first-game', 'name': 'First Game', 'emoji': '🎮', 'description': 'Add your first game.',
                 'xp': 25, 'enabled': True, 'condition': {'type': 'external_signal', 'signal': 'first_game_added'}},
                {'id': 'test-secret', 'name': 'Test Secret', 'emoji': '🕯️', 'description': 'Secret.', 'xp': 0,
                 'enabled': True, 'collectionKind': 'hidden'}]}


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 't.db')
        self.patch.start()
        db.init_db()
        self.guild = Guild()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()


class RoleTests(Base):
    async def test_creates_all_cosmetic_roles_once_and_orders_them_above_members(self):
        changed, failed = [], []
        roles = await structure.ensure_roles(self.guild, changed, failed)
        self.assertEqual(failed, [])
        self.assertEqual(list(roles), [rank.key for rank in structure.RANKS])
        self.assertTrue(all(role.permissions.value == 0 for role in roles.values()))
        ladder = sorted(roles.values(), key=lambda r: r.position)
        self.assertEqual([r.name for r in ladder], [rank.label for rank in structure.RANKS])
        self.assertGreater(ladder[0].position, self.guild.member_role.position)
        self.assertLess(ladder[-1].position, self.guild.bot_role.position)
        count = len(self.guild.roles)
        again_changed = []
        again = await structure.ensure_roles(self.guild, again_changed, [])
        self.assertEqual(len(self.guild.roles), count)
        self.assertEqual({k: r.id for k, r in again.items()}, {k: r.id for k, r in roles.items()})
        self.assertEqual(again_changed, [])

    async def test_existing_rank_role_is_shown_as_its_own_member_list_group(self):
        existing = Role(50, 'Bronze', 1)
        self.guild.roles.append(existing)
        roles = await structure.ensure_roles(self.guild, [], [])
        self.assertIs(roles['bronze'], existing)
        self.assertTrue(existing.hoist)
        self.assertEqual(existing.colour.value, 0xCD7F32)
        self.assertEqual(roles['gold'].colour.value, 0xF1C40F)

    async def test_owner_chosen_rank_colour_is_kept(self):
        existing = Role(50, 'Bronze', 1)
        existing.colour = discord.Colour(0x123456)
        self.guild.roles.append(existing)
        await structure.ensure_roles(self.guild, [], [])
        self.assertEqual(existing.colour.value, 0x123456)

    async def test_adopts_existing_same_name_role_and_refuses_permissioned_one(self):
        existing = Role(50, 'Bronze', 1)
        bad = Role(51, 'Silver', 1, perms=8)
        self.guild.roles += [existing, bad]
        failed = []
        roles = await structure.ensure_roles(self.guild, [], failed)
        self.assertIs(roles['bronze'], existing)
        self.assertNotIn('silver', roles)
        self.assertTrue(any('Silver' in note for note in failed))


class StepTests(Base):
    """Owner 2026-12-22: Bronze IV … Diamond I as real roles, after the role cleanup."""

    def add(self, role):
        """Like Discord: a new role sits at the bottom and positions stay contiguous."""
        for other in self.guild.roles:
            if not other.is_default():
                other.position += 1
        self.guild.roles.append(role)

    def old_server(self, *, interim=False):
        """The eight ranks; ``interim`` = Staging 2026-12-22 with ranks renamed to step IV."""
        old = {}
        for rank in structure.BASE_RANKS:
            name = rank.interim_label() if interim and rank.level < 50 else rank.label
            role = Role(self.guild.next_id + 1, name, 1)
            role.hoist, role.colour = True, discord.Colour(rank.colour)
            self.guild.next_id += 1
            self.add(role)
            db.set_setting(structure.role_key(self.guild, rank), role.id)
            old[rank.key] = role
        return old

    async def test_member_list_shows_ranks_and_profile_gets_steps(self):
        old = self.old_server()
        before = len(self.guild.roles)
        failed = []
        roles = await structure.ensure_roles(self.guild, [], failed)
        self.assertEqual(failed, [])
        self.assertEqual(len(self.guild.roles), before + 20)
        self.assertIs(roles['bronze'], old['bronze'])
        self.assertEqual((roles['bronze'].name, roles['bronze-iv'].name), ('🥉 Bronze', '🥉 Bronze IV'))
        hoisted = [role.name for role in roles.values() if role.hoist]
        self.assertEqual(hoisted, [rank.label for rank in structure.BASE_RANKS])
        ladder = sorted(roles.values(), key=lambda role: role.position)
        self.assertEqual([role.name for role in ladder], [rank.label for rank in structure.RANKS])

    async def test_staging_interim_names_and_groups_are_corrected(self):
        old = self.old_server(interim=True)
        third = Role(700, '🥉 Bronze III', 1)
        third.hoist, third.colour = True, discord.Colour(0xCD7F32)
        self.add(third)
        db.set_setting(f'progression_rank_role:{self.guild.id}:bronze-iii', 700)
        with patch.object(structure, 'find_channel', return_value=SimpleNamespace(category_id=None, category=None)), \
                patch.object(structure, '_home', return_value=None):
            notes = structure.follow_up(self.guild)
        self.assertTrue(any('Bronze, ' in note or 'Bronze III' in note for note in notes), notes)
        roles = await structure.ensure_roles(self.guild, [], [])
        self.assertIs(roles['bronze'], old['bronze'])
        self.assertEqual(roles['bronze'].name, '🥉 Bronze')
        self.assertIsNot(roles['bronze-iv'], old['bronze'])
        self.assertIs(roles['bronze-iii'], third)
        self.assertFalse(third.hoist)
        self.assertEqual(len({role.id for role in roles.values()}), 28)
        changed = []
        await structure.ensure_roles(self.guild, changed, [])
        self.assertEqual(changed, [])

    async def test_no_step_before_enough_old_roles_are_deleted(self):
        old = self.old_server()
        fill = structure.ROLE_LIMIT - len(self.guild.roles) - 19  # one slot short
        for index in range(fill):
            self.add(Role(5000 + index, f'Old {index}', 1))
        count, failed = len(self.guild.roles), []
        roles = await structure.ensure_roles(self.guild, [], failed)
        self.assertEqual(len(self.guild.roles), count)
        self.assertEqual(set(roles), set(old))
        self.assertEqual(roles['bronze'].name, '🥉 Bronze')
        self.assertTrue(any('Cleanup Roles' in line and '1 more free' in line for line in failed), failed)
        rewards, _ = structure.planned_rewards(config(), roles)
        self.assertEqual([r['name'] for r in rewards], [rank.name for rank in structure.BASE_RANKS])
        self.assertEqual(structure.rank_role_status(self.guild)[0], 'PASS')
        self.guild.roles.pop()
        roles = await structure.ensure_roles(self.guild, [], [])
        self.assertEqual(len(roles), len(structure.RANKS))
        self.assertEqual(len(self.guild.roles), structure.ROLE_LIMIT)

    async def test_roles_deleted_in_the_same_apply_free_slots_at_once(self):
        self.old_server()
        for index in range(structure.ROLE_LIMIT - len(self.guild.roles)):
            self.add(Role(5000 + index, f'Old {index}', 1))
        fresh = [role for role in self.guild.roles if role.id < 5000 or role.id >= 5020]
        self.guild.fetch_roles = AsyncMock(return_value=fresh)
        failed = []
        roles = await structure.ensure_roles(self.guild, [], failed)
        self.assertEqual((len(roles), failed), (len(structure.RANKS), []))

    async def test_shared_positions_never_reach_the_bot_role(self):
        """Staging 2026-12-22: new roles share position 1, so more roles than numbers
        exist below the bot; Discord refused the sort with 50013."""
        roles = self.guild.roles = [self.guild.everyone, self.guild.bot_role]
        self.guild.bot_role.position = 12
        roles += [Role(500 + i, f'Game {i}', 11 - i) for i in range(11)]
        ranks = []
        for index, rank in enumerate(structure.RANKS):
            ranks.append(Role(900 + index, rank.label, 1))
        roles += ranks
        wanted = structure.desired_positions(self.guild, ranks)
        self.assertLess(max(wanted.values()), 12)
        self.assertGreaterEqual(min(wanted.values()), 1)
        self.assertEqual(wanted[ranks[-1]], 11)
        self.assertEqual([wanted[r] for r in ranks[-11:]], list(range(1, 12)))

    async def test_sort_with_shared_positions_is_stable_afterwards(self):
        self.guild.bot_role.position = 40
        self.guild.roles += [Role(500 + i, f'Game {i}', 39 - i) for i in range(38)]
        ranks = [Role(900 + i, rank.label, 1) for i, rank in enumerate(structure.RANKS)]
        self.guild.roles += ranks
        for role, position in structure.desired_positions(self.guild, ranks).items():
            role.position = position
        self.assertEqual(sorted(ranks, key=lambda r: r.position), ranks)
        self.assertEqual(max(r.position for r in ranks), 39)
        self.assertIsNone(structure.desired_positions(self.guild, ranks))

    async def test_owner_renamed_rank_role_keeps_its_name(self):
        old = self.old_server()
        old['gold'].name = 'Goldjunge'
        roles = await structure.ensure_roles(self.guild, [], [])
        self.assertEqual(roles['gold'].name, 'Goldjunge')

    async def test_roles_of_other_bots_are_never_sent_when_sorting(self):
        self.old_server()
        other_bot = Role(4000, 'MEE6', 1)
        other_bot.managed = True
        self.add(other_bot)
        await structure.ensure_roles(self.guild, [], [])
        sent = self.guild.edit_role_positions.await_args.kwargs['positions']
        self.assertNotIn(4000, {role.id for role in sent})

    def test_rank_levels_rise_and_owner_levels_stay(self):
        levels = [rank.level for rank in structure.RANKS if rank.step]
        self.assertEqual(levels, sorted(set(levels)))
        self.assertEqual([rank.level for rank in structure.BASE_RANKS], [1, 5, 10, 20, 35, 50, 75, 100])
        self.assertEqual(len({rank.reward_id for rank in structure.RANKS}), 28)


class HealthTests(Base):
    async def test_rank_role_status_is_read_only(self):
        self.assertEqual(structure.rank_role_status(self.guild)[0], 'INFO')
        roles = await structure.ensure_roles(self.guild, [], [])
        count = len(self.guild.roles)
        self.assertEqual(structure.rank_role_status(self.guild)[0], 'PASS')
        roles['gold'].permissions = discord.Permissions(8)
        state, detail = structure.rank_role_status(self.guild)
        self.assertEqual(state, 'REPAIRABLE')
        self.assertIn('Gold', detail)
        self.assertEqual(len(self.guild.roles), count)


class TemplatePathTests(Base):
    async def test_template_path_never_creates_channel_or_roles_without_the_channel(self):
        self.guild.text_channels = []
        changed, failed = [], []
        await structure.sync(self.guild, None, changed, failed, create_channel=False)
        self.assertEqual((changed, failed), ([], []))
        self.assertEqual(len(self.guild.roles), 3)


class PlacementTests(Base):
    """Staging 2026-12-17: an older COMMUNITY copy must move to START HERE, and
    Server Structure must offer Apply Template while that is still open."""

    def _layout(self):
        class Channel(SimpleNamespace):
            async def edit(self, **changes):
                self.edits.append(changes)
                if 'category' in changes:
                    self.category, self.category_id = changes['category'], changes['category'].id
        start = SimpleNamespace(id=10, name='👋 START HERE', text_channels=[])
        community = SimpleNamespace(id=11, name='💬 COMMUNITY', text_channels=[])
        guide = Channel(id=20, name='📖・guide', category=start, category_id=10, position=3, edits=[])
        start.text_channels.append(guide)
        xp = Channel(id=21, name='🏆・xp-progression', category=community, category_id=11, position=7,
                     edits=[], overwrites_for=lambda _target: discord.PermissionOverwrite())
        self.guild.categories = [start, community]
        self.guild.text_channels = [guide, xp]
        self.guild.channels = [start, community, guide, xp]
        return start, xp

    async def test_follow_up_lists_move_and_ensure_channel_moves_after_guide(self):
        start, xp = self._layout()
        with patch('services.onboarding_service.set_read_only', AsyncMock()):
            notes = structure.follow_up(self.guild)
            self.assertTrue(any('START HERE' in note for note in notes), notes)
            self.assertTrue(any('create rank roles' in note for note in notes), notes)
            changed = []
            channel = await structure.ensure_channel(self.guild, changed, create=False)
        self.assertIs(channel, xp)
        self.assertEqual(xp.category_id, start.id)
        self.assertEqual(xp.edits[0]['position'], 4)
        self.assertFalse(xp.edits[0]['sync_permissions'])
        self.assertIn('[XP] Moved #xp-progression to 👋 START HERE', changed)
        await structure.ensure_roles(self.guild, [], [])
        self.assertEqual(structure.follow_up(self.guild), [])

    def test_follow_up_is_empty_without_the_channel(self):
        self.assertEqual(structure.follow_up(self.guild), [])


class RewardTests(unittest.TestCase):
    roles = {rank.key: SimpleNamespace(id=200 + i) for i, rank in enumerate(structure.RANKS)}

    def test_adds_missing_rank_rewards_and_keeps_unrelated_ones(self):
        other = {'id': 'vip', 'enabled': True, 'trigger': {'type': 'xp', 'xp': 5}, 'grants': [{'type': 'badge', 'badgeId': 'x'}]}
        rewards, notes = structure.planned_rewards(config([other]), self.roles)
        self.assertEqual(notes, [])
        self.assertEqual(rewards[0], other)
        bronze = next(r for r in rewards if r['id'] == 'rank-bronze')
        self.assertEqual((bronze['trigger'], bronze['grants'], bronze['enabled']),
                         ({'type': 'level', 'level': 1}, [{'type': 'role', 'roleId': self.roles['bronze'].id}], True))
        self.assertEqual(len(rewards), 29)
        again, _ = structure.planned_rewards(dict(config(), rewards=rewards), self.roles)
        self.assertEqual(again, rewards)

    def test_owner_disabled_rank_and_foreign_role_use_are_respected(self):
        off = {'id': 'rank-gold', 'name': 'Gold', 'enabled': False, 'trigger': {'type': 'level', 'level': 10},
               'grants': [{'type': 'role', 'roleId': 1}]}
        foreign = {'id': 'mine', 'enabled': True, 'trigger': {'type': 'level', 'level': 3},
                   'grants': [{'type': 'role', 'roleId': self.roles['silver'].id}]}
        rewards, notes = structure.planned_rewards(config([off, foreign]), self.roles)
        self.assertIn(off, rewards)
        self.assertFalse(any(r['id'] == 'rank-silver' for r in rewards))
        self.assertTrue(notes and 'Silver' in notes[0])


class SyncRewardTests(Base):
    def runtime(self, cfg, enabled=True):
        async def call(**kw):
            if kw['contract_id'] == structure.UPDATE_CONFIG_API:
                return {'config': kw['payload']['config']}
            return {'config': cfg}
        return SimpleNamespace(status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=enabled)),
                               call_management=AsyncMock(side_effect=call))

    async def test_writes_config_once_with_expected_revision(self):
        roles = {'bronze': SimpleNamespace(id=300)}
        rt = self.runtime(config())
        changed = []
        await structure.ensure_rewards(rt, self.guild, roles, changed, [])
        update = rt.call_management.await_args_list[-1].kwargs
        self.assertEqual((update['contract_id'], update['payload']['expectedRevision']), (structure.UPDATE_CONFIG_API, 3))
        done = self.runtime(update['payload']['config'])
        await structure.ensure_rewards(done, self.guild, roles, [], [])
        self.assertEqual(done.call_management.await_count, 1)

    async def test_disabled_progression_is_reported_without_writes(self):
        rt, failed = self.runtime(config(), enabled=False), []
        self.assertIsNone(await structure.ensure_rewards(rt, self.guild, {'bronze': SimpleNamespace(id=1)}, [], failed))
        rt.call_management.assert_not_awaited()
        self.assertTrue(failed)

    async def test_rank_diagnosis_names_the_missing_link(self):
        text = await structure.rank_diagnosis(self.runtime(config()), self.guild)
        self.assertIn('Bronze IV: no role', text)
        await structure.ensure_roles(self.guild, [], [])
        text = await structure.rank_diagnosis(self.runtime(config()), self.guild)
        self.assertIn('Bronze IV: no reward rank-bronze', text)
        self.assertNotIn('no role', text)
        self.assertIn('not enabled', await structure.rank_diagnosis(self.runtime(config(), enabled=False), self.guild))

    async def test_follow_up_config_lists_unlinked_ranks_read_only(self):
        await structure.ensure_roles(self.guild, [], [])
        rt = self.runtime(config())
        notes = await structure.follow_up_config(rt, self.guild)
        self.assertTrue(any('link rank roles' in note for note in notes), notes)
        self.assertTrue(all(call.kwargs['contract_id'] != structure.UPDATE_CONFIG_API
                            for call in rt.call_management.await_args_list))
        changed = []
        roles = {rank.key: structure.find_role(self.guild, rank) for rank in structure.RANKS}
        applied = await structure.ensure_rewards(rt, self.guild, roles, changed, [])
        applied = await structure.ensure_minigame_achievements(rt, self.guild, applied, changed)
        self.assertEqual(await structure.follow_up_config(self.runtime(applied), self.guild), [])
        self.assertEqual(await structure.follow_up_config(self.runtime(config(), enabled=False), self.guild), [])


class TextTests(unittest.TestCase):
    def test_explainer_lists_real_sources_ranks_and_visible_achievements_only(self):
        cfg = config([{'id': 'rank-bronze', 'name': 'Bronze', 'enabled': True, 'trigger': {'type': 'level', 'level': 1},
                       'grants': [{'type': 'role', 'roleId': 5}]}])
        text = structure.info_text(cfg)
        self.assertTrue(text.startswith(structure.INFO_HEADER))
        self.assertIn('5 XP per 10 active minutes', text)
        self.assertIn('3 XP at most every 10 minutes', text)
        self.assertIn('Unlocking achievements', text)
        self.assertNotIn('First game:', text)
        self.assertIn('**1 achievement**', text)
        listing = "".join(structure.achievement_messages(cfg))
        self.assertIn('**First Game**', listing)
        self.assertIn('plus **1 hidden** to discover', listing)
        self.assertNotIn('Test Secret', listing)
        self.assertIn('**Bronze** · Level 1', text)
        self.assertIn('Say Thanks', text)
        self.assertNotIn('Test Secret', text)
        self.assertLessEqual(len(text), 2000)

    def test_repeatable_boost_is_promised_for_every_boost(self):
        cfg = config()
        cfg['achievements'].append({'id': 'server-booster', 'name': 'Server Booster', 'xp': 250, 'enabled': True,
                                    'repeatable': True, 'condition': {'type': 'external_signal',
                                    'provider': 'discord', 'signal': 'server_boosted'}})
        self.assertIn('+250 XP for every boost', structure.info_text(cfg))

    def test_all_achievements_listed_grouped_within_limit(self):
        cfg = config()
        cfg['achievements'] += [
            {'id': 'voice-rookie', 'name': 'Voice Rookie', 'emoji': '🎙️', 'description': 'Voice.', 'xp': 100,
             'enabled': True, 'condition': {'type': 'metric_at_least', 'metric': 'voiceMinutes', 'threshold': 300}},
            {'id': 'party-starter', 'name': 'Party Starter', 'emoji': '🎉', 'description': 'Host.', 'xp': 50,
             'enabled': True, 'collectionCategory': 'events', 'condition': {}},
            {'id': 'gamerhq-legend', 'name': 'GamerHQ Legend', 'emoji': '🏅', 'description': 'All.', 'xp': 1000,
             'enabled': True, 'collectionKind': 'special', 'condition': {'type': 'collection_complete'}}]
        listing = "".join(structure.achievement_messages(cfg))
        self.assertTrue(listing.startswith(structure.ACHIEVEMENTS_HEADER))
        self.assertLess(listing.index('## 📅 Events'), listing.index('Party Starter'))
        self.assertLess(listing.index('## 🎧 Voice'), listing.index('Voice Rookie'))
        self.assertIn('+1,000 XP', listing)
        self.assertIn('GamerHQ Legend', structure.hidden_note(cfg))
        visible = len(structure.visible_achievements(cfg))
        cfg['achievements'] += [
            {'id': f'secret-{i}', 'name': f'Secret {i}', 'description': 'Hint.', 'xp': 25, 'enabled': i < 2,
             'collectionKind': 'hidden', 'condition': {}} for i in range(3)]
        listing = "".join(structure.achievement_messages(cfg))
        self.assertIn(f'**{visible} achievements** to unlock, plus **3 hidden** to discover.', listing)
        self.assertNotIn('Secret', listing)
        self.assertNotIn('Hint.', listing)
        self.assertNotIn('for the honor', listing)
        thanks = {'id': 'thank-you', 'name': 'Thank You', 'description': 'Thanks.', 'xp': 0, 'enabled': True,
                  'collectionCategory': 'appreciation', 'condition': {'metric': 'thanksReceived'}}
        cfg['achievements'].append(thanks)
        listing = "".join(structure.achievement_messages(cfg))
        self.assertLess(listing.index('## 💌 Say Thanks · for the honor, no XP\n'), listing.index('Thank You'))
        thanks['xp'] = 50
        self.assertIn('## 💌 Say Thanks\n', "".join(structure.achievement_messages(cfg)))
        many = config()
        many['achievements'] = [{'id': f'a{i}', 'name': 'N' * 60, 'description': 'D' * 90, 'xp': 10,
                                 'enabled': True} for i in range(40)]
        self.assertLessEqual(len(structure.achievement_messages(many)[0]), 2000)
        self.assertEqual(structure.achievement_messages({'achievements': []}), [])
        two = config()
        two['achievements'] = [{'id': f'{group}{i}', 'name': f'{group} {i} ' + 'N' * 40, 'description': 'D' * 90,
                                'xp': 10, 'enabled': True, 'collectionCategory': group}
                               for group in ('general', 'community', 'appreciation') for i in range(5)]
        first, second = structure.achievement_messages(two)
        self.assertTrue(second.startswith(structure.MORE_ACHIEVEMENTS_HEADER))
        self.assertTrue(all(len(text) <= 2000 for text in (first, second)))
        self.assertEqual((first + second).count('N**: '), 15)  # No line is lost.
        self.assertEqual((structure.hidden_note(two) in first, structure.hidden_note(two) in second), (False, True))


class PolicyTests(unittest.TestCase):
    def test_untouched_defaults_get_owner_policy_once(self):
        cfg = config()
        cfg['xpSources']['chat'] = {'enabled': True, 'xp': 3, 'cooldownMinutes': 5, 'dailyCap': 120}
        cfg['achievements'].append({'id': 'server-booster', 'repeatable': False})
        sources, achievements, notes = structure.planned_policy(cfg)
        self.assertEqual(sources['chat'], {'enabled': True, 'xp': 3, 'cooldownMinutes': 10,
                                           'dailyCap': board.NO_DAILY_LIMIT})
        self.assertEqual(sources['voice']['dailyCap'], board.NO_DAILY_LIMIT)
        self.assertTrue(achievements[-1]['repeatable'])
        self.assertEqual(sources['dailies']['dailyCap'], 100)
        self.assertEqual(sources['minigames']['xp'], 1)
        self.assertEqual(len(notes), 5)
        self.assertEqual(cfg['xpSources']['chat']['xp'], 3)
        again = dict(cfg, xpSources=sources, achievements=achievements)
        self.assertEqual(structure.planned_policy(again)[2], [])

    def test_dropped_event_voice_source_is_removed_once(self):
        cfg = config()
        clean = structure.planned_policy(cfg)[0]
        cfg['xpSources'] = dict(clean, eventVoice={'enabled': True, 'xp': 5, 'dailyCap': board.NO_DAILY_LIMIT})
        sources, _, notes = structure.planned_policy(cfg)
        self.assertEqual(sources, clean)
        self.assertEqual(notes, ['[XP] Removed the extra XP for time in the event voice'])
        self.assertEqual(structure.planned_policy(dict(cfg, xpSources=sources))[2], [])

    def test_event_values_with_a_limit_of_one_award_are_corrected(self):
        """Live finding 2026-12-24: the Skill had filled a missing limit with the XP of one award."""
        cfg = config()
        cfg['xpSources'] = {'lfgParticipation': {'enabled': True, 'xp': 25, 'dailyCap': 25},
                            'eventHost': {'enabled': True, 'xp': 40, 'dailyCap': 40},
                            'communityEvent': {'enabled': True, 'xp': 50, 'dailyCap': 50},
                            'dailies': {'enabled': True, 'xp': 10, 'dailyCap': 100}}
        sources, achievements, _ = structure.planned_policy(cfg)
        self.assertEqual([sources[key]['xp'] for key in ('lfgParticipation', 'eventHost')], [50, 50])
        after = dict(cfg, xpSources=sources, achievements=achievements)
        self.assertEqual(structure.planned_policy(after)[2], [])
        self.assertNotIn('/day', structure.info_text(after))
        self.assertNotIn('official', structure.info_text(after))

    def test_balanced_values_lose_only_their_limit_and_owner_limits_stay(self):
        cfg = config()
        cfg['xpSources'] = {'lfgParticipation': {'enabled': True, 'xp': 60, 'dailyCap': 80},
                            'eventHost': {'enabled': True, 'xp': 50, 'dailyCap': 500},
                            'dailies': {'enabled': True, 'xp': 10, 'dailyCap': 100}}
        sources = structure.planned_policy(cfg)[0]
        self.assertEqual([(sources[key]['xp'], board.daily_limit(sources[key])) for key in
                          ('lfgParticipation', 'eventHost')], [(60, None), (50, 500)])

    def test_every_event_gives_the_same_once_the_limits_are_gone(self):
        cfg = config()
        cfg['xpSources'] = {'lfgParticipation': {'enabled': True, 'xp': 40, 'dailyCap': board.NO_DAILY_LIMIT},
                            'communityEvent': {'enabled': True, 'xp': 75, 'dailyCap': board.NO_DAILY_LIMIT},
                            'dailies': {'enabled': True, 'xp': 10, 'dailyCap': 100}}
        sources, _, notes = structure.planned_policy(cfg)
        self.assertEqual(sources['lfgParticipation']['xp'], 50)
        self.assertEqual(notes, ['[XP] Balanced lfgParticipation: 50 XP', '[XP] Minigames on: XP for beaten monsters'])
        self.assertEqual(structure.planned_policy(dict(cfg, xpSources=sources))[2], [])

    def test_default_boost_xp_becomes_2500_once(self):
        cfg = config()
        cfg['achievements'].append({'id': 'server-booster', 'xp': 250, 'repeatable': True})
        sources, achievements, notes = structure.planned_policy(cfg)
        self.assertEqual(achievements[-1]['xp'], 2500)
        self.assertTrue(any('2,500 XP' in note for note in notes))
        self.assertEqual(structure.planned_policy(dict(cfg, xpSources=sources, achievements=achievements))[2], [])
        tuned = config()
        tuned['achievements'].append({'id': 'server-booster', 'xp': 500, 'repeatable': True})
        self.assertEqual(structure.planned_policy(tuned)[1][-1]['xp'], 500)

    def test_curve_and_thanks_are_balanced_once_and_owner_values_kept(self):
        cfg = dict(config(), levelCurve=dict(structure.OLD_CURVE),
                   appreciationXp={'enabled': True, 'epoch': 5, 'xp': 5, 'dailyCap': 100})
        updates, notes = structure.planned_balance(cfg)
        self.assertEqual(updates['levelCurve'], dict(structure.NEW_CURVE, unlimited=True))
        self.assertEqual(updates['appreciationXp'], {'enabled': True, 'epoch': 5, 'xp': 5,
                                                      'dailyCap': board.NO_DAILY_LIMIT})
        self.assertEqual(len(notes), 3)
        self.assertEqual(structure.planned_balance(dict(cfg, **updates)), ({}, []))
        own = dict(cfg, levelCurve={'base': 50, 'linear': 20, 'quadratic': 2, 'maxLevel': 80},
                   appreciationXp={'enabled': True, 'epoch': 5, 'xp': 10, 'dailyCap': 60})
        self.assertEqual(structure.planned_balance(own), ({}, []))
        self.assertEqual(structure.planned_balance({}), ({}, []))

    def test_shipped_level_cap_is_lifted_once_and_an_owner_cap_is_kept(self):
        live = {'levelCurve': dict(structure.NEW_CURVE)}
        updates, notes = structure.planned_balance(live)
        self.assertEqual(updates, {'levelCurve': dict(structure.NEW_CURVE, unlimited=True)})
        self.assertEqual(len(notes), 1)
        self.assertEqual(structure.planned_balance(updates), ({}, []))
        for own in ({'unlimited': False}, {'maxLevel': 250}):
            self.assertEqual(structure.planned_balance({'levelCurve': dict(structure.NEW_CURVE, **own)}), ({}, []))

    def test_guide_names_the_level_range_that_is_configured(self):
        for curve, expected in (({'maxLevel': 100}, ' (1–100), your'), ({'maxLevel': 80, 'unlimited': False}, ' (1–80), your'),
                                ({'maxLevel': 100, 'unlimited': True}, ', your')):
            self.assertIn(f'**level**{expected}', structure.info_text(dict(config(), levelCurve=curve)))

    def test_new_curve_never_costs_a_level(self):
        def total(level, curve):
            return sum(curve['base'] + curve['linear'] * n + curve['quadratic'] * n * n for n in range(1, level))
        for level in range(1, 101):
            self.assertLessEqual(total(level, structure.NEW_CURVE), total(level, structure.OLD_CURVE), level)
        self.assertEqual((total(2, structure.NEW_CURVE), total(100, structure.NEW_CURVE)), (100, 131175))

    def test_owner_tuned_chat_is_kept(self):
        cfg = config()
        cfg['xpSources']['chat'] = {'enabled': True, 'xp': 5, 'cooldownMinutes': 5, 'dailyCap': 120}
        self.assertEqual(structure.planned_policy(cfg)[0]['chat']['xp'], 5)

    def test_long_achievement_lists_are_trimmed_to_fit(self):
        cfg = config()
        cfg['achievements'] = [{'id': f'a{i}', 'name': 'N' * 60, 'description': 'D' * 90, 'xp': 10,
                                'enabled': True, 'emoji': '🏅'} for i in range(40)]
        text = structure.info_text(cfg)
        self.assertLessEqual(len(text), 2000)
        self.assertIn('## 📈 Your progress', text)


if __name__ == '__main__':
    unittest.main()


class TeamHoistTests(unittest.IsolatedAsyncioTestCase):
    async def test_staff_and_moderator_become_own_groups_only_below_bot(self):
        from services import bot_group_service as groups, staff_access, team_recruitment_roles as team
        bot_role = Role(3, 'GamerHQ', 10)
        staff, moderator, above = Role(4, 'Staff', 5), Role(5, 'Moderator', 4), Role(6, 'Owner', 20)
        above.hoist = False
        guild = SimpleNamespace(me=SimpleNamespace(top_role=bot_role),
                                get_role=lambda ident: {5: moderator}.get(ident))
        with (patch.object(staff_access, 'mapped_role', return_value=staff),
              patch.object(team, 'mapping', return_value={'role_id': 5})):
            notes = await groups.hoist_team_roles(guild)
            self.assertTrue(staff.hoist and moderator.hoist)
            self.assertEqual((staff.colour.value, moderator.colour.value),
                             (groups.COLOURS['staff'], groups.COLOURS['moderator']))
            self.assertEqual(len(notes), 2)
            self.assertEqual(await groups.hoist_team_roles(guild), [])
        with patch.object(staff_access, 'mapped_role', return_value=above), \
             patch.object(team, 'mapping', return_value=None):
            self.assertEqual(await groups.hoist_team_roles(guild), [])
            self.assertFalse(above.hoist)


class LeaderboardChannelTests(unittest.IsolatedAsyncioTestCase):
    """Owner wish 2026-12-17: the board gets its own #leaderboard, for now in STAFF."""

    async def test_board_moves_to_staff_leaderboard_and_guide_stays(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        import discord
        from database import db
        from services import progression_structure as ps
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = patch.object(db, 'DB_PATH', Path(tmp.name) / 't.db')
        store.start()
        self.addCleanup(store.stop)
        db.init_db()
        created = SimpleNamespace(id=900, name='🏅・leaderboard')
        staff = SimpleNamespace(id=5, text_channels=[], create_text_channel=AsyncMock(return_value=created))
        guild = SimpleNamespace(id=1, get_channel=lambda cid: None)
        xp = SimpleNamespace(id=10, name='🏆・xp-progression')
        changed = []
        with patch.object(ps, '_staff', return_value=staff), \
                patch.object(ps.progression_board, 'stored_channel_id', return_value=10), \
                patch.object(ps, 'retire_board', AsyncMock()) as retire, \
                patch.object(ps.progression_board, 'build', AsyncMock(return_value='# 🏆 Progression\n')), \
                patch.object(ps.progression_board, 'publish', AsyncMock()) as publish, \
                patch('services.server_service.upsert_fixed_message', AsyncMock()) as guide, \
                patch('cogs.server.resolve_channel_placeholders', side_effect=lambda g, t: t):
            await ps.publish(guild, xp, None, {}, 7, changed)
        self.assertIs(guide.await_args.args[0], xp)            # guide stays in #xp-progression
        self.assertIs(publish.await_args.args[1], created)     # board goes to #leaderboard
        retire.assert_awaited_once()
        staff.create_text_channel.assert_awaited_once()
        self.assertEqual(db.get_setting(ps.leaderboard_key(guild)), '900')
        self.assertTrue(any('leaderboard' in line for line in changed))
