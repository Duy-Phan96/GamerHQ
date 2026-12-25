"""#monster-hunt in 🎲 MINIGAMES (owner 2026-12-24); no Discord login."""
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cogs import monster_hunt as cog
from database import db
from services import monster_hunt as hunt
from services.progression_ranks import Rank
from services.progression_structure import planned_policy, signal_lines

NOW = 1_800_000_000


class Channel:
    __class__ = discord.TextChannel

    def __init__(self, guild, ident=60):
        self.guild, self.id, self.mention, self.last_message_id = guild, ident, f'<#{ident}>', None
        self.sent, self.edits, self.deleted, self.missing, self.fail = [], [], [], False, False

    async def send(self, content=None, **kwargs):
        if self.fail:
            raise discord.HTTPException(SimpleNamespace(status=500, reason='down'), 'down')
        self.sent.append(kwargs)
        self.last_message_id = 1000 + len(self.sent)
        return SimpleNamespace(id=self.last_message_id)

    def get_partial_message(self, ident):
        async def edit(**kwargs):
            if self.missing:
                raise discord.NotFound(SimpleNamespace(status=404, reason='gone'), 'gone')
            self.edits.append((ident, kwargs))

        async def delete():
            self.deleted.append(ident)
        return SimpleNamespace(edit=edit, delete=delete)


class Member:
    __class__ = discord.Member

    def __init__(self, ident, roles=()):
        self.id, self.bot, self.roles = ident, False, [SimpleNamespace(id=role) for role in roles]


class Runtime:
    def __init__(self):
        self.calls, self.down, self.reason = [], False, None

    async def call_management(self, **call):
        if self.down:
            raise RuntimeError('offline')
        self.calls.append(call['payload'])
        return {'awardedXp': call['payload']['units'], 'reason': self.reason}


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.gone = set()
        self.guild = SimpleNamespace(id=1, get_channel=lambda ident: self.channel if ident == 60 else None,
                                     get_member=lambda ident: None if ident in self.gone else Member(ident),
                                     fetch_member=AsyncMock(side_effect=discord.NotFound(
                                         SimpleNamespace(status=404, reason='gone'), 'gone')))
        self.channel = Channel(self.guild)
        self.runtime = Runtime()
        self.bot = SimpleNamespace(skill_runtime=self.runtime, guilds=[self.guild])
        db.set_setting('managed_channel:1:monster-hunt', '60')
        db.set_setting(hunt.message_key(self.guild), '5')
        cog.LOCKS.clear()

    def monster(self, key='lag-snail', hp=15):
        state = hunt.load(self.guild)
        state['monster'] = dict(key=key, at=NOW, hp=hp, max=15, hunters={}, last=[], message=77, posted=NOW, stale=False,
                                until=NOW + 9999)
        hunt.save(self.guild, state)
        return state


class RulesTests(Base):
    def test_every_rank_has_monsters_and_every_monster_a_picture(self):
        self.assertEqual(sum(rank.chance for rank in hunt.RANKS.values()), 100)
        counts = [sum(m.rank == rank for m in hunt.MONSTERS) for rank in hunt.RANKS]
        self.assertEqual(counts, sorted(counts, reverse=True))  # The most variety where it is seen most.
        self.assertGreaterEqual(counts[-1], 2)
        self.assertEqual(len(hunt.BY_KEY), len(hunt.MONSTERS))
        self.assertEqual({p.stem for p in hunt.PICTURES.glob('*.webp')}, set(hunt.BY_KEY))

    def test_stronger_ranks_are_rarer_tougher_and_give_more_xp(self):
        ranks = list(hunt.RANKS.values())
        for weaker, stronger in zip(ranks, ranks[1:]):
            self.assertGreater(weaker.chance, stronger.chance)
            self.assertLess(weaker.health[1], stronger.health[0])
            self.assertLess(weaker.xp, stronger.xp)
        self.assertLessEqual(ranks[-1].xp, 1000)  # Progression accepts at most 1,000 units.

    def test_new_monster_never_repeats_the_last_one(self):
        state, rng, seen = hunt.load(self.guild), random.Random(3), set()
        for _ in range(3000):
            before = state['monster'] and state['monster']['key']
            chosen = hunt.appear(state, NOW, rng)
            self.assertNotEqual(chosen.key, before)
            low, high = hunt.RANKS[chosen.rank].health
            self.assertTrue(low <= state['monster']['hp'] <= high)
            seen.add(chosen.rank)
        self.assertEqual(seen, set(hunt.RANKS))

    def test_damage_grows_by_one_per_rank(self):
        ladder = (Rank(1, 11, 'Bronze'), Rank(1, 12, 'Bronze IV', True), Rank(5, 13, 'Silver'), Rank(10, 14, 'Gold'))
        self.assertEqual([hunt.damage_range(hunt.rank_step(ladder, roles)) for roles in (set(), {11, 12}, {13}, {13, 14})],
                         [(1, 6), (1, 6), (2, 7), (3, 8)])

    def test_two_hours_between_hits_also_for_the_next_monster(self):
        state = self.monster(hp=1)
        self.assertEqual(hunt.strike(state, 7, 0, NOW)[0], hunt.DEFEATED)
        self.assertEqual(hunt.strike(state, 8, 0, NOW), (hunt.NO_MONSTER, state['next_at']))
        self.assertTrue(NOW + 600 <= state['next_at'] <= NOW + 3600)
        hunt.appear(state, NOW + 3600)
        self.assertEqual(hunt.strike(state, 7, 0, NOW + 3600), (hunt.RESTING, NOW + 7200))
        self.assertIn(hunt.strike(state, 7, 0, NOW + 7200)[0], (hunt.HIT, hunt.DEFEATED))

    def test_unknown_stored_monster_is_dropped(self):
        self.monster(key='removed')
        self.assertIsNone(hunt.load(self.guild)['monster'])

    def test_texts(self):
        self.assertLessEqual(len(hunt.intro_text()), 2000)
        self.assertIn('everyone who hit it', hunt.intro_text())
        state = self.monster()
        self.assertIn('15** / 15 HP', hunt.card(state).description)
        state['monster'].update(hp=0, hunters={str(n): n for n in range(1, 41)})
        text = hunt.card(state).description
        self.assertIn('+10 XP', text)
        self.assertIn('and 30 more', text)
        self.assertEqual(hunt.health_bar(1, 400).count('🟥'), 1)
        self.assertEqual(len(hunt.health_bar(9, 16)), 10)


