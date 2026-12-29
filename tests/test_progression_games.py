"""Achievements for games that were already in the profile."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs import progression_activity as activity
from services import progression_games as games


def achievement(ident, signal, enabled=True):
    return {"id": ident, "enabled": enabled,
            "condition": {"type": "external_signal", "provider": "profile", "signal": signal}}


CONFIG = {"achievements": (
    achievement("first-game", "first_game_added"), achievement("ten-games", "games_collected_10"),
    {"id": "booster", "enabled": True,
     "condition": {"type": "external_signal", "provider": "discord", "signal": "server_boosted"}},
    {"id": "manual", "enabled": True, "condition": None})}


class MissingSignalTests(unittest.TestCase):
    def missing(self, count, owned=(), config=CONFIG):
        return [item["signal"] for item in games.missing_signals(
            1, 7, count, games.achievements_by_signal(config), owned, 5)]

    def test_only_reached_and_not_owned(self):
        self.assertEqual(self.missing(0), [])
        self.assertEqual(self.missing(7), ["first_game_added"])
        self.assertEqual(self.missing(7, ["first-game"]), [])
        self.assertEqual(self.missing(10), ["first_game_added", "games_collected_10"])
        self.assertEqual(self.missing(12, ["first-game"]), ["games_collected_10"])

    def test_disabled_or_absent_achievement_sends_nothing(self):
        self.assertEqual(self.missing(7, config={"achievements": [achievement("a", "first_game_added", False)]}), [])
        self.assertEqual(self.missing(7, config=None), [])


class BackfillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.owned, self.sent, self.fail_status = {}, [], set()

        async def call(*, guild_id, skill_id, contract_id, payload, actor_id=None):
            if contract_id == activity.progression_ranks.MEMBER_STATUS_API:
                if actor_id in self.fail_status:
                    raise RuntimeError("unavailable")
                return {"achievements": tuple(self.owned.get(actor_id, ()))}
            self.sent.append(payload)
            self.owned.setdefault(payload["memberId"], []).append(
                {"first_game_added": "first-game", "games_collected_10": "ten-games"}[payload["signal"]])
            return {}

        self.runtime = SimpleNamespace(call_management=AsyncMock(side_effect=call),
                                       status=AsyncMock(return_value=SimpleNamespace(enabled=True)))
        self.cog = activity.ProgressionActivity.__new__(activity.ProgressionActivity)
        self.cog.bot = SimpleNamespace(skill_runtime=self.runtime)
        self.cog._cached_config = AsyncMock(return_value=CONFIG)
        self.cog._games_cursor, self.cog._games_checked = {}, set()
        rows = [{"role_id": 7000 + index} for index in range(12)]
        patcher = patch.object(activity.db, "get_selectable_games", return_value=rows)
        patcher.start()
        self.addCleanup(patcher.stop)

    def member(self, ident, count, bot=False):
        return SimpleNamespace(id=ident, bot=bot, roles=[SimpleNamespace(id=7000 + i) for i in range(count)])

    def guild(self, *members):
        return SimpleNamespace(id=1, members=members)

    async def test_existing_profile_gets_it_once(self):
        guild = self.guild(self.member(5, 7), self.member(6, 0), self.member(8, 3, bot=True))
        await self.cog._backfill_games(guild)
        self.assertEqual([(item["memberId"], item["signal"]) for item in self.sent], [(5, "first_game_added")])
        calls = self.runtime.call_management.await_count
        await self.cog._backfill_games(guild)
        self.assertEqual(self.runtime.call_management.await_count, calls)
        self.cog._games_checked = set()  # bot restart
        await self.cog._backfill_games(guild)
        self.assertEqual(len(self.sent), 1)

    async def test_reaching_the_next_signal_is_checked_again(self):
        await self.cog._backfill_games(self.guild(self.member(5, 7)))
        await self.cog._backfill_games(self.guild(self.member(5, 10)))
        self.assertEqual([item["signal"] for item in self.sent], ["first_game_added", "games_collected_10"])

    async def test_more_than_one_pass_and_a_failure_do_not_lose_anyone(self):
        guild = self.guild(*(self.member(ident, 1) for ident in range(1, 41)))
        self.fail_status = {3}
        await self.cog._backfill_games(guild)
        self.assertEqual(len(self.sent), 24)
        await self.cog._backfill_games(guild)
        self.assertEqual(len(self.sent), 39)
        self.fail_status = set()
        await self.cog._backfill_games(guild)
        self.assertEqual({item["memberId"] for item in self.sent}, set(range(1, 41)))
        self.assertEqual(len(self.sent), 40)

    async def test_progression_off_does_nothing(self):
        self.cog._cached_config = AsyncMock(return_value=None)
        await self.cog._backfill_games(self.guild(self.member(5, 7)))
        self.runtime.call_management.assert_not_awaited()
