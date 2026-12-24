"""Achievements of #counting and #monster-hunt, and the discoveries list of the website."""
import asyncio
import importlib.util
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import pytest

import test_counting as counting_fixtures
import test_monster_hunt as monster_fixtures
from database import db
from hosts.gamerhq import public_api
from services import minigame_achievements as feats, monster_hunt as hunt, progression_structure
from services import progression_achievements_ui as ui, website_consent, website_discoveries
from test_skill_managed_resources import fixture as resources  # noqa: F401

NOW = monster_fixtures.NOW
SEND = 'cogs.progression_activity.emit_progression_signal'


def names(send):
    return [call.args[2]['signal'] for call in send.await_args_list]


def collecting(case, guild_id=1):
    """Everything listens; the sent signals are collected."""
    feats.remember(guild_id, {'achievements': feats.ACHIEVEMENTS})
    patcher = patch(SEND, AsyncMock(return_value=True))
    case.send = patcher.start()
    case.addCleanup(patcher.stop)


class CatalogueTests(counting_fixtures.Base):
    def test_rows_are_unique_short_and_mostly_hidden(self):
        self.assertEqual(len({item['id'] for item in feats.ACHIEVEMENTS}), len(feats.ACHIEVEMENTS))
        self.assertEqual(sum(item['collectionKind'] == 'hidden' for item in feats.ACHIEVEMENTS), 12)
        self.assertTrue(all(
            len(item['description']) <= (300 if item['collectionKind'] == 'hidden' else 90) for item in feats.ACHIEVEMENTS))
        self.assertEqual(len(hunt.RANKS), feats.RANK_COUNT)
        self.assertLessEqual(set(feats.GIANT_RANKS), set(hunt.RANKS))

    def test_added_once_and_legend_leaves_out_the_giants(self):
        legend = {'id': 'gamerhq-legend', 'condition': {'type': 'collection_complete', 'exclude': []}}
        items, added = feats.planned({'achievements': [legend]})
        self.assertEqual(added, len(feats.ACHIEVEMENTS))
        self.assertEqual(items[0]['condition']['exclude'], ['giant-slayer', 'one-of-each'])
        self.assertEqual(legend['condition']['exclude'], [])
        items[0]['condition'] = dict(items[0]['condition'], exclude=[])  # The owner's later choice stays.
        self.assertEqual(feats.planned({'achievements': items}), (items, 0))

    async def test_nothing_is_sent_before_apply_template(self):
        with patch(SEND, AsyncMock(return_value=True)) as send:
            await self.say(1, '1')
            send.assert_not_awaited()
            feats.remember(1, {'achievements': feats.ACHIEVEMENTS})
            await self.say(2, '2')
            self.assertEqual(names(send), ['count_right'])


class CountingSignalTests(counting_fixtures.Base):
    def setUp(self):
        super().setUp()
        collecting(self)

    async def test_right_and_special_numbers(self):
        self.set_count(66)
        await self.say(2, '67')
        await self.say(3, '68')
        await self.say(4, 'hello')
        self.assertEqual(names(self.send), ['count_right', 'count_67', 'count_right'])
        self.assertEqual(self.send.await_args_list[1].args[2]['memberId'], 2)
        self.assertEqual(len({call.args[2]['dedupeKey'] for call in self.send.await_args_list}), 3)

    async def test_a_special_number_needs_exactly_that_text_at_the_right_time(self):
        self.set_count(41)
        await self.say(2, '042')
        self.set_count(40)
        await self.say(3, '42')
        self.assertEqual(names(self.send), ['count_right', 'count_wrong'])

    async def test_mistakes_and_a_broken_streak(self):
        await self.say(2, '7')  # While the count is 0 this is only a hint.
        self.assertEqual(names(self.send), [])
        self.set_count(99)
        await self.say(2, '7')
        self.set_count(100)
        await self.say(2, '7')
        self.assertEqual(names(self.send), ['count_wrong', 'count_wrong', 'count_streak_broken'])

    async def test_only_five_mistakes_a_day_count(self):
        for _ in range(7):
            self.set_count(5)
            await self.say(2, '9')
        self.set_count(5)
        await self.say(3, '9')
        self.assertEqual(len(names(self.send)), 6)
        self.assertEqual(self.state()['mistakes'], {'2': 5, '3': 1})
        self.set_count(5)
        self.ident += 86_400_000 << 22  # Message IDs carry the time: one day later.
        await self.say(2, '9', at=counting_fixtures.NOW)
        self.assertEqual(self.state()['mistakes'], {'2': 1})
        self.assertEqual(len(names(self.send)), 7)

    async def test_numbers_written_while_the_bot_was_offline(self):
        await self.say(1, '1')
        self.cog._current.clear()
        self.message(2, '2')
        await self.cog.count_along.coro(self.cog)
        self.assertEqual(names(self.send), ['count_right', 'count_right'])