class CardTests(Base):
    async def test_waits_for_the_rules_then_posts_one_monster(self):
        db.set_setting(hunt.message_key(self.guild), '')
        await hunt.tick(self.channel, NOW, 'view')
        self.assertFalse(self.channel.sent)
        db.set_setting(hunt.message_key(self.guild), '5')
        await hunt.tick(self.channel, NOW, 'view')
        await hunt.tick(self.channel, NOW + 60, 'view')
        self.assertEqual(len(self.channel.sent), 1)
        self.assertEqual(self.channel.sent[0]['view'], 'view')

    async def test_failed_post_is_repeated_with_the_same_monster(self):
        self.channel.fail = True
        with self.assertRaises(discord.HTTPException):
            await hunt.tick(self.channel, NOW, 'view')
        key = hunt.load(self.guild)['monster']['key']
        self.channel.fail = False
        await hunt.tick(self.channel, NOW + 60, 'view')
        self.assertEqual((hunt.load(self.guild)['monster']['key'], len(self.channel.sent)), (key, 1))

    async def test_buried_card_moves_down_once_an_hour(self):
        self.monster()
        self.channel.last_message_id = 500
        await hunt.tick(self.channel, NOW + 60, 'view')
        self.assertFalse(self.channel.sent)
        await hunt.tick(self.channel, NOW + 3600, 'view')
        await hunt.tick(self.channel, NOW + 9000, 'view')
        self.assertEqual((len(self.channel.sent), self.channel.deleted), (1, [77]))
        self.assertTrue(self.channel.sent[0]['silent'])

    async def test_monster_gets_away_and_the_next_one_replaces_its_card(self):
        state = self.monster()
        state['monster']['until'] = NOW + 7200
        hunt.save(self.guild, state)
        self.channel.last_message_id = 77
        self.assertIn(f'Gets away <t:{NOW + 7200}:R>', hunt.card(state).description)
        await hunt.tick(self.channel, NOW + 7199, 'view')
        self.assertFalse(self.channel.sent)
        self.assertEqual(hunt.strike(state, 7, 0, NOW + 7200)[0], hunt.NO_MONSTER)
        self.channel.fail = True
        with self.assertRaises(discord.HTTPException):
            await hunt.tick(self.channel, NOW + 7200, 'view')
        self.assertFalse(self.channel.deleted)  # The old card stays until the new one is there.
        self.channel.fail = False
        await hunt.tick(self.channel, NOW + 7260, 'view')
        await hunt.tick(self.channel, NOW + 7320, 'view')
        self.assertEqual((len(self.channel.sent), self.channel.deleted), (1, [77]))
        self.assertIn('Lag Snail got away.', self.channel.sent[0]['embed'].description)
        after = hunt.load(self.guild)
        self.assertEqual(after['rewards'], [])
        self.assertGreater(after['monster']['until'], NOW + 7200)

    async def test_monster_from_before_the_time_limit_gets_its_full_time(self):
        state = self.monster()
        del state['monster']['until']
        hunt.save(self.guild, state)
        await hunt.tick(self.channel, NOW + 999_999, 'view')
        self.assertIn(hunt.load(self.guild)['monster']['until'] - NOW - 999_999, range(7200, 10801))
        self.assertEqual((len(self.channel.edits), self.channel.sent), (1, []))

    async def test_deleted_card_is_posted_again(self):
        state = self.monster()
        self.channel.missing = True
        await hunt.refresh_card(self.channel, state, NOW, 'view')
        self.assertEqual(hunt.load(self.guild)['monster']['message'], 1001)

    async def test_beaten_card_loses_its_button_before_the_next_monster(self):
        state = self.monster(hp=1)
        hunt.strike(state, 7, 0, NOW)
        hunt.save(self.guild, state)  # The edit after the hit failed.
        await hunt.tick(self.channel, NOW + 7200, 'view')
        self.assertIsNone(self.channel.edits[0][1]['view'])
        self.assertFalse(self.channel.sent)
        await hunt.tick(self.channel, NOW + 7260, 'view')
        self.assertEqual(len(self.channel.sent), 1)


