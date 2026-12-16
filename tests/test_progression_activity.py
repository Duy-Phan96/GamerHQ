import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs import progression_activity as progression




class ProgressionVoiceEligibilityTests(unittest.TestCase):
    def member(self, member_id, *, bot=False):
        return SimpleNamespace(id=member_id, bot=bot)

    def test_requires_two_humans(self):
        guild = SimpleNamespace(afk_channel=None)
        channel = SimpleNamespace(members=[self.member(1)])
        self.assertEqual(progression.eligible_voice_members(guild, channel), ())

        channel.members.append(self.member(2))
        self.assertEqual(
            tuple(member.id for member in progression.eligible_voice_members(guild, channel)),
            (1, 2),
        )

    def test_bots_do_not_make_voice_eligible(self):
        guild = SimpleNamespace(afk_channel=None)
        channel = SimpleNamespace(members=[self.member(1), self.member(99, bot=True)])
        self.assertEqual(progression.eligible_voice_members(guild, channel), ())

    def test_afk_channel_is_excluded(self):
        channel = SimpleNamespace(members=[self.member(1), self.member(2)])
        guild = SimpleNamespace(afk_channel=channel)
        self.assertEqual(progression.eligible_voice_members(guild, channel), ())


class ProgressionMemberSignalTests(unittest.IsolatedAsyncioTestCase):
    def role(self, role_id):
        return SimpleNamespace(id=role_id)

    def member(self, guild, member_id=42, *, roles=(), premium_since=None):
        return SimpleNamespace(
            id=member_id,
            guild=guild,
            roles=list(roles),
            premium_since=premium_since,
        )

    @patch.object(progression.db, "get_selectable_games")
    def test_booster_transition_emits_stable_public_signal(self, games):
        games.return_value = []
        booster = self.role(5000)
        guild = SimpleNamespace(id=123, premium_subscriber_role=booster)
        before = self.member(guild, roles=[])
        since = datetime(2026, 10, 14, 10, 30, tzinfo=timezone.utc)
        after = self.member(guild, roles=[booster], premium_since=since)

        payloads = progression.progression_member_signals(before, after, now=999)

        self.assertEqual(len(payloads), 1)
        payload = payloads[0]
        self.assertEqual(payload["provider"], "discord")
        self.assertEqual(payload["signal"], "server_boosted")
        self.assertEqual(payload["memberId"], 42)
        self.assertEqual(payload["occurredAt"], int(since.timestamp()))
        self.assertEqual(
            payload["dedupeKey"],
            f"discord:server_boosted:123:42:{int(since.timestamp())}",
        )

    @patch.object(progression.db, "get_selectable_games")
    def test_non_booster_member_update_emits_no_booster_signal(self, games):
        games.return_value = []
        booster = self.role(5000)
        other = self.role(6000)
        guild = SimpleNamespace(id=123, premium_subscriber_role=booster)
        before = self.member(guild, roles=[])
        after = self.member(guild, roles=[other])

        self.assertEqual(
            progression.progression_member_signals(before, after, now=999),
            (),
        )

    @patch.object(progression.db, "get_selectable_games")
    def test_first_observed_game_add_emits_member_stable_signal(self, games):
        games.return_value = [
            {"id": 1, "role_id": 7001},
            {"id": 2, "role_id": 7002},
        ]
        guild = SimpleNamespace(id=123, premium_subscriber_role=None)
        before = self.member(guild, roles=[])
        after = self.member(guild, roles=[self.role(7002)])

        payloads = progression.progression_member_signals(before, after, now=555)

        self.assertEqual(payloads, ({
            "memberId": 42,
            "provider": "profile",
            "signal": "first_game_added",
            "dedupeKey": "profile:first_game_added:123:42",
            "occurredAt": 555,
        },))

    @patch.object(progression.db, "get_selectable_games")
    def test_existing_member_game_add_does_not_emit_first_game_again(self, games):
        games.return_value = [
            {"id": 1, "role_id": 7001},
            {"id": 2, "role_id": 7002},
            {"id": 3, "role_id": 7003},
        ]
        guild = SimpleNamespace(id=123, premium_subscriber_role=None)
        before = self.member(guild, roles=[self.role(7001)])
        after = self.member(guild, roles=[self.role(7001), self.role(7002)])

        self.assertEqual(progression.progression_member_signals(before, after, now=556), ())
        removed = self.member(guild, roles=[])
        replay = progression.progression_member_signals(removed, after, now=557)
        self.assertEqual(replay[0]["dedupeKey"], "profile:first_game_added:123:42")

    @patch.object(progression.db, "get_selectable_games")
    def test_game_removal_or_unrelated_role_change_emits_no_first_game_signal(self, games):
        games.return_value = [
            {"id": 1, "role_id": 7001},
            {"id": 2, "role_id": 7002},
        ]
        guild = SimpleNamespace(id=123, premium_subscriber_role=None)
        with_game = self.member(guild, roles=[self.role(7001)])
        without_game = self.member(guild, roles=[])
        unrelated = self.member(guild, roles=[self.role(9001)])

        self.assertEqual(
            progression.progression_member_signals(with_game, without_game, now=558),
            (),
        )
        self.assertEqual(
            progression.progression_member_signals(without_game, unrelated, now=559),
            (),
        )

    async def test_signal_delivery_retries_with_identical_dedupe_key(self):
        runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(enabled=True)),
            call_management=AsyncMock(
                side_effect=[RuntimeError("temporary"), {"reason": "handled"}]
            ),
        )
        bot = SimpleNamespace(skill_runtime=runtime)
        payload = {
            "memberId": 42,
            "provider": "profile",
            "signal": "first_game_added",
            "dedupeKey": "profile:first_game_added:123:42",
            "occurredAt": 555,
        }

        delivered = await progression.emit_progression_signal(
            bot, 123, payload, attempts=2
        )

        self.assertTrue(delivered)
        self.assertEqual(runtime.call_management.await_count, 2)
        first = runtime.call_management.await_args_list[0].kwargs["payload"]
        second = runtime.call_management.await_args_list[1].kwargs["payload"]
        self.assertEqual(first["dedupeKey"], second["dedupeKey"])

    async def test_staff_award_notice_posts_only_for_achievement_or_reward(self):
        guild = SimpleNamespace(id=123, get_member=lambda member_id: SimpleNamespace(display_name="Tester"))
        payload = {
            "memberId": 42,
            "provider": "profile",
            "signal": "first_game_added",
            "dedupeKey": "profile:first_game_added:123:42",
        }
        response = {
            "memberId": 42,
            "level": 1,
            "totalXp": 25,
            "unlockedAchievements": (
                {"id": "first-game", "name": "First Game", "xp": 25},
            ),
            "rewardEvents": (),
        }

        with patch("services.server_log_service.emit", new=AsyncMock(return_value=True)) as emit:
            sent = await progression.emit_progression_award_notice(guild, payload, response)

        self.assertTrue(sent)
        args = emit.await_args
        self.assertEqual(args.args[1], "progression-award:profile:first_game_added:123:42")
        self.assertEqual(args.args[2], "🏆 Progression Award")
        self.assertIn("First Game", args.args[3])
        self.assertIn("+25 XP", args.args[3])
        self.assertIn("profile/first_game_added", args.args[3])

    async def test_staff_award_notice_skips_plain_xp_activity(self):
        guild = SimpleNamespace(id=123, get_member=lambda member_id: None)
        with patch("services.server_log_service.emit", new=AsyncMock()) as emit:
            sent = await progression.emit_progression_award_notice(
                guild,
                {"memberId": 42, "source": "chat"},
                {
                    "memberId": 42,
                    "awardedXp": 3,
                    "unlockedAchievements": (),
                    "rewardEvents": (),
                },
            )
        self.assertFalse(sent)
        emit.assert_not_awaited()

    async def test_signal_delivery_writes_staff_award_notice(self):
        runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(enabled=True)),
            call_management=AsyncMock(return_value={
                "memberId": 42,
                "level": 1,
                "totalXp": 25,
                "unlockedAchievements": (
                    {"id": "first-game", "name": "First Game", "xp": 25},
                ),
                "rewardEvents": (),
            }),
        )
        guild = SimpleNamespace(
            id=123,
            get_member=lambda member_id: SimpleNamespace(display_name="Tester"),
        )
        bot = SimpleNamespace(skill_runtime=runtime, get_guild=lambda guild_id: guild)
        payload = {
            "memberId": 42,
            "provider": "profile",
            "signal": "first_game_added",
            "dedupeKey": "profile:first_game_added:123:42",
        }

        with patch.object(
            progression,
            "emit_progression_award_notice",
            new=AsyncMock(return_value=True),
        ) as notice:
            delivered = await progression.emit_progression_signal(bot, 123, payload)

        self.assertTrue(delivered)
        notice.assert_awaited_once()
        self.assertEqual(notice.await_args.args[1]["dedupeKey"], payload["dedupeKey"])

    async def test_missing_or_disabled_progression_fails_safe(self):
        self.assertFalse(
            await progression.emit_progression_signal(
                SimpleNamespace(skill_runtime=None),
                123,
                {"provider": "profile", "signal": "first_game_added"},
            )
        )

        runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(enabled=False)),
            call_management=AsyncMock(),
        )
        self.assertFalse(
            await progression.emit_progression_signal(
                SimpleNamespace(skill_runtime=runtime),
                123,
                {"provider": "profile", "signal": "first_game_added"},
            )
        )
        runtime.call_management.assert_not_awaited()



