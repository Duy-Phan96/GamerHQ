"""Say Hi from member cards: limits, switch and private delivery."""
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import contact_switch, say_hi

NOW = 1_798_538_400


def person(member_id, *, bot=False, timed_out=False):
    result = MagicMock(spec=discord.Member, id=member_id, bot=bot, display_name=f"M*{member_id}")
    result.is_timed_out.return_value = timed_out
    result.send = AsyncMock()
    return result


class SayHiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = patch.object(db, "DB_PATH", Path(self.temp.name) / "test.db")
        path.start()
        self.addCleanup(path.stop)
        db.init_db()
        thawed = patch.object(contact_switch, "MEMBER_CARDS", True)  # frozen since 2026-12-30, code kept
        thawed.start()
        self.addCleanup(thawed.stop)
        contact_switch.set_available(100, True)
        self.people = {i: person(i) for i in range(1, 9)}
        self.people[9] = person(9, bot=True)
        self.guild = SimpleNamespace(id=100, name="GamerHQ",
                                     fetch_member=AsyncMock(side_effect=lambda i: self.people[i]))

    async def hi(self, sender, recipient, now=NOW):
        await say_hi.send(self.guild, self.people[sender], recipient, now=now)

    async def test_message_names_the_sender_and_pings_nobody(self):
        await self.hi(1, 2)
        call = self.people[2].send.await_args
        self.assertIn("**M\\*1** (<@1>) says hi", call.args[0])
        self.assertEqual([item.url for item in call.kwargs["view"].children], ["https://discord.com/users/1"])
        self.assertEqual(call.kwargs["allowed_mentions"].to_dict(), {"parse": []})

    async def test_limits_start_again_the_next_day(self):
        await self.hi(1, 2)
        with self.assertRaisesRegex(say_hi.SayHiError, "already said hi"):
            await self.hi(1, 2)
        await self.hi(2, 1)  # saying hi back is its own message
        for recipient in range(3, 7):
            await self.hi(1, recipient)
        with self.assertRaisesRegex(say_hi.SayHiError, "5 members a day"):
            await self.hi(1, 7)
        await self.hi(1, 2, NOW + 86400)
        self.assertEqual(self.people[2].send.await_count, 2)
        self.people[7].send.assert_not_awaited()

    async def test_refusals_send_nothing(self):
        say_hi.set_enabled(100, 2, False)
        self.people[3].is_timed_out.return_value = True
        for sender, recipient, reason in ((1, 2, "turned Say Hi messages off"), (3, 1, "timeout"), (1, 9, "Bots")):
            with self.assertRaisesRegex(say_hi.SayHiError, reason):
                await self.hi(sender, recipient)
            self.people[recipient].send.assert_not_awaited()
        say_hi.set_enabled(100, 2, True)
        contact_switch.set_available(100, False)
        with self.assertRaisesRegex(say_hi.SayHiError, "not enabled"):
            await self.hi(1, 2)
        self.people[2].send.assert_not_awaited()
        contact_switch.set_available(100, True)
        await self.hi(1, 2)

    async def test_closed_private_messages_are_explained(self):
        self.people[2].send.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="x"), "closed")
        with self.assertRaisesRegex(say_hi.SayHiError, "nothing was sent"):
            await self.hi(1, 2)

    async def test_own_card_switches_the_messages(self):
        match = say_hi.SayHiButton.__discord_ui_compiled_template__.fullmatch("gamerhq:say-hi:1")
        item = await say_hi.SayHiButton.from_custom_id(None, None, match)
        interaction = SimpleNamespace(guild=self.guild, user=self.people[1], response=SimpleNamespace(
            send_message=AsyncMock(), edit_message=AsyncMock()))
        await item.callback(interaction)
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        view = kwargs["view"]
        self.assertEqual(view.hi.label, "Turn Say Hi Off")
        await view.hi.callback(interaction)
        self.assertFalse(say_hi.enabled(100, 1))
        self.assertEqual(view.hi.label, "Turn Say Hi On")
        self.assertIn("**off**", interaction.response.edit_message.await_args.kwargs["content"])
        self.people[1].send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
