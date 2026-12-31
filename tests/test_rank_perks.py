"""Rank perks (owner 2026-12-31): hosting limits, two hits, boss, own monster, card style, start buttons."""
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import event_requests, monster_hunt as hunt_cog
from database import db
from services import card_style, member_erasure, monster_hunt as hunt, rank_perks, rank_perks_ui, start_buttons
from services.progression_structure import BASE_RANKS, role_key

NOW = 1_800_000_000


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.guild = SimpleNamespace(id=1)
        for number, rank in enumerate(BASE_RANKS):
            db.set_setting(role_key(self.guild, rank), str(900 + number))

    def member(self, rank=None, ident=7):
        roles = [900 + [item.key for item in BASE_RANKS].index(rank)] if rank else []
        member = MagicMock(spec=discord.Member, id=ident, guild=self.guild, bot=False)
        member.roles = [SimpleNamespace(id=role) for role in roles]
        return member

    def interaction(self, member):
        return SimpleNamespace(guild=self.guild, user=member, guild_id=1, channel_id=60,
                               response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock(),
                                                        send_modal=AsyncMock(), edit_message=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()))


class RankTests(Base):
    def test_every_rank_keeps_the_perks_below(self):
        found = {rank: (rank_perks.event_limit(self.member(rank)), rank_perks.hits_per_hour(self.member(rank)))
                 for rank in (None, 'bronze', 'silver', 'gold', 'platinum', 'diamond', 'legend')}
        self.assertEqual(found, {None: (0, 1), 'bronze': (0, 1), 'silver': (1, 1), 'gold': (2, 2), 'platinum': (3, 2),
                                 'diamond': (3, 2), 'legend': (3, 2)})
        self.assertFalse(rank_perks.has(self.member('diamond'), rank_perks.MASTER))
        self.assertTrue(rank_perks.has(self.member('grandmaster'), rank_perks.MASTER))

    async def test_hosted_events_leaves_out_finished_ones_and_other_hosts(self):
        event = dict(ownerId='7', status='active', nextSession={'at': 1}, config={'kind': 'once'})
        events = [event, {**event, 'nextSession': None}, {**event, 'nextSession': None, 'config': {'kind': 'weekly'}},
                  {**event, 'ownerId': '8'}, {**event, 'status': 'cancelled'}]
        bot = SimpleNamespace(skill_runtime=SimpleNamespace(call_management=AsyncMock(return_value={'events': events})))
        self.assertEqual(await rank_perks.hosted_events(bot, self.member('gold')), 2)
        bot.skill_runtime.call_management.side_effect = RuntimeError
        with self.assertRaisesRegex(ValueError, 'could not be checked'):
            await rank_perks.hosted_events(bot, self.member('gold'))


class HuntTests(Base):
    def state(self, hp=1000):
        state = hunt.load(self.guild)
        state['monster'] = dict(key='lag-snail', at=NOW, hp=hp, max=hp, hunters={}, last=[], message=7, posted=NOW,
                                stale=False, until=NOW + 99999)
        return state

    def test_two_hits_from_gold_then_a_full_hour_each(self):
        state = self.state()
        hit = lambda at, per_hour=2: hunt.strike(state, 7, 1, at, per_hour=per_hour)[0]
        self.assertEqual([hit(NOW), hit(NOW), hit(NOW + 10)], [hunt.HIT, hunt.HIT, hunt.RESTING])
        self.assertEqual(len({reward['key'] if isinstance(reward, dict) else str(reward) for reward in state['rewards']}), 2)
        self.assertEqual(hit(NOW + hunt.COOLDOWN), hunt.HIT)
        state = self.state()
        self.assertEqual([hit(NOW, 1), hit(NOW + 10, 1)], [hunt.HIT, hunt.RESTING])

    def test_hits_never_exceed_two_in_any_hour(self):
        state, landed = self.state(10 ** 6), []
        for at in range(NOW, NOW + 4 * hunt.COOLDOWN, 60):
            if hunt.strike(state, 7, 1, at, per_hour=2)[0] == hunt.HIT:
                landed.append(at)
        for at in landed:
            self.assertLessEqual(sum(at <= other < at + hunt.COOLDOWN for other in landed), 2)
        self.assertGreaterEqual(len(landed), 8)

    def test_boss_comes_next_for_everyone_once_a_week(self):
        state = self.state()
        self.assertTrue(hunt.call_boss(state, 7, NOW)[0])
        self.assertFalse(hunt.call_boss(state, 8, NOW)[0], 'one boss waits at a time')
        ranks = {monster.key: monster.rank for monster in hunt.MONSTERS}
        for number in range(20):
            again = {**state, 'monster': None}
            hunt.appear(again, NOW, random.Random(number))
            self.assertIn(ranks[again['monster']['key']], hunt.BOSS_RANKS)
            self.assertEqual((again['monster']['caller'], again['boss']), ('7', ''))
        state['boss'] = ''
        self.assertFalse(hunt.call_boss(state, 7, NOW + hunt.BOSS_COOLDOWN - 1)[0])
        self.assertTrue(hunt.call_boss(state, 7, NOW + hunt.BOSS_COOLDOWN)[0])

    def test_boss_follows_the_fallen_monster_without_a_break(self):
        state = self.state(hp=1)
        hunt.call_boss(state, 7, NOW)
        self.assertEqual(hunt.strike(state, 8, 1, NOW + 5)[0], hunt.DEFEATED)
        self.assertEqual(state['next_at'], NOW + 5)

    async def test_button_explains_the_perk_below_platinum(self):
        low, high = self.interaction(self.member('gold')), self.interaction(self.member('platinum'))
        await hunt_cog.call_boss(low)
        self.assertIn('Platinum', low.response.send_message.await_args.args[0])
        self.assertEqual(hunt.load(self.guild)['boss'], '')
        await hunt_cog.call_boss(high)
        self.assertEqual(hunt.load(self.guild)['boss'], '7')
        self.assertIn('heard you', high.followup.send.await_args.args[0])