if __name__ == "__main__":
    unittest.main()


class ChatAndBoostMessageTests(unittest.TestCase):
    def message(self, kind, *, bot=False, ident=10, at=1_000_000, webhook=None):
        guild = SimpleNamespace(id=1)
        return SimpleNamespace(guild=guild, author=SimpleNamespace(id=7, bot=bot), type=kind, id=ident,
                               webhook_id=webhook, created_at=datetime.fromtimestamp(at, tz=timezone.utc))

    def test_chat_awards_at_most_once_per_cooldown_window(self):
        import discord
        last = {}
        first = progression.chat_payload(self.message(discord.MessageType.default), 10, last)
        self.assertEqual((first['source'], first['units'], first['dedupeKey']), ('chat', 1, 'chat:1:10'))
        self.assertIsNone(progression.chat_payload(self.message(discord.MessageType.reply, ident=11, at=1_000_300), 10, last))
        self.assertIsNotNone(progression.chat_payload(self.message(discord.MessageType.default, ident=12, at=1_000_600), 10, last))

    def test_bots_webhooks_and_system_messages_give_no_chat_xp(self):
        import discord
        self.assertIsNone(progression.chat_payload(self.message(discord.MessageType.default, bot=True), 10, {}))
        self.assertIsNone(progression.chat_payload(self.message(discord.MessageType.default, webhook=5), 10, {}))
        self.assertIsNone(progression.chat_payload(self.message(discord.MessageType.pins_add), 10, {}))

    def test_every_boost_message_is_its_own_signal(self):
        import discord
        one = progression.boost_message_signal(self.message(discord.MessageType.premium_guild_subscription, ident=20))
        two = progression.boost_message_signal(self.message(discord.MessageType.premium_guild_tier_1, ident=21))
        self.assertEqual(one['signal'], 'server_boosted')
        self.assertNotEqual(one['dedupeKey'], two['dedupeKey'])
        self.assertIsNone(progression.boost_message_signal(self.message(discord.MessageType.default)))

    def test_role_based_boost_signal_only_without_boost_messages(self):
        flags = SimpleNamespace(premium_subscriptions=True)
        self.assertTrue(progression.boost_messages_enabled(SimpleNamespace(system_channel=object(), system_channel_flags=flags)))
        self.assertFalse(progression.boost_messages_enabled(SimpleNamespace(system_channel=None, system_channel_flags=flags)))
