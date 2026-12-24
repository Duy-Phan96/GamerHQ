"""#counting in 🎲 MINIGAMES (owner 2026-12-24); no Discord login."""
import asyncio
import random
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cogs.minigames import Minigames
from database import db
from services import counting

BOT_ID = 99
NOW = int(datetime(2026, 12, 24, 0, 0, 30, tzinfo=timezone.utc).timestamp())


class Channel:
    __class__ = discord.TextChannel

    def __init__(self, guild, ident=50):
        self.guild, self.id, self.mention = guild, ident, f'<#{ident}>'
        self.sent, self.messages, self.last_message_id = [], [], None
        self.fail = False

    async def send(self, content=None, **kwargs):
        if self.fail:
            raise discord.HTTPException(SimpleNamespace(status=500, reason='down'), 'down')
        self.sent.append(content)
        self.kwargs = kwargs
        return SimpleNamespace(id=10_000 + len(self.sent))

    async def history(self, *, limit, after, before, oldest_first):
        assert oldest_first and limit is None
        for message in list(self.messages):
            if message.id > after.id and (before is None or message.id < before.id):
                yield message


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db')
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.guild, self.channel = self.make_guild(1, 50)
        self.bot = SimpleNamespace(
            intents=SimpleNamespace(message_content=True), user=SimpleNamespace(id=BOT_ID), guilds=[self.guild],
            get_guild=lambda ident: next((g for g in self.bot.guilds if g.id == ident), None))
        self.cog = Minigames(self.bot)
        self.ident = 100

    def make_guild(self, ident, channel_id):
        guild = SimpleNamespace(id=ident)
        channel = Channel(guild, channel_id)
        guild.get_channel = lambda wanted: channel if wanted == channel.id else None
        db.set_setting(f'managed_channel:{ident}:counting', channel_id)
        return guild, channel

    def message(self, author, content, at=None, channel=None, bot=False):
        self.ident += 1
        channel = channel or self.channel
        # Ten seconds apart unless a test says otherwise.
        at = NOW + self.ident * 10 if at is None else at
        message = SimpleNamespace(
            id=self.ident, guild=channel.guild, channel=channel, content=content, webhook_id=None,
            type=discord.MessageType.default, created_at=datetime.fromtimestamp(at, timezone.utc),
            author=SimpleNamespace(id=author, bot=bot, mention=f'<@{author}>'),
            add_reaction=AsyncMock(), to_reference=lambda **_: None)
        channel.messages.append(message)
        channel.last_message_id = message.id
        return message

    async def say(self, author, content, **kwargs):
        message = self.message(author, content, **kwargs)
        await self.cog.on_message(message)
        return message

    def state(self, guild=None):
        return counting.load(guild or self.guild)

    def set_count(self, count, member=1):
        counting.save(self.guild, {**self.state(), 'count': count, 'member': member, 'seen': self.ident, 'best': count})


