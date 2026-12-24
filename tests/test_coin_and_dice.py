"""#coin-and-dice in 🎲 MINIGAMES (owner 2026-12-24); no Discord login."""
import random
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import coin_and_dice as cog
from database import db
from services import coin_and_dice as game


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        game._pressed.clear()
        self.guild = SimpleNamespace(id=1)
        self.edits, self.edit_error = [], None

    def interaction(self, message_id, member_id=7):
        def partial(ident):
            async def edit(**kwargs):
                if self.edit_error:
                    raise self.edit_error
                self.edits.append((ident, kwargs))
            return SimpleNamespace(edit=edit)
        return SimpleNamespace(
            guild=self.guild, user=SimpleNamespace(id=member_id, mention=f'<@{member_id}>'),
            channel=SimpleNamespace(get_partial_message=partial),
            response=SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=message_id))))


class ResultTests(Base):
    def test_every_side_comes_up(self):
        rng = random.Random(1)
        coins = {game.result(game.COIN, '<@7>', rng) for _ in range(100)}
        self.assertEqual(coins, {('🪙 <@7> flipped a coin: **Heads**', 'heads'),
                                 ('🪙 <@7> flipped a coin: **Tails**', 'tails')})
        dice = {game.result(game.ONE_DIE, '<@7>', rng) for _ in range(300)}
        self.assertEqual(dice, {(f'🎲 <@7> rolled a **{side}**', f'die-{side}') for side in range(1, 7)})

    def test_two_dice_show_both_numbers_the_sum_and_doubles(self):
        rng, pairs = random.Random(1), set()
        for _ in range(1500):
            text, picture = game.result(game.TWO_DICE, '<@7>', rng)
            first, second, total = map(int, re.findall(r'\*\*(\d+)\*\*', text))
            self.assertEqual(first + second, total)
            self.assertEqual('Doubles!' in text, first == second)
            self.assertEqual(picture, f'dice-{first}-{second}')
            pairs.add((first, second))
        self.assertEqual(len(pairs), 36)

    def test_every_result_has_its_picture(self):
        sides = range(1, 7)
        self.assertEqual({path.stem for path in game.PICTURES.glob('*.webp')},
                         {'heads', 'tails'} | {f'die-{a}' for a in sides} | {f'dice-{a}-{b}' for a in sides for b in sides})


class PlayTests(Base):
    async def test_result_is_public_with_buttons_and_pings_nobody(self):
        press = self.interaction(100)
        await game.play(press, game.COIN)
        kwargs = press.response.send_message.await_args.kwargs
        self.assertNotIn('ephemeral', kwargs)
        self.assertIsInstance(kwargs['view'], game.PlayView)
        self.assertIn(kwargs['file'].filename, ('heads.webp', 'tails.webp'))
        self.assertFalse(kwargs['allowed_mentions'].users)
        self.assertEqual(self.edits, [])

    async def test_only_the_newest_result_keeps_its_buttons(self):
        await game.play(self.interaction(100, 7), game.COIN)
        await game.play(self.interaction(102, 8), game.ONE_DIE)
        self.assertEqual(self.edits, [(100, {'view': None})])
        # An answer that arrives late does not take the buttons off the newer one.
        await game.play(self.interaction(101, 9), game.TWO_DICE)
        self.assertEqual(self.edits[-1], (101, {'view': None}))
        self.assertEqual(db.get_setting(game.last_key(self.guild)), '102')

    async def test_deleted_result_does_not_stop_the_game(self):
        await game.play(self.interaction(100, 7), game.COIN)
        self.edit_error = discord.NotFound(SimpleNamespace(status=404, reason='gone'), 'gone')
        await game.play(self.interaction(101, 8), game.COIN)
        self.assertEqual(db.get_setting(game.last_key(self.guild)), '101')

    async def test_short_pause_per_member_is_answered_privately(self):
        clock = SimpleNamespace(monotonic=MagicMock(side_effect=[10.0, 11.0, 11.0, 13.0]))
        with patch.object(game, 'time', clock):  # Not the real clock: asyncio reads it too.
            await game.play(self.interaction(100, 7), game.COIN)
            early = self.interaction(101, 7)
            await game.play(early, game.COIN)
            self.assertTrue(early.response.send_message.await_args.kwargs['ephemeral'])
            for message_id, member_id in ((102, 8), (103, 7)):
                press = self.interaction(message_id, member_id)
                await game.play(press, game.COIN)
                self.assertNotIn('ephemeral', press.response.send_message.await_args.kwargs)

    async def test_buttons_are_persistent_and_start_their_game(self):
        bot = MagicMock()
        await cog.setup(bot)
        view = bot.add_view.call_args.args[0]
        self.assertTrue(view.is_persistent())
        with patch.object(game, 'play', AsyncMock()) as play:
            for button in view.children:
                await button.callback(None)
        self.assertEqual([(b.label, c.args[1]) for b, c in zip(view.children, play.await_args_list)],
                         [('Flip a Coin', game.COIN), ('Roll 1 Die', game.ONE_DIE), ('Roll 2 Dice', game.TWO_DICE)])


class SetupTests(Base):
    async def test_rules_are_posted_once_with_buttons(self):
        post = AsyncMock()

        async def store(_target, *, setting_key, **_kwargs):
            db.set_setting(setting_key, '5')
        post.side_effect = store
        with patch('services.server_service.upsert_fixed_message', post):
            with patch('services.counting.channel', return_value=None):
                self.assertFalse(await game.publish(self.guild))
            with patch('services.counting.channel', return_value=object()):
                changed, failed = [], []
                await game.ensure(self.guild, changed, failed)
                await game.ensure(self.guild, changed, failed)
        self.assertEqual((len(changed), failed, post.await_count), (1, [], 1))
        self.assertIsInstance(post.await_args.kwargs['view'], game.PlayView)
        self.assertTrue(post.await_args.kwargs['pin'])

    async def test_failed_post_is_reported_and_retried(self):
        error = discord.HTTPException(SimpleNamespace(status=500, reason='down'), 'down')
        with patch('services.counting.channel', return_value=object()), \
             patch('services.server_service.upsert_fixed_message', AsyncMock(side_effect=error)):
            changed, failed = [], []
            await game.ensure(self.guild, changed, failed)
        self.assertEqual((changed, len(failed)), ([], 1))
        self.assertIsNone(db.get_setting(game.hash_key(self.guild)))
