from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import progression_board as board

ADMIN = 7


def config(leaderboard=True):
    return {
        "xpSources": {
            "voice": {"enabled": True, "xp": 5, "windowMinutes": 10, "dailyCap": 180},
            "chat": {"enabled": False, "xp": 3, "cooldownMinutes": 5, "dailyCap": 120},
            "lfgParticipation": {"enabled": True, "xp": 25, "dailyCap": 125},
        },
        "rewards": [
            {"id": "b", "name": "Bronze", "enabled": True, "trigger": {"type": "level", "level": 1},
             "grants": [{"type": "role", "roleId": 11}]},
            {"id": "s", "name": "Silver", "enabled": True, "trigger": {"type": "level", "level": 5},
             "grants": [{"type": "role", "roleId": 12}]},
        ],
        "leaderboard": {"enabled": leaderboard},
    }


def entries(count=3, name="Player"):
    return [{"rank": i + 1, "memberId": str(10**17 + i), "displayName": f"{name}{i}", "level": 9, "totalXp": 2000 - i}
            for i in range(count)]


class RenderTests(unittest.TestCase):
    def test_board_shows_sources_ranks_and_opt_in_rows_without_ids(self):
        text = board.render(config(), {"enabled": True, "entries": entries()}, now=100)
        self.assertTrue(text.startswith(board.HEADER))
        self.assertIn("Voice chat with other members: 5 XP per 10 active minutes (max 180 XP/day)", text)
        self.assertIn("Completing an LFG session: 25 XP (max 125 XP/day)", text)
        everything = config()
        everything["xpSources"]["chat"]["enabled"] = True
        everything["xpSources"]["tournamentWin"] = {"enabled": True, "xp": 100}
        promised = board.render(everything, {"enabled": False})
        self.assertNotIn("Chat", promised)
        self.assertNotIn("ournament", promised)
        self.assertIn("• Silver — Level 5", text)
        self.assertIn("**#1** Player0 — Level 9 · 2,000 XP", text)
        self.assertNotIn(str(10**17), text)
        self.assertIn("<t:100:R>", text)

    def test_disabled_leaderboard_and_empty_states(self):
        self.assertIn("currently disabled", board.render(config(False), {"enabled": False}))
        self.assertIn("No members have joined", board.render(config(), {"enabled": True, "entries": []}))
        paused = board.render({"xpSources": {}}, {"enabled": False})
        self.assertIn("XP sources are currently paused.", paused)
        self.assertNotIn("## Ranks", paused)

    def test_names_cannot_mention_and_text_fits_discord(self):
        text = board.render(config(), {"enabled": True, "entries": entries(10, "@everyone" + "x" * 200)})
        self.assertNotIn("@everyone", text)
        self.assertLessEqual(len(text), 2000)
        self.assertTrue(text.rstrip().splitlines()[-1].startswith("-# Updated"))


class BuildTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self, cfg, enabled=True):
        calls = AsyncMock(side_effect=lambda **kw: {"config": cfg} if kw["contract_id"] == "progression.get-config.v1"
                          else {"enabled": True, "entries": entries(1)})
        return SimpleNamespace(status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=enabled, running=True)),
                               call_management=calls)

    async def test_leaderboard_is_read_with_confirming_admin_as_actor(self):
        rt = self.runtime(config())
        text = await board.build(rt, SimpleNamespace(id=1), ADMIN)
        call = rt.call_management.await_args_list[1].kwargs
        self.assertEqual((call["contract_id"], call["actor_id"], call["payload"]), (board.LEADERBOARD_API, ADMIN, {"limit": 10}))
        self.assertIn("Player0", text)

    async def test_disabled_leaderboard_is_not_queried_and_disabled_skill_fails(self):
        rt = self.runtime(config(False))
        await board.build(rt, SimpleNamespace(id=1), ADMIN)
        self.assertEqual(rt.call_management.await_count, 1)
        with self.assertRaises(ValueError):
            await board.build(self.runtime(config(), enabled=False), SimpleNamespace(id=1), ADMIN)


class ChannelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "t.db")
        self.patch.start()
        db.init_db()
        self.guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def channel(self, ident=50, allowed=True):
        channel = MagicMock(spec=discord.TextChannel)
        channel.id, channel.guild = ident, self.guild
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True,
            read_message_history=True, manage_messages=allowed)
        return channel

    def test_requires_text_channel_and_permissions(self):
        self.assertIs(board.check_channel(self.guild, self.channel()).id, 50)
        with self.assertRaises(ValueError):
            board.check_channel(self.guild, self.channel(allowed=False))
        with self.assertRaises(ValueError):
            board.check_channel(self.guild, SimpleNamespace(id=1, guild=self.guild))
        other = self.channel()
        other.guild = SimpleNamespace(id=2)
        with self.assertRaises(ValueError):
            board.check_channel(self.guild, other)

    async def test_publish_stores_channel_and_blocks_second_channel(self):
        message = SimpleNamespace(id=500)
        with patch("services.server_service.upsert_fixed_message", new=AsyncMock(return_value=message)) as upsert:
            db.set_setting(board.MESSAGE_KEY, "500")
            await board.publish(self.guild, self.channel(), board.HEADER + "x")
        kwargs = upsert.await_args.kwargs
        self.assertEqual((kwargs["setting_key"], kwargs["pin"]), (board.MESSAGE_KEY, True))
        self.assertIs(kwargs["recover_match"], board.is_board)
        self.assertEqual(board.stored_channel_id(), 50)
        with self.assertRaises(ValueError):
            board.check_channel(self.guild, self.channel(51))
        board.clear_mapping()
        self.assertIsNone(board.stored_channel_id())
        self.assertEqual(board.check_channel(self.guild, self.channel(51)).id, 51)

    def test_only_bot_owned_board_messages_are_recoverable(self):
        def message(author, content):
            return SimpleNamespace(guild=self.guild, author=SimpleNamespace(id=author), content=content)
        self.assertTrue(board.is_board(message(99, board.HEADER + "rest")))
        self.assertFalse(board.is_board(message(5, board.HEADER + "rest")))
        self.assertFalse(board.is_board(message(99, "# Rules\n")))


class AdminFlowTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self):
        return SimpleNamespace(user=SimpleNamespace(id=ADMIN), client=SimpleNamespace(skill_runtime=object()),
            followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    async def test_publish_re_renders_at_confirmation(self):
        from cogs import progression_board as flow
        guild = SimpleNamespace(id=1)
        source = SimpleNamespace(admin_id=ADMIN, config={})
        interaction = self.interaction()
        with patch.object(board, "check_channel"), \
                patch.object(board, "build", new=AsyncMock(return_value="fresh")) as build, \
                patch.object(board, "publish", new=AsyncMock(return_value=SimpleNamespace(jump_url="u"))) as publish, \
                patch.object(flow, "BoardView", return_value=None):
            await flow._publish(interaction, guild, SimpleNamespace(id=50), source)
        build.assert_awaited_once()
        self.assertEqual(publish.await_args.args[2], "fresh")
        interaction.edit_original_response.assert_awaited_once()

    async def test_publish_refusal_posts_nothing(self):
        from cogs import progression_board as flow
        interaction = self.interaction()
        with patch.object(board, "check_channel", side_effect=ValueError("no perms")), \
                patch.object(board, "publish", new=AsyncMock()) as publish:
            await flow._publish(interaction, SimpleNamespace(id=1), None, SimpleNamespace(admin_id=ADMIN, config={}))
        publish.assert_not_awaited()
        self.assertEqual(interaction.followup.send.await_args.args[0], "no perms")
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])


if __name__ == "__main__":
    unittest.main()
