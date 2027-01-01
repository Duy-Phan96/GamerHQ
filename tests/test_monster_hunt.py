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
VIEW = {True: 'hit and bag', False: 'bag'}.get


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
        self.guild = SimpleNamespace(id=1)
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
        self.activity = SimpleNamespace(count_daily=AsyncMock())
        self.bot = SimpleNamespace(skill_runtime=self.runtime, guilds=[self.guild],
                                   get_cog=lambda _name: self.activity)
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

    def test_one_hour_between_hits_also_for_the_next_monster(self):
        state = self.monster(hp=1)
        self.assertEqual(hunt.strike(state, 7, 0, NOW)[0], hunt.DEFEATED)
        self.assertEqual(hunt.strike(state, 8, 0, NOW), (hunt.NO_MONSTER, state['next_at']))
        self.assertTrue(NOW + 600 <= state['next_at'] <= NOW + 3600)
        hunt.appear(state, NOW + 3600)
        self.assertEqual(hunt.strike(state, 7, 0, NOW + 1800), (hunt.RESTING, NOW + 3600))
        self.assertIn(hunt.strike(state, 7, 0, NOW + 3600)[0], (hunt.HIT, hunt.DEFEATED))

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
        await hunt.tick(self.channel, NOW, VIEW)
        self.assertFalse(self.channel.sent)
        db.set_setting(hunt.message_key(self.guild), '5')
        await hunt.tick(self.channel, NOW, VIEW)
        await hunt.tick(self.channel, NOW + 60, VIEW)
        self.assertEqual(len(self.channel.sent), 1)
        self.assertEqual(self.channel.sent[0]['view'], 'hit and bag')

    async def test_failed_post_is_repeated_with_the_same_monster(self):
        self.channel.fail = True
        with self.assertRaises(discord.HTTPException):
            await hunt.tick(self.channel, NOW, VIEW)
        key = hunt.load(self.guild)['monster']['key']
        self.channel.fail = False
        await hunt.tick(self.channel, NOW + 60, VIEW)
        self.assertEqual((hunt.load(self.guild)['monster']['key'], len(self.channel.sent)), (key, 1))

    async def test_buried_card_moves_down_once_an_hour(self):
        self.monster()
        self.channel.last_message_id = 500
        await hunt.tick(self.channel, NOW + 60, VIEW)
        self.assertFalse(self.channel.sent)
        await hunt.tick(self.channel, NOW + 3600, VIEW)
        await hunt.tick(self.channel, NOW + 9000, VIEW)
        self.assertEqual((len(self.channel.sent), self.channel.deleted), (1, [77]))
        self.assertTrue(self.channel.sent[0]['silent'])

    async def test_monster_gets_away_and_the_next_one_replaces_its_card(self):
        state = self.monster()
        state['monster']['until'] = NOW + 7200
        hunt.save(self.guild, state)
        self.channel.last_message_id = 77
        self.assertIn(f'Gets away <t:{NOW + 7200}:R>', hunt.card(state).description)
        await hunt.tick(self.channel, NOW + 7199, VIEW)
        self.assertFalse(self.channel.sent)
        self.assertEqual(hunt.strike(state, 7, 0, NOW + 7200)[0], hunt.NO_MONSTER)
        self.channel.fail = True
        with self.assertRaises(discord.HTTPException):
            await hunt.tick(self.channel, NOW + 7200, VIEW)
        self.assertFalse(self.channel.deleted)  # The old card stays until the new one is there.
        self.channel.fail = False
        await hunt.tick(self.channel, NOW + 7260, VIEW)
        await hunt.tick(self.channel, NOW + 7320, VIEW)
        self.assertEqual((len(self.channel.sent), self.channel.deleted), (1, [77]))
        self.assertIn('Lag Snail got away.', self.channel.sent[0]['embed'].description)
        after = hunt.load(self.guild)
        self.assertEqual(after['rewards'], [])
        self.assertGreater(after['monster']['until'], NOW + 7200)

    async def test_monster_from_before_the_time_limit_gets_its_full_time(self):
        state = self.monster()
        del state['monster']['until']
        hunt.save(self.guild, state)
        await hunt.tick(self.channel, NOW + 999_999, VIEW)
        self.assertIn(hunt.load(self.guild)['monster']['until'] - NOW - 999_999, range(7200, 10801))
        self.assertEqual((len(self.channel.edits), self.channel.sent), (1, []))

    async def test_deleted_card_is_posted_again(self):
        state = self.monster()
        self.channel.missing = True
        await hunt.refresh_card(self.channel, state, NOW, VIEW)
        self.assertEqual(hunt.load(self.guild)['monster']['message'], 1001)

    async def test_beaten_card_loses_its_button_before_the_next_monster(self):
        state = self.monster(hp=1)
        hunt.strike(state, 7, 0, NOW)
        hunt.save(self.guild, state)  # The edit after the hit failed.
        await hunt.tick(self.channel, NOW + 7200, VIEW)
        self.assertEqual(self.channel.edits[0][1]['view'], 'bag')
        self.assertFalse(self.channel.sent)
        await hunt.tick(self.channel, NOW + 7260, VIEW)
        self.assertEqual(len(self.channel.sent), 1)


