"""Top 100 Legends: most XP among members of the top rank."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from services import progression_legends as legends, progression_member_ui as ui
from services.progression_ranks import Rank

LADDER = (Rank(1, 11, "Bronze"), Rank(1, 12, "Bronze IV", True), Rank(100, 99, "Legend"))


def server(xp, *, levels=None, bots=()):
    members = []
    guild = SimpleNamespace(id=5)
    for ident in xp:
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.display_name = ident, guild, ident in bots, f"Player {ident}"
        members.append(member)
    guild.get_role = {99: SimpleNamespace(id=99, members=members)}.get

    async def manage(*, actor_id, **_):
        return {"level": (levels or {}).get(actor_id, 100), "totalXp": xp[actor_id],
                "currentLevelXp": 0, "xpToNextLevel": 10}
    runtime = SimpleNamespace(call_management=AsyncMock(side_effect=manage))
    return guild, runtime


class StandingsTests(unittest.IsolatedAsyncioTestCase):
    async def places(self, *args, **kwargs):
        guild, runtime = server(*args, **kwargs)
        return [(row.place, row.member_id) for row in await legends.standings(runtime, guild, LADDER)]

    async def test_most_xp_first_and_equal_xp_shares_a_place(self):
        self.assertEqual(await self.places({1: 500, 2: 900, 3: 500, 4: 100}), [(1, 2), (2, 1), (2, 3), (4, 4)])

    async def test_only_humans_who_really_reached_the_top_rank(self):
        self.assertEqual(await self.places({1: 500, 2: 900, 3: 700}, levels={2: 99}, bots=(3,)), [(1, 1)])

    async def test_at_most_one_hundred(self):
        rows = await self.places({ident: 1000 + ident for ident in range(1, 131)})
        self.assertEqual((len(rows), rows[0], rows[-1]), (100, (1, 130), (100, 31)))

    async def test_no_ranks_or_missing_role_is_an_empty_list(self):
        guild, runtime = server({1: 500})
        self.assertEqual(await legends.standings(runtime, guild, ()), ())
        guild.get_role = lambda _: None
        self.assertEqual(await legends.standings(runtime, guild, LADDER), ())


class PageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        opened = patch.object(legends, "is_open", return_value=True)  # Freezing: test_leaderboard_freeze.py
        opened.start()
        self.addCleanup(opened.stop)

    def rows(self, count):
        return tuple(legends.Legend(n, n, f"Player_{n}" + "*" * 90, 100) for n in range(1, count + 1))

    def test_pages_fit_and_mark_the_viewer(self):
        rows = self.rows(100)
        self.assertEqual(legends.page_count(rows), 4)
        page = legends.embed(rows, LADDER, 30, 100, 1)
        self.assertLessEqual(len(page.description), 4096)
        self.assertIn("**#26**", page.description)
        self.assertEqual(page.description.count("← you"), 1)
        self.assertEqual((page.fields[0].value, page.footer.text), ("#30", "Page 2 of 4"))

    def test_xp_is_never_shown_and_others_learn_how_to_get_in(self):
        page = legends.embed((), LADDER, 7, 12)
        self.assertIn("Be the first", page.description)
        self.assertIn("You are Level 12. Reach **Legend** (Level 100)", page.fields[0].value)
        self.assertIn("Not in the top 100", legends.embed(self.rows(100), LADDER, 500, 101).fields[0].value)
        self.assertIn("not set up", legends.embed((), (), 7, 12).description)

    async def test_buttons_and_own_place_in_my_progression(self):
        guild, runtime = server({ident: 1000 + ident for ident in range(1, 31)})
        member = guild.get_role(99).members[0]
        interaction = SimpleNamespace(user=member, guild=guild, client=SimpleNamespace(skill_runtime=runtime))
        status = {"level": 100, "totalXp": 1001, "currentLevelXp": 0, "xpToNextLevel": 10}
        with patch.object(ui, "member_ladder", AsyncMock(return_value=LADDER)), \
                patch.object(ui, "member_call", AsyncMock(return_value=status)):
            first, view = await ui.legends_page(interaction)
            self.assertEqual([item.label for item in view.children], ["Next", "Refresh", "My Progression"])
            last, view = await ui.legends_page(interaction, 9)
            self.assertEqual([item.label for item in view.children], ["Previous", "Refresh", "My Progression"])
            self.assertIn("**#30** Player 1 · Level 100 ← you", last.description)
            self.assertIn("**Top 100 Legends:** #30", (await ui.progress_page(interaction, status)).description)
            runtime.call_management.reset_mock()
            below = await ui.progress_page(interaction, {**status, "level": 99})
            self.assertNotIn("Top 100", below.description)
            runtime.call_management.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
