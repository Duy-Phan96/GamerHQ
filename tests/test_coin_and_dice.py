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


def http_error(kind=discord.HTTPException, status=500):
    return kind(SimpleNamespace(status=status, reason='test'), 'test')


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
        self.posts, self.send_error = [], None

        async def send(content, **kwargs):
            if self.send_error:
                raise self.send_error
            self.posts.append((content, kwargs))
            return SimpleNamespace(jump_url=f'https://discord.com/channels/1/50/{100 + len(self.posts)}')
        self.thread = SimpleNamespace(id=50, parent_id=5, send=send)
        self.from_rules = AsyncMock(return_value=self.thread)
        self.channel = SimpleNamespace(id=5, create_thread=AsyncMock(return_value=self.thread),
                                       get_partial_message=lambda _ident: SimpleNamespace(create_thread=self.from_rules),
                                       permissions_for=lambda _me: self.rights, overwrites={'everyone': 'kept'},
                                       overwrites_for=lambda _me: discord.PermissionOverwrite(send_messages=True))
        self.rights = discord.Permissions(create_public_threads=True, send_messages_in_threads=True)
        self.guild = SimpleNamespace(id=1, me='bot', get_thread=lambda ident: self.thread if ident == 50 else None,
                                     fetch_channel=AsyncMock(side_effect=http_error(discord.NotFound, 404)))
        db.set_setting(game.message_key(self.guild), '40')
        channel = patch('services.counting.channel', side_effect=lambda *_args: self.channel)
        channel.start()
        self.addCleanup(channel.stop)

    def interaction(self, member_id=7, *, at=NOW, private=False):
        return SimpleNamespace(
            guild=self.guild, user=SimpleNamespace(id=member_id, mention=f'<@{member_id}>'),
            created_at=datetime.fromtimestamp(at, timezone.utc),
            message=SimpleNamespace(flags=SimpleNamespace(ephemeral=private)),
            edit_original_response=AsyncMock(),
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
                         ['Flip a Coin', 'Roll 1 Die', 'Roll 2 Dice', 'Get Link'])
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
        bot.add_cog = AsyncMock()
        await cog.setup(bot)
        view = bot.add_view.call_args.args[0]
        bot.add_dynamic_items.assert_called_once_with(game.ShareButton)
        self.assertTrue(view.is_persistent())
        with patch.object(game, 'play', AsyncMock()) as play:
            for button in view.children:
                await button.callback(None)
        self.assertEqual([(b.label, c.args[1]) for b, c in zip(view.children, play.await_args_list)],
                         [('Flip a Coin', game.COIN), ('Roll 1 Die', game.ONE_DIE), ('Roll 2 Dice', game.TWO_DICE)])

    async def test_commands_start_the_same_private_games(self):
        group = cog.CoinAndDice.roll
        self.assertTrue(group.guild_only)
        self.assertEqual({command.name for command in group.commands}, {'dice1', 'dice2', 'coin'})
        for name, picture in (('dice1', 'die-'), ('dice2', 'dice-'), ('coin', ('heads', 'tails'))):
            press = self.interaction()
            press.message = None  # A slash command has no message.
            await group.get_command(name).callback(cog.CoinAndDice(), press)
            kwargs = press.response.send_message.await_args.kwargs
            self.assertTrue(kwargs['ephemeral'])
            self.assertTrue(kwargs['file'].filename.startswith(picture))
            self.assertIn(f'`/roll {name}`', game.intro_text())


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
        self.assertNotIn('view', kwargs)
        self.assertEqual(len(press.response.edit_message.await_args.kwargs['view'].children), 3)  # No second share.
        self.assertIn('https://discord.com/channels/1/50/101', press.edit_original_response.await_args.kwargs['content'])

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
        self.send_error = http_error()
        await game.share(press, token)
        self.assertEqual(len(press.edit_original_response.await_args.kwargs['view'].children), 4)
        self.send_error = None
        await game.share(self.interaction(), token)
        self.assertEqual(len(self.posts), 1)

    async def test_all_links_use_one_thread_under_the_rules(self):
        await game.share(self.interaction(7), await self.roll(7))
        await game.share(self.interaction(8), await self.roll(8))
        self.from_rules.assert_awaited_once()
        self.channel.create_thread.assert_not_awaited()
        self.assertEqual(len(self.posts), 2)

    async def test_bot_allows_itself_threads_on_the_read_only_board(self):
        # Found on Staging: the board denies threads for everyone, the bot included.
        self.rights = discord.Permissions(send_messages=True)
        with patch('services.channel_change_service.edit', AsyncMock()) as edit:
            await game.share(self.interaction(), await self.roll())
        overwrites = edit.await_args.kwargs['overwrites']
        self.assertEqual(overwrites, {'everyone': 'kept', 'bot': discord.PermissionOverwrite(
            send_messages=True, create_public_threads=True, send_messages_in_threads=True)})
        self.assertEqual(len(self.posts), 1)

    async def test_deleted_thread_is_replaced(self):
        db.set_setting(game.thread_key(self.guild), '49')
        self.from_rules.side_effect = http_error()  # The rules cannot hold another one.
        await game.share(self.interaction(), await self.roll())
        self.channel.create_thread.assert_awaited_once()
        self.assertEqual(db.get_setting(game.thread_key(self.guild)), '50')

    async def test_without_the_channel_the_roll_is_kept(self):
        token, press, self.channel = await self.roll(), self.interaction(), None
        await game.share(press, token)
        self.assertIn(token, game._rolls)
        self.assertIn('try again', press.edit_original_response.await_args.kwargs['content'])


def press_picture(text):
    first, second, _total = re.findall(r'\*\*(\d+)\*\*', text)
    return f'dice-{first}-{second}.webp'


class SetupTests(Base):
    def setUp(self):
        super().setUp()
        db.set_setting(game.message_key(self.guild), '')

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
        error = http_error()
        with patch('services.counting.channel', return_value=object()), \
             patch('services.onboarding_service.set_read_only', AsyncMock()), \
             patch('services.server_service.upsert_fixed_message', AsyncMock(side_effect=error)):
            changed, failed = [], []
            await game.ensure(self.guild, changed, failed)
        self.assertEqual((changed, len(failed)), ([], 1))
        self.assertIsNone(db.get_setting(game.hash_key(self.guild)))