class HandoverTests(Base):
    async def test_confirmed_event_goes_to_its_host(self):
        event = dict(id='e1', ownerId='4', revision=3)
        interaction = self.interaction(self.member())
        with patch('cogs.event_manager.call', AsyncMock(return_value={'event': {**event, 'ownerId': '7'}})) as call, \
                patch('services.ticket_service.get', return_value=None):
            result, note = await event_requests.finish_request(interaction, event, {'request_id': 31, 'host': 7})
        self.assertEqual(call.await_args.args[1:], ('official-reassign', {'eventId': 'e1', 'revision': 3, 'organizerId': '7'}))
        self.assertEqual(result['ownerId'], '7')
        self.assertIn('is the host now', note)
        self.assertEqual(db.get_setting('event_request_event:1:31'), 'e1')

    async def test_failed_handover_keeps_the_event_and_says_how_to_go_on(self):
        event = dict(id='e1', ownerId='4', revision=3)
        with patch('cogs.event_manager.call', AsyncMock(side_effect=RuntimeError)):
            result, note = await event_requests.finish_request(self.interaction(self.member()), event, {'host': 7})
        self.assertEqual(result, event)
        self.assertIn('Assign Organizer', note)


class PerkMenuTests(Base):
    async def test_buttons_only_for_unlocked_perks(self):
        labels = {rank: [item.label for item in rank_perks_ui.PerksView(self.member(rank)).children]
                  for rank in ('platinum', 'diamond', 'master')}
        self.assertEqual(labels, {'platinum': [], 'diamond': ['Design a Monster'],
                                  'master': ['Design a Monster', 'Card Style']})
        text = rank_perks_ui.perks_text(self.member('gold'))
        self.assertIn('✅ **Gold**', text)
        self.assertIn('🔒 **Platinum**', text)

    async def test_monster_design_reaches_the_team_once(self):
        interaction = self.interaction(self.member('diamond'))
        modal = rank_perks_ui.MonsterModal()
        modal.name._value, modal.look._value, modal.line._value = 'Toast', 'A slice with teeth', 'Crunch.'
        with patch('cogs.suggestions.deliver', AsyncMock(return_value='sent')) as deliver:
            await modal.on_submit(interaction)
        self.assertEqual(deliver.await_args.args[1:4], (7, 'Monster design: Toast', 'A slice with teeth\n\n"Crunch."'))
        with db.connect() as conn:
            conn.execute("INSERT INTO suggestions (guild_id,author_discord_id,title,content,reason,created_at,updated_at,"
                         "staff_channel_id) VALUES (1,7,'Monster design: Toast','x','',1,1,5)")
        self.assertTrue(rank_perks_ui.open_design(1, 7))
        with db.connect() as conn:
            conn.execute("UPDATE suggestions SET status='DECLINED'")
        self.assertFalse(rank_perks_ui.open_design(1, 7))
        with patch('cogs.suggestions.deliver', AsyncMock()) as deliver:
            await modal.on_submit(self.interaction(self.member('gold')))
        deliver.assert_not_awaited()

    async def test_card_style_from_the_list_and_only_for_master(self):
        master, embed = self.member('master'), discord.Embed(description='<@7>')
        card_style.apply(embed, master)
        self.assertEqual((embed.title, embed.colour), (None, None))
        with self.assertRaises(ValueError):
            card_style.choose(self.member('diamond'), title='night-owl')
        with self.assertRaises(ValueError):
            card_style.choose(master, title='anything else')
        card_style.choose(master, title='night-owl')
        card_style.choose(master, color='red')
        card_style.apply(embed, master)
        self.assertEqual((embed.title, embed.colour.value), ('🦉 Night Owl', 0xE74C3C))
        self.assertEqual(embed.description, '<@7>')
        lost = discord.Embed()
        card_style.apply(lost, self.member('diamond'))
        self.assertIsNone(lost.title)
        self.assertEqual(card_style.choose(master, title=None), {'color': 'red'})
        interaction = self.interaction(master)
        with patch('services.profile_directory_service.sync_card', AsyncMock()) as sync:
            await rank_perks_ui.StyleView(master).save(interaction, 'title', 'explorer')
        sync.assert_awaited_once_with(self.guild, 7)
        self.assertIn('Explorer', interaction.response.edit_message.await_args.kwargs['content'])
        ident = 282135683383033999
        db.set_setting(card_style.key(1, ident), '{"title": "explorer"}')
        with db.connect() as conn:
            member_erasure._erase(conn, member_erasure.Person(ident))
        self.assertEqual(card_style.load(1, ident), {})

    def test_lists_fit_a_discord_menu(self):
        self.assertEqual(len(card_style.TITLES), 20)
        for item in (*rank_perks_ui.StyleView(self.member('master')).children,):
            self.assertLessEqual(len(item.options), 25)
            item.to_component_dict()


class StartButtonTests(unittest.TestCase):
    def test_only_links_to_existing_channels(self):
        with patch('services.community_structure_service.channel_link',
                   side_effect=lambda guild, name: '<#55>' if name == 'applications' else f'#{name}'):
            view = start_buttons.view(SimpleNamespace(id=1))
        self.assertEqual([(item.label, item.url) for item in view.children],
                         [('Join as a Streamer', 'https://discord.com/channels/1/55')])
        with patch('services.community_structure_service.channel_link', side_effect=lambda guild, name: f'#{name}'):
            self.assertIsNone(start_buttons.view(SimpleNamespace(id=1)))


if __name__ == '__main__':
    unittest.main()
