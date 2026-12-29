"""Rules of hidden achievements. All names and conditions here are made up for the tests."""
import asyncio
import copy
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import test_counting as counting_fixtures
from cogs.server_management import DeveloperView, PrivateAchievementsModal
from services import private_achievements as private

BERLIN = ZoneInfo('Europe/Berlin')


def item(ident, name, signal):
    return {'id': ident, 'name': name, 'emoji': '🧪', 'description': 'A test hint.', 'xp': 25, 'enabled': True,
            'repeatable': False, 'collectionKind': 'hidden', 'collectionCategory': 'community',
            'condition': {'type': 'external_signal', 'provider': 'minigame', 'signal': signal}}


def rule(on, signal, when, key='{signal}:{guild}:{member}:{id}', provider='minigame', **more):
    return dict(on=on, provider=provider, signal=signal, when=when, key=key, **more)


SAMPLE = {
    'achievements': [item('test-number', 'Test Number', 'test_number'), item('test-mistake', 'Test Mistake', 'test_mistake'),
                     item('test-monster', 'Test Monster', 'test_monster')],
    'notForLegend': ['test-monster'],
    'rules': [rule('number', 'test_number', {'right': True, 'text': '12'}),
              rule('number', 'test_mistake', {'right': False, 'mistake': {'max': 2}}),
              rule('monster', 'test_monster', {'last': True, 'rank': ['B', 'C'], 'damage': {'min': 4}, 'health': 3,
                                               'left': {'min': 0, 'max': 60}, 'hunters': 3})]}


def at(*parts):
    return int(datetime(*parts, tzinfo=BERLIN).timestamp())


class CodeTests(unittest.TestCase):
    def test_code_survives_line_breaks_and_explains_mistakes(self):
        code = private.pack(SAMPLE)
        self.assertEqual(private.unpack(f' {code[:40]}\n{code[40:]}\n'), SAMPLE)
        for broken in ('', 'hello', code[:-8], code[8:]):
            with self.assertRaises(ValueError):
                private.unpack(broken)

    def test_shape(self):
        for change in (lambda data: data.pop('rules'), lambda data: data['achievements'].clear(),
                       lambda data: data['achievements'][0].update(id='test-mistake'),
                       lambda data: data['achievements'][0].update(collectionKind='standard'),
                       lambda data: data['notForLegend'].append('unknown'), lambda data: data['rules'].append({}),
                       lambda data: data['rules'][0].update(on='dream'), lambda data: data['rules'][0].update(minutes=0)):
            data = copy.deepcopy(SAMPLE)
            change(data)
            with self.assertRaises(ValueError):
                private.pack(data)