class RewardTests(Base):
    def beaten(self):
        state = self.monster(hp=15)
        for member in (7, 8, 9):
            state['monster']['hp'] = 100
            hunt.strike(state, member, 0, NOW)
        state['monster']['hp'] = 1
        hunt.strike(state, 10, 0, NOW)
        hunt.save(self.guild, state)

    async def test_everyone_who_took_part_gets_the_same_xp_once(self):
        self.beaten()
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 4)
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 0)
        self.assertEqual([(c['memberId'], c['units'], c['source']) for c in self.runtime.calls],
                         [(member, 10, 'minigames') for member in (7, 8, 9, 10)])
        self.assertEqual(len({c['dedupeKey'] for c in self.runtime.calls}), 4)

    async def test_xp_waits_while_progression_is_unavailable_or_off(self):
        self.beaten()
        self.runtime.down = True
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 0)
        self.runtime.down, self.runtime.reason = False, 'disabled'
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 0)
        self.runtime.reason = None
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 4)

    async def test_old_rewards_and_departed_members_do_not_block(self):
        self.beaten()
        self.gone.add(7)
        await hunt.deliver_rewards(self.bot, self.guild, NOW)
        self.assertEqual([c['memberId'] for c in self.runtime.calls], [8, 9, 10])
        self.beaten()
        self.runtime.down = True
        await hunt.deliver_rewards(self.bot, self.guild, NOW + hunt.KEEP_REWARDS + 1)
        self.assertEqual(hunt.load(self.guild)['rewards'], [])

    def test_xp_source_is_added_once_and_listed(self):
        sources, _, notes = planned_policy({'xpSources': {}})
        self.assertEqual(sources['minigames'], hunt.SOURCE_POLICY)
        self.assertIn('[XP] Minigames on: XP for beaten monsters', notes)
        self.assertIn('10–300 XP', signal_lines({'xpSources': sources})[0])
        off = {'xpSources': {'minigames': {'enabled': False, 'xp': 1}}}
        self.assertFalse(planned_policy(off)[0]['minigames']['enabled'])
        self.assertEqual(signal_lines(off), [])


class HitTests(Base):
    def interaction(self, member=7, channel=60):
        return SimpleNamespace(guild=self.guild, user=Member(member), channel_id=channel, client=self.bot,
                               response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def test_hit_answers_privately_and_updates_the_card(self):
        self.monster()
        interaction = self.interaction()
        await cog.hit(interaction)
        self.assertTrue(interaction.followup.send.await_args.kwargs['ephemeral'])
        self.assertIn('Your next hit is ready', interaction.followup.send.await_args.args[0])
        self.assertEqual(self.channel.edits[0][0], 77)
        again = self.interaction()
        await cog.hit(again)
        self.assertIn('short rest', again.followup.send.await_args.args[0])
        self.assertEqual(len(self.channel.edits), 1)

    async def test_last_hit_pays_everyone(self):
        self.monster(hp=1)
        await cog.hit(self.interaction())
        self.assertEqual([c['memberId'] for c in self.runtime.calls], [7])
        self.assertIsNone(self.channel.edits[0][1]['view'])

    async def test_only_in_the_monster_channel(self):
        self.monster()
        interaction = self.interaction(channel=61)
        await cog.hit(interaction)
        self.assertIn('<#60>', interaction.response.send_message.await_args.args[0])
        db.set_setting('managed_channel:1:monster-hunt', '')
        closed = self.interaction()
        await cog.hit(closed)
        self.assertIn('not open', closed.response.send_message.await_args.args[0])
        self.assertFalse(self.channel.edits)
