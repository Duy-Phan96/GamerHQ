"""#coin-and-dice in 🎲 MINIGAMES (owner 2026-12-24); no Discord login."""
import random
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import coin_and_dice as cog
from database import db
from services import coin_and_dice as game
from services.onboarding_service import INTERACTIVE_BOARDS

NOW = 1_800_000_000


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        game._rolls.clear()
        game._shared.clear()
        self.guild = SimpleNamespace(id=1)
        self.edits, self.posts, self.edit_error, self.send_error = [], [], None, None

    def interaction(self, member_id=7, *, at=NOW, private=False):
        def partial(ident):
            async def edit(**kwargs):
                if self.edit_error:
                    raise self.edit_error
                self.edits.append((ident, kwargs))
            return SimpleNamespace(edit=edit)

        async def send(content, **kwargs):
            if self.send_error:
                raise self.send_error
            self.posts.append((content, kwargs))
            return SimpleNamespace(id=100 + len(self.posts))
        return SimpleNamespace(
            guild=self.guild, user=SimpleNamespace(id=member_id, mention=f'<@{member_id}>'),
            created_at=datetime.fromtimestamp(at, timezone.utc),
            message=SimpleNamespace(flags=SimpleNamespace(ephemeral=private)),
            channel=SimpleNamespace(get_partial_message=partial, send=send), edit_original_response=AsyncMock(),
            response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()))

    async def roll(self, member_id=7, at=NOW):
        await game.play(self.interaction(member_id, at=at), game.TWO_DICE)
        return next(reversed(game._rolls))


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
    async def test_only_the_member_sees_the_result(self):
        press = self.interaction()
        await game.play(press, game.COIN)
        kwargs = press.response.send_message.await_args.kwargs
        self.assertTrue(kwargs['ephemeral'])
        self.assertIn(kwargs['file'].filename, ('heads.webp', 'tails.webp'))
        self.assertEqual([item.label if isinstance(item, discord.ui.Button) else item.item.label
                          for item in kwargs['view'].children],
                         ['Flip a Coin', 'Roll 1 Die', 'Roll 2 Dice', 'Share Result'])
        self.assertEqual(self.posts, [])

    async def test_playing_again_replaces_the_private_result(self):
        press = self.interaction(private=True)
        await game.play(press, game.ONE_DIE)
        press.response.send_message.assert_not_awaited()
        self.assertEqual(len(press.response.edit_message.await_args.kwargs['attachments']), 1)

    async def test_old_rolls_are_forgotten(self):
        with patch.object(game, 'KEPT_ROLLS', 3):
            first = await self.roll()
            for _ in range(3):
                await self.roll()
        self.assertEqual(len(game._rolls), 3)
        self.assertNotIn(first, game._rolls)

    async def test_buttons_are_persistent_and_start_their_game(self):
        bot = MagicMock()
        await cog.setup(bot)
        view = bot.add_view.call_args.args[0]
        bot.add_dynamic_items.assert_called_once_with(game.ShareButton)
        self.assertTrue(view.is_persistent())
        with patch.object(game, 'play', AsyncMock()) as play:
            for button in view.children:
                await button.callback(None)
        self.assertEqual([(b.label, c.args[1]) for b, c in zip(view.children, play.await_args_list)],
                         [('Flip a Coin', game.COIN), ('Roll 1 Die', game.ONE_DIE), ('Roll 2 Dice', game.TWO_DICE)])


