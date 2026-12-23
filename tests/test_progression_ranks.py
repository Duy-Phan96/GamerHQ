import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from services import progression_ranks as ranks
from services import progression_member_ui as ui
from cogs.progression_activity import ProgressionActivity

NAMES = (("Bronze", 1), ("Silver", 5), ("Gold", 10), ("Platinum", 20),
         ("Diamond", 35), ("Master", 50), ("Grandmaster", 75), ("Legend", 100))


def reward(name, level, role_id, enabled=True, grants=None):
    return {"id": f"level-role-{name.lower()}", "name": name, "enabled": enabled,
            "trigger": {"type": "level", "level": level},
            "grants": grants if grants is not None else [{"type": "role", "roleId": role_id}]}


def config():
    return {"rewards": [reward(name, level, 100 + index) for index, (name, level) in enumerate(NAMES)]}


def role(ident):
    return SimpleNamespace(id=ident)


def member(*role_ids, guild_id=1, bot=False):
    return SimpleNamespace(id=7, bot=bot, guild=SimpleNamespace(id=guild_id),
                           roles=[role(x) for x in role_ids], remove_roles=AsyncMock())


def runtime(cfg, enabled=True):
    return SimpleNamespace(status=AsyncMock(return_value=SimpleNamespace(enabled=enabled)),
                           call_management=AsyncMock(return_value={"config": cfg}))


class RankLadderTests(unittest.TestCase):
    def test_owner_ladder_is_ordered_by_level(self):
        ladder = ranks.rank_ladder(config())
        self.assertEqual([(r.name, r.level) for r in ladder], list(NAMES))

    def test_disabled_non_level_and_ambiguous_rewards_are_not_ranks(self):
        cfg = {"rewards": [
            reward("Bronze", 1, 100),
            reward("Off", 2, 101, enabled=False),
            {"id": "x", "name": "Badge", "enabled": True, "trigger": {"type": "achievement", "achievementId": "a"},
             "grants": [{"type": "role", "roleId": 102}]},
            reward("TwoRoles", 3, 0, grants=[{"type": "role", "roleId": 103}, {"type": "role", "roleId": 104}]),
            reward("SameRole", 4, 100),
            reward("SameLevel", 1, 105),
            reward("Silver", 5, 106, grants=[{"type": "role", "roleId": 106}, {"type": "badge", "badgeId": "b"}]),
        ]}
        self.assertEqual([(r.name, r.role_id) for r in ranks.rank_ladder(cfg)], [("Bronze", 100), ("Silver", 106)])
        self.assertEqual(ranks.rank_ladder(None), ())

    def test_rank_for_level(self):
        ladder = ranks.rank_ladder(config())
        current, upcoming = ranks.rank_for_level(ladder, 12)
        self.assertEqual((current.name, upcoming.name), ("Gold", "Platinum"))
        self.assertEqual(ranks.rank_for_level(ladder, 100)[1], None)
        self.assertEqual(ranks.rank_for_level(ranks.rank_ladder({"rewards": [reward("Silver", 5, 1)]}), 3)[0], None)

    @staticmethod
    def steps():
        from services.progression_structure import RANKS
        return ranks.rank_ladder({"rewards": [dict(reward(r.name, r.level, 200 + i), id=r.reward_id)
                                              for i, r in enumerate(RANKS)]})

    def test_member_holds_the_rank_and_one_step(self):
        ladder = self.steps()
        ids = {rank.name: rank.role_id for rank in ladder}
        self.assertEqual(len(ladder), 28)
        self.assertEqual([[r.name for r in ranks.ranks_for_member(ladder, level)] for level in (1, 13, 49, 50, 100)],
                         [["Bronze", "Bronze IV"], ["Gold", "Gold III"], ["Diamond", "Diamond I"], ["Master"], ["Legend"]])
        gone = lambda *names: {rank.name for rank in ladder
                               if rank.role_id in ranks.superseded_role_ids(ladder, {ids[n] for n in names})}
        self.assertEqual(gone("Bronze", "Bronze IV"), set())
        self.assertEqual(gone("Bronze", "Bronze IV", "Bronze III"), {"Bronze IV"})
        self.assertEqual(gone("Bronze", "Silver", "Bronze I", "Silver IV"), {"Bronze", "Bronze I"})
        self.assertEqual(gone("Diamond", "Diamond I", "Master"), {"Diamond", "Diamond I"})

    def test_steps_are_grouped_into_one_row_per_rank(self):
        ladder = self.steps()
        rows = ranks.ladder_rows(ladder)
        self.assertEqual(rows[:2], (("Bronze IV–I", "Level 1–4"), ("Silver IV–I", "Level 5–9")))
        self.assertEqual(rows[-3:], (("Master", "Level 50–74"), ("Grandmaster", "Level 75–99"), ("Legend", "Level 100+")))
        headline, table = ui.rank_lines(13, ladder)
        self.assertEqual(headline, "**Rank:** Gold III · next Gold II at Level 15")
        self.assertEqual([line for line in table.splitlines() if line.startswith("▶")], ["▶ Gold IV–I — Level 10–19"])
        self.assertEqual(ranks.ladder_rows(ranks.rank_ladder(config()))[0], ("Bronze", "Level 1–4"))

    def test_only_lower_held_rank_roles_are_superseded(self):
        ladder = ranks.rank_ladder(config())
        self.assertEqual(ranks.superseded_role_ids(ladder, {100, 101, 102, 999}), (100, 101))
        self.assertEqual(ranks.superseded_role_ids(ladder, {102, 999}), ())
        self.assertEqual(ranks.superseded_role_ids(ladder, set()), ())


class ReconcileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=1, get_role=lambda ident: role(ident))
        self.ladder = ranks.rank_ladder(config())

    async def test_removes_lower_ranks_and_keeps_unrelated_roles(self):
        target = member(100, 101, 102, 555)
        with patch.object(ranks, "require_cosmetic_role", side_effect=lambda g, rid: role(rid)) as check:
            removed = await ranks.reconcile_member_rank(self.guild, target, self.ladder)
        self.assertEqual(removed, (100, 101))
        self.assertEqual([c.args[1] for c in check.call_args_list], [100, 101])
        self.assertEqual([c.args[0].id for c in target.remove_roles.await_args_list], [100, 101])

    async def test_unverified_role_is_kept_and_failure_does_not_stop_others(self):
        target = member(100, 101, 102)
        def check(guild, role_id):
            if role_id == 100:
                raise ValueError("not cosmetic")
            return role(role_id)
        with patch.object(ranks, "require_cosmetic_role", side_effect=check):
            removed = await ranks.reconcile_member_rank(self.guild, target, self.ladder)
        self.assertEqual(removed, (101,))

    async def test_bots_and_other_guilds_are_never_changed(self):
        for target in (member(100, 101, bot=True), member(100, 101, guild_id=2)):
            with patch.object(ranks, "require_cosmetic_role") as check:
                self.assertEqual(await ranks.reconcile_member_rank(self.guild, target, self.ladder), ())
            check.assert_not_called()
            target.remove_roles.assert_not_awaited()

    async def test_idempotent_with_single_rank(self):
        target = member(103)
        with patch.object(ranks, "require_cosmetic_role") as check:
            self.assertEqual(await ranks.reconcile_member_rank(self.guild, target, self.ladder), ())
        check.assert_not_called()

    async def test_load_ladder_fails_safe(self):
        self.assertEqual(await ranks.load_ladder(None, 1), ())
        self.assertEqual(await ranks.load_ladder(runtime(config(), enabled=False), 1), ())
        broken = runtime(config())
        broken.call_management.side_effect = RuntimeError("down")
        self.assertEqual(await ranks.load_ladder(broken, 1), ())
        rt = runtime(config())
        self.assertEqual(len(await ranks.load_ladder(rt, 1)), 8)
        # The real management router answers with a read-only mapping proxy.
        from types import MappingProxyType
        proxy = runtime(config())
        proxy.call_management.return_value = MappingProxyType({"config": MappingProxyType(config())})
        self.assertEqual(len(await ranks.load_ladder(proxy, 1)), 8)
        self.assertEqual(rt.call_management.await_args.kwargs["contract_id"], ranks.GET_CONFIG_API)


class BackfillTests(unittest.IsolatedAsyncioTestCase):
    """Staging 2026-12-17: members already at a level never got its rank role."""

    def setUp(self):
        self.guild = SimpleNamespace(id=1)
        self.ladder = ranks.rank_ladder(config())

    def status(self, level):
        return SimpleNamespace(call_management=AsyncMock(return_value={"level": level}))

    def target(self, *role_ids, bot=False):
        item = member(*role_ids, bot=bot)
        item.add_roles = AsyncMock()
        return item

    async def test_level_one_member_gets_bronze_read_only(self):
        rt, target = self.status(1), self.target(555)
        with patch.object(ranks, "require_cosmetic_role", side_effect=lambda g, rid: role(rid)):
            self.assertEqual(await ranks.backfill_member_rank(rt, self.guild, target, self.ladder), (100,))
        self.assertEqual(target.add_roles.await_args.args[0].id, 100)
        call = rt.call_management.await_args.kwargs
        self.assertEqual((call["contract_id"], call["actor_id"]), (ranks.MEMBER_STATUS_API, 7))
        target.remove_roles.assert_not_awaited()

    async def test_level_twelve_with_bronze_gets_gold(self):
        target = self.target(100)
        with patch.object(ranks, "require_cosmetic_role", side_effect=lambda g, rid: role(rid)):
            self.assertEqual(await ranks.backfill_member_rank(self.status(12), self.guild, target, self.ladder), (102,))

    async def test_rank_and_step_come_together(self):
        ladder = RankLadderTests.steps()
        ids = {rank.name: rank.role_id for rank in ladder}
        with patch.object(ranks, "require_cosmetic_role", side_effect=lambda g, rid: role(rid)):
            self.assertEqual(await ranks.backfill_member_rank(self.status(13), self.guild, self.target(), ladder),
                             (ids["Gold"], ids["Gold III"]))
            only_step = self.target(ids["Gold"], ids["Gold IV"])
            self.assertEqual(await ranks.backfill_member_rank(self.status(13), self.guild, only_step, ladder),
                             (ids["Gold III"],))
            higher = self.target(ids["Master"])
            self.assertEqual(await ranks.backfill_member_rank(self.status(13), self.guild, higher, ladder), ())

    async def test_current_or_higher_rank_bots_and_unverified_roles_are_left_alone(self):
        for target in (self.target(102), self.target(105), self.target(bot=True)):
            self.assertFalse(await ranks.backfill_member_rank(self.status(12), self.guild, target, self.ladder))
            target.add_roles.assert_not_awaited()
        target = self.target()
        with patch.object(ranks, "require_cosmetic_role", side_effect=ValueError("not cosmetic")):
            with self.assertRaises(ValueError):
                await ranks.backfill_member_rank(self.status(1), self.guild, target, self.ladder)
        target.add_roles.assert_not_awaited()
        self.assertFalse(await ranks.backfill_member_rank(None, self.guild, target, self.ladder))
        self.assertFalse(await ranks.backfill_member_rank(self.status(1), self.guild, target, ()))