class RuleTests(unittest.TestCase):
    def use(self, *rules):
        patcher = patch.object(private, 'load', return_value={'rules': list(rules)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_moments_use_local_time_and_one_key_per_day(self):
        self.use(rule('message', 'noon', {'time': ['12:01', '18:02']}, '{signal}:{member}:{day}'),
                 rule('message', 'may', {'date': '05-05'}, '{signal}:{member}:{year}'),
                 rule('event', 'late', {'hour': {'min': 21}}, '{event}:{member}'))
        for month in (2, 7):  # Winter and summer time.
            found = private.at_moment(1, 7, 'message', at(2027, month, 1, 12, 1, 59))
            self.assertEqual([one['dedupeKey'] for one in found], [f'noon:7:2027-0{month}-01'])
        self.assertEqual(private.at_moment(1, 7, 'message', at(2027, 2, 1, 12, 2)), [])
        self.assertEqual([one['dedupeKey'] for one in private.at_moment(1, 7, 'message', at(2027, 5, 5, 18, 2))],
                         ['noon:7:2027-05-05', 'may:7:2027'])
        self.assertEqual(private.at_moment(1, 7, 'event', at(2027, 5, 5, 21, 0), event='e1')[0]['dedupeKey'], 'e1:7')
        self.assertEqual(private.at_moment(1, 7, 'event', at(2027, 5, 5, 20, 59), event='e1'), [])

    def test_an_unknown_fact_never_matches_a_range(self):
        self.assertFalse(private.matches({'when': {'damage': {'min': 1}}}, {}))

    def voice(self, tracker, start, count, present=(7,), alone=()):
        return [one['signal'] for offset in range(count)
                for one in tracker.sample(1, set(present), set(alone), start // 60 + offset)]

    def test_voice_minutes_per_day_in_total_and_in_a_row(self):
        self.use(rule('voice', 'day', {'hour': [10, 11]}, 'd:{member}:{day}', minutes=20),
                 rule('voice', 'total', {'alone': True}, 't:{member}:{minute}', minutes=30, mode='total'),
                 rule('voice', 'streak', {}, 's:{member}:{start}', minutes=50, mode='streak'))
        tracker, start = private.VoiceRules(), at(2027, 2, 2, 10, 0)
        self.assertEqual(self.voice(tracker, start, 19), [])
        self.assertEqual(self.voice(tracker, start + 19 * 60, 21), ['day'])
        self.assertEqual(self.voice(tracker, start + 40 * 60, 1, present=()), [])  # Leaving ends the streak.
        self.assertEqual(self.voice(tracker, start + 41 * 60, 50, alone=(7,)), ['total'])
        self.assertEqual(self.voice(tracker, start + 92 * 60, 5, alone=(7,)), ['streak'])  # One missed tick is fine.
        self.assertEqual(self.voice(tracker, start + 24 * 3600, 20), ['day'])
        tracker.clear_guild(1)
        self.assertEqual(tracker.counts, {})

    def test_without_rules_nothing_is_counted(self):
        self.use()
        tracker = private.VoiceRules()
        self.assertEqual(self.voice(tracker, at(2027, 2, 2, 10, 0), 5), [])
        self.assertEqual(tracker.counts, {})


class OwnerFormTests(counting_fixtures.Base):
    def submit(self, code, *, user=1, enabled=True):
        config = {'revision': 3, 'achievements': []}

        async def call(**kwargs):
            if 'config' in kwargs['payload']:
                config.update(kwargs['payload']['config'])
            return {'config': dict(config)}
        self.runtime = SimpleNamespace(status=AsyncMock(return_value=SimpleNamespace(enabled=enabled)),
                                       call_management=AsyncMock(side_effect=call))
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1, owner_id=1), user=SimpleNamespace(id=user),
            client=SimpleNamespace(skill_runtime=self.runtime), followup=SimpleNamespace(send=AsyncMock()),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()))

        async def run():
            modal = PrivateAchievementsModal()
            modal.code._value = code
            await modal.on_submit(interaction)
        asyncio.run(run())
        sent = interaction.followup.send.await_args or interaction.response.send_message.await_args
        self.assertTrue(sent.kwargs['ephemeral'])
        return sent.args[0]

    def test_stores_rules_and_adds_missing_achievements_without_naming_them(self):
        text = self.submit(private.pack(SAMPLE))
        self.assertIn('3 hidden achievements and 3 rules', text)
        self.assertNotIn('Test Number', text)
        self.assertEqual(private.load(1), SAMPLE)

    def test_refusals_store_nothing(self):
        self.assertIn('Only the server owner', self.submit(private.pack(SAMPLE), user=2))
        self.assertIn('not a complete code', self.submit('abc'))
        self.assertIn('Turn on XP', self.submit(private.pack(SAMPLE), enabled=False))
        self.assertEqual(private.load(1), private.EMPTY)

    def test_owner_menu_offers_it(self):
        async def labels():
            return [child.label for child in DeveloperView(SimpleNamespace(id=1, owner_id=1), 1).children]
        self.assertIn('Private Achievements', asyncio.run(labels()))


if __name__ == '__main__':
    unittest.main()