class GameTests(Base):
    async def test_members_count_up_and_chat_is_ignored(self):
        first = await self.say(1, '1')
        await self.say(3, 'nice, 7 to go')
        await self.say(2, ' 2 ')
        first.add_reaction.assert_awaited_once_with('✅')
        self.assertEqual((self.state()['count'], self.state()['member']), (2, 2))
        self.assertEqual(self.channel.sent, [])

    async def test_wrong_number_starts_over(self):
        await self.say(1, '1')
        await self.say(2, '2')
        await self.say(1, '4')
        self.assertEqual(self.state()['count'], 0)
        self.assertIn('<@1> wrote **4**, but **3** was next', self.channel.sent[0])
        self.assertIn('Record: 2', self.channel.sent[0])
        self.assertFalse(self.channel.kwargs['allowed_mentions'].users)
        await self.say(1, '1')  # The same member may start the next round.
        self.assertEqual(self.state()['count'], 1)

    async def test_twice_in_a_row_starts_over(self):
        await self.say(1, '1')
        await self.say(1, '2')
        self.assertEqual(self.state()['count'], 0)
        self.assertIn('counted twice in a row', self.channel.sent[0])

    async def test_same_number_at_the_same_time_is_no_mistake(self):
        await self.say(1, '1', at=NOW)
        late = await self.say(2, '1', at=NOW + 2)
        late.add_reaction.assert_awaited_once_with('⏱️')
        self.assertEqual((self.state()['count'], self.channel.sent), (1, []))
        await self.say(3, '1', at=NOW + 60)
        self.assertEqual(self.state()['count'], 0)

    async def test_wrong_start_is_only_hinted(self):
        message = await self.say(1, '58')
        message.add_reaction.assert_awaited_once_with('1️⃣')
        self.assertEqual(self.channel.sent, [])

    async def test_goal_celebrates_tells_staff_and_starts_a_new_round(self):
        self.set_count(counting.GOAL - 1)
        with patch('services.server_log_service.emit', AsyncMock()) as emit:
            message = await self.say(2, '1000')
        self.assertIn('The community gets a gift', self.channel.sent[0])
        self.assertEqual(emit.await_args.args[1], f'counting-goal:{message.id}')
        self.assertEqual((self.state()['count'], self.state()['best']), (0, counting.GOAL))

    async def test_failed_discord_reply_keeps_the_result(self):
        self.set_count(5)
        self.channel.fail = True
        await self.say(2, '9')
        self.assertEqual(self.state()['count'], 0)

    async def test_deleted_or_edited_last_number_is_said_once(self):
        await self.say(1, '1')
        last = await self.say(2, '2')
        event = SimpleNamespace(guild_id=1, channel_id=50, message_id=last.id, data={'content': '2'})
        await self.cog.on_raw_message_edit(event)  # unchanged number
        self.assertEqual(self.channel.sent, [])
        event.data = {'content': '9'}
        await self.cog.on_raw_message_edit(event)
        await self.cog.on_raw_message_delete(event)
        self.assertEqual(len(self.channel.sent), 1)
        self.assertIn('**3** is next', self.channel.sent[0])

    async def test_other_channels_and_guilds_stay_separate(self):
        other, other_channel = self.make_guild(2, 60)
        self.bot.guilds.append(other)
        await self.say(1, '1')
        await self.say(1, '1', channel=other_channel)
        await self.say(2, '2')
        await self.say(5, '9', channel=Channel(self.guild, 51))
        self.assertEqual((self.state()['count'], self.state(other)['count']), (2, 1))

    async def test_paused_without_message_text(self):
        self.bot.intents.message_content = False
        await self.say(1, '1')
        self.assertEqual(self.state()['seen'], 0)
        self.assertIn('not open yet', counting.intro_text(False))


class OfflineTests(Base):
    async def test_numbers_written_while_the_bot_was_offline_count(self):
        await self.say(1, '1')
        self.cog = Minigames(self.bot)  # restart
        self.message(2, '2')
        self.message(BOT_ID, 'deploy notice', bot=True)
        self.message(1, '3')
        await self.say(2, '4')
        self.assertEqual((self.state()['count'], self.channel.sent), (4, []))

    async def test_reconnect_reads_missed_numbers(self):
        await self.say(1, '1')
        self.message(2, '2')
        await self.cog.on_ready()
        await self.say(1, '3')
        self.assertEqual(self.state()['count'], 3)

    async def test_first_start_ignores_older_messages(self):
        self.message(1, '40')
        await self.say(2, '1')
        self.assertEqual((self.state()['count'], self.channel.sent), (1, []))

    async def test_quick_messages_keep_their_order(self):
        messages = [self.message(1 + index % 2, str(index + 1)) for index in range(6)]
        await asyncio.gather(*(self.cog.on_message(message) for message in messages))
        self.assertEqual((self.state()['count'], self.channel.sent), (6, []))