class CogHookTests(unittest.IsolatedAsyncioTestCase):
    def cog(self, rt):
        cog = ProgressionActivity.__new__(ProgressionActivity)
        cog.bot = SimpleNamespace(skill_runtime=rt)
        return cog

    async def test_rank_grant_triggers_reconcile(self):
        rt = runtime(config())
        before, after = member(100), member(100, 102)
        with patch.object(ranks, "reconcile_member_rank", new=AsyncMock()) as reconcile:
            await self.cog(rt)._reconcile_rank(before, after)
        reconcile.assert_awaited_once()

    async def test_unrelated_or_removed_roles_do_not_load_config(self):
        rt = runtime(config())
        with patch.object(ranks, "reconcile_member_rank", new=AsyncMock()) as reconcile:
            await self.cog(rt)._reconcile_rank(member(100, 102), member(100))
            await self.cog(rt)._reconcile_rank(member(), member(100, bot=True))
        rt.call_management.assert_not_awaited()
        await self.cog(rt)._reconcile_rank(member(), member(555))
        reconcile.assert_not_awaited()

    async def test_reconcile_errors_never_escape(self):
        rt = runtime(config())
        with patch.object(ranks, "reconcile_member_rank", new=AsyncMock(side_effect=RuntimeError("x"))):
            await self.cog(rt)._reconcile_rank(member(), member(100))


class MemberViewTests(unittest.TestCase):
    def status(self, level):
        return {"level": level, "totalXp": 3000, "currentLevelXp": 10, "xpToNextLevel": 500, "achievementDetails": []}

    def test_rank_and_all_ranks_shown_privately(self):
        embed = ui.progress_embed(self.status(12), ranks.rank_ladder(config()))
        self.assertIn("**Rank:** Gold · next Platinum at Level 20", embed.description)
        table = next(f.value for f in embed.fields if f.name == "All Ranks")
        self.assertIn("▶ Gold — Level 10", table)
        self.assertIn("• Legend — Level 100+", table)

    def test_no_ladder_keeps_previous_view(self):
        embed = ui.progress_embed(self.status(3))
        self.assertNotIn("Rank", embed.description)
        self.assertFalse(any(f.name == "All Ranks" for f in embed.fields))
        below = ui.progress_embed(self.status(3), ranks.rank_ladder({"rewards": [reward("Silver", 5, 1)]}))
        self.assertIn("**Rank:** none yet · next Silver at Level 5", below.description)

    def test_xp_sources_are_shown_largest_first(self):
        status = dict(self.status(3), sourceXp={"voice": 5, "eventHost": 40, "chat": 0, "odd_key*": 2, "bad": "x"})
        embed = ui.progress_embed(status)
        value = next(f.value for f in embed.fields if f.name == "Where your XP comes from")
        self.assertEqual(value.splitlines()[:2], ["📣 Hosting events: 40 XP", "🎙️ Voice: 5 XP"])
        self.assertNotIn("Chat", value)
        self.assertIn("odd\\_key\\*: 2 XP", value)
        self.assertFalse(any(f.name == "Where your XP comes from" for f in ui.progress_embed(self.status(3)).fields))

    def test_rank_names_are_escaped(self):
        ladder = ranks.rank_ladder({"rewards": [reward("@everyone *x*", 1, 1)]})
        embed = ui.progress_embed(self.status(3), ladder)
        self.assertNotIn("@everyone", embed.description)


if __name__ == "__main__":
    unittest.main()