class RewardTests(Base):
    def beaten(self):
        state = self.monster(hp=15)
        for member in (7, 8, 9):
            state['monster']['hp'] = 100
            hunt.strike(state, member, 0, NOW)
        state['monster']['hp'] = 1
        hunt.strike(state, 10, 0, NOW)
        state['rewards'] = [reward for reward in state['rewards'] if 'rank' in reward]  # Hit XP: own test.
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


class AdventureTests(Base):
    LUCKY, UNLUCKY = SimpleNamespace(randrange=lambda _n: 0), SimpleNamespace(randrange=lambda _n: 99)

    def test_every_hour_brings_xp_and_an_even_chance_for_each_item(self):
        self.assertEqual(hunt.ADVENTURES, (1, 3, 6, 12))
        for hours in hunt.ADVENTURES:
            state = self.monster()
            hunt.depart(state, 7, hours, NOW)
            hunt.settle(state, NOW + hours * 3600, self.LUCKY)
            self.assertEqual((state['bag']['7'], state['rewards'][0]['xp']), ({'knife': hours, 'net': hours}, 2 * hours))
        rolls = iter((49, 50, 0, 50, 99, 49))  # Three hours: two knives, then one net.
        hunt.depart(state, 8, 3, NOW)
        hunt.settle(state, NOW + 3 * 3600, SimpleNamespace(randrange=lambda _n: next(rolls)))
        self.assertEqual(state['bag']['8'], {'knife': 2, 'net': 1})

    def test_hunter_cannot_hit_while_away_and_comes_back_with_items_and_xp(self):
        state = self.monster(hp=100)
        self.assertTrue(hunt.depart(state, 7, 6, NOW))
        self.assertFalse(hunt.depart(state, 7, 24, NOW))
        home = NOW + 6 * 3600
        self.assertEqual(hunt.strike(state, 7, 0, NOW + 60), (hunt.AWAY, home))
        self.assertFalse(hunt.settle(state, home - 1, self.LUCKY))
        self.assertTrue(hunt.settle(state, home, self.LUCKY))
        self.assertFalse(hunt.settle(state, home, self.LUCKY))
        self.assertEqual(state['bag'], {'7': {'knife': 6, 'net': 6}})
        self.assertEqual([(r['xp'], r['members']) for r in state['rewards']], [(12, ['7'])])
        self.assertIn('+12 XP**, 6 🔪 Throwing Knives and 6 🕸️ Nets', hunt.returned_text(state, 7))
        self.assertEqual(hunt.returned_text(state, 7), '')

    def test_called_back_late_takes_30_minutes_and_brings_the_share_rounded_down(self):
        state = self.monster()
        hunt.depart(state, 7, 24, NOW)
        self.assertTrue(hunt.call_back(state, 7, NOW + 3 * 3600 - 60))
        self.assertFalse(hunt.call_back(state, 7, NOW + 3 * 3600))  # Only once.
        self.assertEqual(state['away']['7'][0], NOW + 3 * 3600 - 60 + 1800)
        hunt.settle(state, NOW + 4 * 3600, self.LUCKY)  # Two full hours count; a trip of 24 hours is from RC75.
        self.assertEqual((state['bag']['7'], state['rewards'][0]['xp']), ({'knife': 2, 'net': 2}, 5))
        self.assertIn('back early', hunt.returned_text(state, 7))

    def test_calling_back_at_once_brings_nothing_and_near_home_is_not_possible(self):
        state = self.monster()
        hunt.depart(state, 7, 3, NOW)
        self.assertTrue(hunt.call_back(state, 7, NOW + 10))
        self.assertEqual(state['away']['7'][0], NOW + 20)  # As long as it was gone.
        self.assertTrue(hunt.settle(state, NOW + 20, self.LUCKY))
        self.assertEqual((state['bag']['7'], state['rewards']), ({}, []))
        hunt.depart(state, 7, 3, NOW)
        self.assertFalse(hunt.call_back(state, 7, NOW + 3 * 3600 - 1800))
        self.assertFalse(hunt.call_back(state, 8, NOW))

    def test_way_home_is_as_long_as_the_hunter_was_gone_up_to_30_minutes(self):
        for gone, way in ((0, 0), (300, 300), (1800, 1800), (1860, 1800)):
            state = self.monster()
            hunt.depart(state, 7, 3, NOW)
            self.assertTrue(hunt.call_back(state, 7, NOW + gone))
            self.assertEqual(state['away']['7'], [NOW + gone + way, 3, gone])
            self.assertEqual(hunt.settle(state, NOW + gone), way == 0)

    def test_hunters_called_back_before_the_update_get_the_shorter_way(self):
        state = self.monster()
        # RC73 stored 30 minutes for a hunter that was gone for 2 minutes; the others keep their time.
        state['away'] = {'7': [NOW + 1700, 3, 120], '8': [NOW + 1700, 24, 7200], '9': [NOW + 9000, 3]}
        self.assertTrue(hunt.settle(state, NOW))
        self.assertEqual([trip[0] - NOW for trip in state['away'].values()], [120, 1700, 9000])
        self.assertFalse(hunt.settle(state, NOW + 60))
        self.assertTrue(hunt.settle(state, NOW + 120))
        self.assertEqual(sorted(state['away']), ['8', '9'])

    def test_potions_from_before_become_knives(self):
        state = self.monster()
        state.update(bag={'7': {'potion': 2, 'net': 1}}, strong=['7', '8'], used={'potion': {'7': NOW}, 'net': {'7': NOW}},
                     back={'9': [3, 5, ['potion', 'net'], False]})
        hunt.save(self.guild, state)
        for _ in range(2):  # Saved once, it stays the same.
            state = hunt.load(self.guild)
            self.assertEqual(state['bag'], {'7': {'net': 1, 'knife': 3}, '8': {'knife': 1}})
            self.assertEqual(state['used'], {'net': {'7': NOW}})
            self.assertTrue(state['monster']['stale'])  # The card gets its new buttons.
            hunt.save(self.guild, state)
        self.assertIn('1 🔪 Throwing Knife and 1 🕸️ Net', hunt.returned_text(state, 9))

    def test_screens_explain_adventures_and_items(self):
        state = self.monster()
        self.assertIn('**50%** chance for 1 🔪 Throwing Knife', hunt.adventure_text(state, 7))
        self.assertIn('One more hit at once', hunt.bag_text(state, 7))
        self.assertIn('stays 1 hour longer', hunt.bag_text(state, 7))

    def test_net_keeps_the_monster_an_hour_longer(self):
        state = self.monster()
        until = state['monster']['until']
        state['bag'] = {'7': {'net': 2}, '8': {'net': 1}}
        self.assertTrue(hunt.throw_net(state, 7, NOW)[0])
        self.assertFalse(hunt.throw_net(state, 7, NOW + 60)[0])
        self.assertTrue(hunt.throw_net(state, 8, NOW + 60)[0])
        self.assertEqual((state['monster']['until'], state['monster']['stale']), (until + 7200, True))
        self.assertIn('Nets: 2', hunt.card(state).description)
        state['monster']['hp'] = 0
        self.assertIn('No monster', hunt.throw_net(state, 7, NOW + 7200)[1])
        self.assertEqual(state['bag']['7']['net'], 1)

    def test_no_items_while_away(self):
        state = self.monster()
        state['bag']['7'] = {'net': 1, 'knife': 1}
        hunt.depart(state, 7, 3, NOW)
        self.assertFalse(hunt.throw_net(state, 7, NOW)[0])
        self.assertFalse(hunt.throw_knife(state, 7, 0, NOW)[0])
        buttons = {b.label: b.disabled for view in (cog.BagView, cog.AdventureView) for b in view(state, 7).children}
        self.assertEqual([label for label, off in buttons.items() if not off], ['Call Back'])

    def test_history_shows_own_actions_and_the_last_monsters(self):
        state = self.monster(hp=100)
        self.assertIn('Nothing yet', hunt.history_text(state, 7))
        state['bag']['7'] = {'knife': 1, 'net': 1}
        hunt.strike(state, 7, 0, NOW)
        hunt.throw_net(state, 7, NOW + 1)
        state['monster']['hp'] = 1
        hunt.throw_knife(state, 7, 0, NOW + 2)
        hunt.depart(state, 7, 1, NOW + 3)
        hunt.settle(state, NOW + 9999)
        self.assertEqual([entry[1] for entry in state['log']['7']], ['trip', 'knife', 'net', 'hit'])
        text = hunt.history_text(state, 7)
        for part in ('Back from 1 hour', 'last hit', 'Net on **Lag Snail**', 'beaten by 1 hunter, you got **+10 XP**'):
            self.assertIn(part, text)
        self.assertIn('back', hunt.returned_text(state, 7))  # Reading History keeps the report.
        other = hunt.history_text(state, 8)
        self.assertIn('Nothing yet', other)
        self.assertNotIn('you got', other)
        hunt.appear(state, NOW + 9999)
        self.assertEqual(len(state['past']), 1)  # A beaten monster is not counted again.
        hunt.appear(state, state['monster']['until'])
        self.assertIn('got away', hunt.history_text(state, 7))

    def test_history_stays_small_and_forgets(self):
        state = self.monster(hp=9999)
        state['bag'] = {'7': {'knife': 30}, '8': {'knife': 1}}
        hunt.throw_knife(state, 8, 0, NOW)
        for second in range(30):
            hunt.throw_knife(state, 7, 0, NOW + second)
            hunt._monster_gone(state, NOW + second, beaten=True)
        self.assertEqual((len(state['log']['7']), len(state['past'])), (hunt.HISTORY_ACTIONS, hunt.HISTORY_MONSTERS))
        self.assertLess(len(hunt.history_text(state, 7)), 2000)
        state['monster']['until'] = NOW + hunt.HISTORY_KEEP * 2
        hunt.strike(state, 9, 0, NOW + hunt.HISTORY_KEEP + 100)
        self.assertEqual(list(state['log']), ['9'])

    def test_a_card_from_before_history_gets_the_button(self):
        state = self.monster()
        del state['bosses']
        hunt.save(self.guild, state)
        state = hunt.load(self.guild)
        self.assertTrue(state['monster']['stale'])
        state['monster']['stale'] = False
        hunt.save(self.guild, state)
        self.assertFalse(hunt.load(self.guild)['monster']['stale'])