class BotTurnTests(Base):
    def test_three_turns_per_day_inside_the_window(self):
        state = self.state()
        self.assertTrue(counting.plan_turns(state, NOW, random.Random(1)))
        hours = [datetime.fromtimestamp(turn, timezone.utc).hour for turn in state['turns']]
        self.assertEqual(len(hours), 3)
        self.assertTrue(all(8 <= hour < 22 for hour in hours))
        self.assertEqual(hours, sorted(hours))
        self.assertFalse(counting.plan_turns(state, NOW + 3600))
        self.assertTrue(counting.plan_turns(state, NOW + 86400))

    async def test_bot_counts_when_due_and_never_twice_in_a_row(self):
        counting.plan_turns(state := {**self.state(), 'count': 4, 'member': 1}, NOW, random.Random(1))
        counting.save(self.guild, state)
        first, second, _ = state['turns']
        self.assertIsNone(await counting.take_turn(self.channel, BOT_ID, first - 1))
        self.assertEqual(await counting.take_turn(self.channel, BOT_ID, first), 5)
        self.assertEqual(self.channel.sent, ['5'])
        self.assertIsNone(await counting.take_turn(self.channel, BOT_ID, second))
        await self.say(1, '6')
        self.assertEqual(await counting.take_turn(self.channel, BOT_ID, second + 60), 7)
        self.assertIsNone(await counting.take_turn(self.channel, BOT_ID, second + 120))

    async def test_failed_turn_gives_the_number_back(self):
        counting.plan_turns(state := {**self.state(), 'count': 4, 'member': 1}, NOW)
        counting.save(self.guild, state)
        self.channel.fail = True
        self.assertIsNone(await counting.take_turn(self.channel, BOT_ID, state['turns'][0]))
        self.assertEqual((self.state()['count'], self.state()['member']), (4, 1))
        self.assertEqual(len(self.state()['turns']), 2)

    async def test_the_winning_number_is_left_to_a_member(self):
        counting.plan_turns(state := {**self.state(), 'count': counting.GOAL - 1, 'member': 1}, NOW)
        counting.save(self.guild, state)
        self.assertIsNone(await counting.take_turn(self.channel, BOT_ID, state['turns'][-1]))


class ChannelTextTests(Base):
    async def test_rules_are_posted_once_and_follow_the_switch(self):
        with patch('services.server_service.upsert_fixed_message', AsyncMock()) as upsert:
            db.set_setting(counting.message_key(self.guild), 1)
            self.assertTrue(await counting.publish(self.guild, self.bot))
            self.assertFalse(await counting.publish(self.guild, self.bot))
            self.assertTrue(upsert.await_args.kwargs['pin'])
            self.bot.intents.message_content = False
            self.assertTrue(await counting.publish(self.guild, self.bot))
            self.assertIn('not open yet', upsert.await_args.kwargs['content'])

    async def test_apply_template_reports_the_missing_switch(self):
        self.bot.intents.message_content = False
        failed = []
        with (patch.object(counting, 'publish', AsyncMock(return_value=True)),
              patch('services.channel_layout.place_new', AsyncMock())):
            await counting.ensure(self.guild, self.bot, [], failed)
        self.assertEqual(failed, [counting.PORTAL_HINT])


class BotIntentTests(unittest.IsolatedAsyncioTestCase):
    def intent(self, **flags):
        from bot import GamerHQBot
        bot = object.__new__(GamerHQBot)
        bot._application = SimpleNamespace(flags=discord.ApplicationFlags(**flags))
        bot._connection = SimpleNamespace(_intents=discord.Intents.default())
        bot._use_message_content_if_allowed()
        return bot._connection._intents.message_content

    def test_message_text_is_requested_only_when_the_portal_allows_it(self):
        # Asking without the portal switch would stop the bot from connecting at all.
        self.assertFalse(self.intent())
        self.assertFalse(self.intent(gateway_guild_members_limited=True))
        self.assertTrue(self.intent(gateway_message_content_limited=True))
        self.assertTrue(self.intent(gateway_message_content=True))

    async def test_the_real_connection_uses_the_changed_intents(self):
        from bot import GamerHQBot
        bot = GamerHQBot()
        self.assertFalse(bot.intents.message_content)
        bot._application = SimpleNamespace(flags=discord.ApplicationFlags(gateway_message_content_limited=True))
        bot._use_message_content_if_allowed()
        self.assertTrue(bot.intents.message_content)
        self.assertIsNone(bot.help_command)


if __name__ == '__main__':
    unittest.main()