class MonsterSignalTests(monster_fixtures.Base):
    def setUp(self):
        super().setUp()
        collecting(self)

    def beat(self, *, damage=3, hp=1, until=NOW + 3600, hunters=(), rank='F'):
        state = hunt.load(self.guild)
        key = next(item.key for item in hunt.MONSTERS if item.rank == rank)
        state.update(hits={}, monster=dict(
            key=key, at=NOW, hp=hp, max=15, hunters={str(member): 2 for member in hunters}, last=[], message=77,
            posted=NOW, stale=False, until=until))
        result, _ = hunt.strike(state, 7, 0, NOW, SimpleNamespace(randint=lambda low, high: min(damage, high)))
        self.assertEqual(result, hunt.DEFEATED)
        hunt.save(self.guild, state)

    async def sent(self, member=7):
        await hunt.deliver_rewards(self.bot, self.guild, NOW)
        return [call.args[2]['signal'] for call in self.send.await_args_list if call.args[2]['memberId'] == member]

    async def test_last_hit_and_everyone_else(self):
        self.beat(hunters=(8,))
        self.assertEqual(await self.sent(), ['monster_beaten', 'monster_last_hit', 'monster_rank_last_hit'])
        self.assertEqual(await self.sent(8), ['monster_beaten'])

    async def test_special_wins(self):
        self.beat(damage=6, until=NOW + 300, rank='S')
        self.assertEqual(await self.sent(), ['monster_beaten', 'monster_giant', 'monster_last_hit', 'monster_overkill',
                                             'monster_buzzer', 'monster_solo', 'monster_rank_last_hit'])

    async def test_near_misses(self):
        self.beat(damage=6, hp=2, until=NOW + 301, hunters=(8,), rank='A')
        self.assertEqual(await self.sent(), ['monster_beaten', 'monster_last_hit', 'monster_rank_last_hit'])

    async def test_a_failed_signal_is_repeated_with_the_same_key(self):
        self.beat()
        self.send.return_value = False
        await self.sent()
        first = [call.args[2]['dedupeKey'] for call in self.send.await_args_list]
        self.assertTrue(hunt.load(self.guild)['rewards'])
        self.send.reset_mock()
        self.send.return_value = True
        await self.sent()
        self.assertEqual([call.args[2]['dedupeKey'] for call in self.send.await_args_list], first)
        self.assertEqual(hunt.load(self.guild)['rewards'], [])

    async def test_rewards_from_before_the_update_still_pay(self):
        state = hunt.load(self.guild)
        state['rewards'] = [dict(key='1:lag-snail', xp=10, at=NOW, members=['7'])]
        hunt.save(self.guild, state)
        self.assertEqual(await hunt.deliver_rewards(self.bot, self.guild, NOW), 1)
        self.send.assert_not_awaited()