class ShareTests(Base):
    async def test_shared_result_shows_the_time_of_the_roll_and_pings_nobody(self):
        token = await self.roll()
        text = game._rolls[token].text
        press = self.interaction(at=NOW + 500, private=True)
        await game.share(press, token)
        content, kwargs = self.posts[0]
        self.assertEqual(content, f'{text}\n-# 🕒 <t:{NOW}:D>, <t:{NOW}:T>')
        self.assertEqual(kwargs['file'].filename, press_picture(text))
        self.assertFalse(kwargs['allowed_mentions'].users)
        self.assertEqual(len(press.response.edit_message.await_args.kwargs['view'].children), 3)  # No second share.

    async def test_a_roll_is_shared_once_and_only_by_its_member(self):
        token = await self.roll(7)
        stranger = self.interaction(8)
        await game.share(stranger, token)
        self.assertTrue(stranger.response.send_message.await_args.kwargs['ephemeral'])
        self.assertEqual(self.posts, [])
        await game.share(self.interaction(7), token)
        await game.share(self.interaction(7, at=NOW + 100), token)
        self.assertEqual(len(self.posts), 1)

    async def test_pause_between_two_shared_results_keeps_the_roll(self):
        await game.share(self.interaction(), await self.roll())
        token = await self.roll()
        early = self.interaction(at=NOW + game.SHARE_PAUSE - 1)
        await game.share(early, token)
        self.assertIn(f'<t:{NOW + game.SHARE_PAUSE}:R>', early.response.send_message.await_args.args[0])
        await game.share(self.interaction(at=NOW + game.SHARE_PAUSE), token)
        self.assertEqual(len(self.posts), 2)

    async def test_failed_post_can_be_shared_again(self):
        token, press = await self.roll(), self.interaction()
        self.send_error = discord.HTTPException(SimpleNamespace(status=500, reason='down'), 'down')
        await game.share(press, token)
        self.assertEqual(len(press.edit_original_response.await_args.kwargs['view'].children), 4)
        self.send_error = None
        await game.share(self.interaction(), token)
        self.assertEqual(len(self.posts), 1)

    async def test_only_the_newest_shared_result_keeps_its_buttons(self):
        await game.share(self.interaction(7), await self.roll(7))
        self.edit_error = discord.NotFound(SimpleNamespace(status=404, reason='gone'), 'gone')
        await game.share(self.interaction(8), await self.roll(8))  # The older one was deleted.
        self.edit_error = None
        await game.share(self.interaction(9), await self.roll(9))
        self.assertEqual(self.edits, [(102, {'view': None})])
        # A post that is confirmed late does not take the buttons off the newer one.
        await game._keep_newest_buttons(self.interaction().channel, self.guild, 90)
        self.assertEqual(self.edits[-1], (90, {'view': None}))
        self.assertEqual(db.get_setting(game.last_key(self.guild)), '103')


def press_picture(text):
    first, second, _total = re.findall(r'\*\*(\d+)\*\*', text)
    return f'dice-{first}-{second}.webp'


class SetupTests(Base):
    async def test_rules_are_posted_once_with_buttons(self):
        post = AsyncMock()

        async def store(_target, *, setting_key, **_kwargs):
            db.set_setting(setting_key, '5')
        post.side_effect = store
        with patch('services.server_service.upsert_fixed_message', post):
            with patch('services.counting.channel', return_value=None):
                self.assertFalse(await game.publish(self.guild))
            with patch('services.counting.channel', return_value=object()), \
                 patch('services.onboarding_service.set_read_only', AsyncMock()) as read_only:
                changed, failed = [], []
                await game.ensure(self.guild, changed, failed)
                await game.ensure(self.guild, changed, failed)
        self.assertEqual(read_only.await_count, 2)  # Also corrects an existing writable channel.
        self.assertIn('coin-and-dice', INTERACTIVE_BOARDS)
        self.assertEqual((len(changed), failed, post.await_count), (1, [], 1))
        self.assertIsInstance(post.await_args.kwargs['view'], game.PlayView)
        self.assertTrue(post.await_args.kwargs['pin'])

    def test_preview_names_the_change_only_while_members_can_write(self):
        self.guild.default_role = object()
        for send, lines in ((True, 1), (None, 1), (False, 0)):
            target = SimpleNamespace(overwrites_for=lambda _role, send=send: discord.PermissionOverwrite(send_messages=send))
            with patch('services.counting.channel', return_value=target):
                self.assertEqual(len(game.pending(self.guild)), lines)
        with patch('services.counting.channel', return_value=None):
            self.assertEqual(game.pending(self.guild), [])

    async def test_failed_post_is_reported_and_retried(self):
        error = discord.HTTPException(SimpleNamespace(status=500, reason='down'), 'down')
        with patch('services.counting.channel', return_value=object()), \
             patch('services.onboarding_service.set_read_only', AsyncMock()), \
             patch('services.server_service.upsert_fixed_message', AsyncMock(side_effect=error)):
            changed, failed = [], []
            await game.ensure(self.guild, changed, failed)
        self.assertEqual((changed, len(failed)), ([], 1))
        self.assertIsNone(db.get_setting(game.hash_key(self.guild)))