class HitTests(Base):
    def interaction(self, member=7, channel=60):
        return SimpleNamespace(guild=self.guild, user=Member(member), channel_id=channel, client=self.bot,
                               response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
                               edit_original_response=AsyncMock(),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def test_hit_answers_privately_and_updates_the_card(self):
        self.monster()
        interaction = self.interaction()
        await cog.hit(interaction)
        self.assertTrue(interaction.followup.send.await_args.kwargs['ephemeral'])
        self.assertIn('Your next hit is ready', interaction.followup.send.await_args.args[0])
        self.activity.count_daily.assert_awaited_once_with(self.guild, 7, 'hunt')
        self.assertEqual([(c['units'], c['dedupeKey'].split(':')[2]) for c in self.runtime.calls], [(2, 'hit')])
        self.assertEqual(self.channel.edits[0][0], 77)
        again = self.interaction()
        await cog.hit(again)
        self.assertIn('short rest', again.followup.send.await_args.args[0])
        self.assertEqual(len(self.channel.edits), 1)
        self.activity.count_daily.assert_awaited_once()

    async def test_last_hit_pays_everyone(self):
        self.monster(hp=1)
        await cog.hit(self.interaction())
        self.assertEqual([(c['memberId'], c['units']) for c in self.runtime.calls], [(7, 2), (7, 10)])
        self.assertEqual([b.label for b in self.channel.edits[0][1]['view'].children], ['Adventure', 'Bag', 'History', 'Call Boss'])

    async def test_hit_from_the_app_leaves_the_adventure_report_for_discord(self):
        state = self.monster(hp=100)
        state['back']['7'] = [3, 6, {}, False]
        hunt.save(self.guild, state)
        outcome = await cog.strike(self.bot, self.guild, Member(7), tell_adventure=False)
        await cog.after_hit(self.bot, self.guild, 7)
        self.assertTrue(outcome.landed)
        self.assertEqual(len(self.channel.edits), 1)
        interaction = self.interaction()
        await cog.hit(interaction)
        answer = interaction.followup.send.await_args.args[0]
        self.assertIn('Your hunter is back', answer)
        self.assertIn('short rest', answer)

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

    def press(self, view, label):
        return next(b for b in view.children if b.label == label).callback

    async def test_bag_screen_sends_the_hunter_away_and_calls_it_back(self):
        self.monster()
        opened = self.interaction()
        await cog.open_screen(opened, cog.AdventureView)
        self.assertTrue(opened.response.defer.await_args.kwargs['ephemeral'])
        view = opened.edit_original_response.await_args.kwargs['view']
        gone = self.interaction()
        await self.press(view, '12 hours')(gone)
        self.assertIn('on an adventure', gone.edit_original_response.await_args.kwargs['content'])
        blocked = self.interaction()
        await cog.hit(blocked)
        self.assertIn('cannot hit', blocked.followup.send.await_args.args[0])
        self.activity.count_daily.assert_not_awaited()
        back = self.interaction()
        await self.press(cog.AdventureView(), 'Call Back')(back)  # The registered view after a restart.
        self.assertIn('on the way home', back.edit_original_response.await_args.kwargs['content'])

    async def test_history_opens_privately(self):
        self.monster()
        await cog.hit(self.interaction())
        opened = self.interaction()
        await self.press(cog.HitView(), 'History')(opened)
        self.assertTrue(opened.response.defer.await_args.kwargs['ephemeral'])
        self.assertIn('**Lag Snail**', opened.edit_original_response.await_args.kwargs['content'])

    async def test_net_updates_the_card(self):
        state = self.monster()
        state['monster']['until'] = 4_000_000_000
        state['bag']['7'] = {'net': 1}
        hunt.save(self.guild, state)
        await self.press(cog.BagView(), 'Throw Net')(self.interaction())
        self.assertIn('Nets: 1', self.channel.edits[0][1]['embed'].description)

    async def test_knife_hits_without_waiting_and_counts_like_a_hit(self):
        state = self.monster(hp=100)
        state['bag']['7'] = {'knife': 2}
        hunt.save(self.guild, state)
        await cog.hit(self.interaction())
        for left in (1, 0):
            thrown = self.interaction()
            await self.press(cog.BagView(), 'Throw Knife')(thrown)
            self.assertIn('You hit **Lag Snail**', thrown.edit_original_response.await_args.kwargs['content'])
            self.assertEqual(hunt.load(self.guild)['bag']['7']['knife'], left)
        empty = self.interaction()
        await self.press(cog.BagView(), 'Throw Knife')(empty)
        self.assertIn('no 🔪 Throwing Knife left', empty.edit_original_response.await_args.kwargs['content'])
        self.assertEqual([c['units'] for c in self.runtime.calls], [2, 2, 2])
        self.assertEqual(len({c['dedupeKey'] for c in self.runtime.calls}), 3)
        self.assertEqual(self.activity.count_daily.await_count, 3)
        self.assertIn('🔪', self.channel.edits[-1][1]['embed'].fields[2].value)

    async def test_knife_can_beat_the_monster(self):
        state = self.monster(hp=1)
        state['bag']['7'] = {'knife': 1}
        hunt.save(self.guild, state)
        await self.press(cog.BagView(), 'Throw Knife')(self.interaction())
        self.assertEqual([c['units'] for c in self.runtime.calls], [2, 10])

    async def test_buttons_survive_a_restart(self):
        for view in (cog.HitView(), cog.HitView(False), cog.AdventureView(), cog.BagView(), cog.HistoryView()):
            self.assertTrue(view.is_persistent())
            self.assertFalse(any(b.disabled for b in view.children))