class DiscoveryTests(counting_fixtures.Base):
    def setUp(self):
        super().setUp()
        joined = discord.utils.utcnow()
        self.guild.members = {ident: SimpleNamespace(
            id=ident, bot=False, guild=self.guild, display_name=f'Member {ident}', joined_at=joined) for ident in (5, 6)}
        self.guild.get_member = self.guild.members.get
        self.state_ = SimpleNamespace(installed=True, enabled=True, running=True)
        off = dict(feats.ACHIEVEMENTS[4], id='retired', enabled=False)
        self.runtime = SimpleNamespace(
            status=AsyncMock(side_effect=lambda **_: self.state_),
            call_management=AsyncMock(return_value={'config': {'achievements': [*feats.ACHIEVEMENTS, off]}}))

    def unlock(self, member, found, guild=1):
        with db.connect() as conn:
            conn.execute('INSERT INTO skill_storage VALUES(?,?,?,?,?)', (
                guild, 'progression', f'achievement-unlocks.v1:{member}', json.dumps(found), NOW))

    async def test_names_only_with_consent_and_never_how_to_get_one(self):
        self.unlock(5, {'lone-wolf': NOW, 'human-calculator': NOW})
        self.unlock(6, {'lone-wolf': NOW + 86400, 'overkill': NOW + 90000})
        self.unlock(7, {'lone-wolf': NOW + 2 * 86400})  # Left the server.
        self.unlock(5, {'math-is-hard': NOW}, guild=2)
        website_consent.set_consent(website_consent.ACHIEVEMENTS, self.guild.members[6], True)
        website_consent.set_consent(website_consent.LEADERBOARD, self.guild.members[5], True)
        body = await public_api.achievements(self.runtime, self.guild)
        self.assertEqual((body['total'], body['hidden'], body['discovered']), (15, 12, 2))
        self.assertEqual([item['name'] for item in body['discoveries']], ['Overkill', 'Lone Wolf'])
        self.assertEqual(body['discoveries'][1], {
            'name': 'Lone Wolf', 'emoji': '🐺', 'xp': 25, 'members': 3, 'finders': [
                {'name': None, 'date': '2027-01-15'}, {'name': 'Member 6', 'date': '2027-01-16'},
                {'name': None, 'date': '2027-01-17'}]})
        text = json.dumps(body)
        for secret in ('Math Is Hard', 'Member 5', 'all alone', 'lone-wolf'):
            self.assertNotIn(secret, text)

    async def test_long_lists_are_cut_and_progression_must_run(self):
        for member in range(20, 35):
            self.unlock(member, {'overkill': NOW + member})
        row = (await website_discoveries.read(self.runtime, self.guild))['discoveries'][0]
        self.assertEqual((row['members'], len(row['finders'])), (15, website_discoveries.FINDERS))
        self.state_.enabled = False
        with self.assertRaises(LookupError):
            await website_discoveries.read(self.runtime, self.guild)

    async def test_discord_button_asks_first_and_returns_to_the_collection(self):
        member = self.guild.members[5]
        interaction = SimpleNamespace(
            guild=self.guild, user=member, client=self.bot, response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(), channel_id=1, guild_id=1)
        result = {'page': 0, 'pageCount': 1, 'filter': 'all', 'category': 'all'}
        with patch.object(website_consent, 'offered', return_value=True), \
                patch.object(ui.member_ui.OwnedView, 'interaction_check', AsyncMock(return_value=True)), \
                patch.object(ui, 'show', AsyncMock()) as show:
            view = ui.CollectionView(interaction, result)
            self.assertEqual(view.name.label, 'Show My Name on the Website')
            await view.name.callback(interaction)
            confirm = interaction.edit_original_response.await_args.kwargs['view']
            self.assertFalse(website_consent.given(website_consent.ACHIEVEMENTS, member))
            await confirm.confirm.callback(interaction)
            show.assert_awaited_once()
            self.assertTrue(website_consent.given(website_consent.ACHIEVEMENTS, member))
            self.assertEqual(ui.CollectionView(interaction, result).name.label, 'Hide My Name on the Website')
        with patch.object(website_consent, 'offered', return_value=False):
            self.assertNotIn(view.name.label, [getattr(item, 'label', '') for item in
                                               ui.CollectionView(interaction, result).children])


@pytest.mark.skipif(importlib.util.find_spec('gamerhq_skill_xp_progression') is None,
                    reason='Install the approved private Skill artifacts for combined acceptance.')
def test_real_progression_counts_unlocks_and_lists_the_find(resources):  # noqa: F811
    from hosts.gamerhq.skill_packages import load_external_skill_packages
    from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime

    async def scenario():
        guild = resources.guild
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        runtime = bot.skill_runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ('progression',))
        await runtime.register_all()
        try:
            await runtime.install_skill(guild_id=1, skill_id='progression')
            await runtime.enable_skill(guild_id=1, skill_id='progression')

            async def config():
                return (await runtime.call_management(
                    guild_id=1, skill_id='progression', contract_id='progression.get-config.v1', payload={}))['config']
            changed = []
            current = await progression_structure.ensure_catalog(runtime, guild, await config(), changed)
            await progression_structure.ensure_minigame_achievements(runtime, guild, current, changed)
            current = await config()
            again = []
            await progression_structure.ensure_minigame_achievements(runtime, guild, current, again)
            legend = next(item for item in current['achievements'] if item['id'] == 'gamerhq-legend')
            text = progression_structure.achievements_text(current)
            signals = [signal for number in range(1, 101) for signal in feats.right_number(1, 60, str(number), number)]
            ranks = list(hunt.RANKS)
            for index, rank in enumerate([*ranks[:8], 'F', 'F']):
                reward = dict(key=f'{index}:x', at=NOW, rank=rank, last='60', feats=[])
                signals += feats.monster_signals(1, 60, reward)
            assert await feats.send(bot, 1, signals) and await feats.send(bot, 1, signals)
            before = await public_api.achievements(runtime, guild)
            await feats.send(bot, 1, feats.monster_signals(
                1, 60, dict(key='9:x', at=NOW, rank='SSS', last='60', feats=[])))
            return changed, again, legend, text, before, await public_api.achievements(runtime, guild)
        finally:
            await runtime.close()

    changed, again, legend, text, before, after = asyncio.run(scenario())
    assert len(changed) == 2 and again == []
    assert legend['condition']['exclude'] == ['giant-slayer', 'one-of-each']
    assert 'Human Calculator' in text and 'The Last Word' in text and 'hidden achievements' in text
    assert 'Lone Wolf' not in text and len(text) <= 2000
    # 100 numbers include 42 and 67; eight ranks are not all nine, however often F is beaten.
    assert {item['name'] for item in before['discoveries']} == {'The Answer', 'Six Seven', 'Giant Slayer'}
    assert 'One of Each' in {item['name'] for item in after['discoveries']}


if __name__ == '__main__':
    unittest.main()
