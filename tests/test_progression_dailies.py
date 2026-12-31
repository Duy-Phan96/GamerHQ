import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs import progression_activity as activity
from database import dailies as store, db
from services import progression_dailies as dailies
from services import progression_structure as structure

NOON = datetime(2026, 12, 17, 12, 0, tzinfo=dailies.TIMEZONE).timestamp()


class DailiesBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = patch.object(db, "DB_PATH", Path(self.tmp.name) / "gamerhq.db")
        self.path.start()
        self.guild = SimpleNamespace(id=10, get_member=lambda _id: None)
        self.runtime = SimpleNamespace(call_management=AsyncMock(return_value={}))

    def tearDown(self):
        self.path.stop()
        self.tmp.cleanup()

    def keys(self):
        return [call.kwargs["payload"]["dedupeKey"] for call in self.runtime.call_management.await_args_list]


class DailiesProgressTests(DailiesBase):
    async def test_ten_messages_award_once(self):
        for _ in range(9):
            self.assertFalse(await dailies.progress(self.runtime, self.guild, 7, "messages", now=NOON))
        self.runtime.call_management.assert_not_awaited()
        self.assertTrue(await dailies.progress(self.runtime, self.guild, 7, "messages", now=NOON))
        self.assertFalse(await dailies.progress(self.runtime, self.guild, 7, "messages", now=NOON))
        self.assertEqual(self.keys(), ["dailies:10:7:2026-12-17:messages"])
        payload = self.runtime.call_management.await_args.kwargs["payload"]
        self.assertEqual((payload["source"], payload["units"]), ("dailies", 1))

    async def test_all_four_give_bonus_once(self):
        await dailies.progress(self.runtime, self.guild, 7, "react", now=NOON)
        await dailies.progress(self.runtime, self.guild, 7, "hunt", 2, now=NOON)
        await dailies.progress(self.runtime, self.guild, 7, "messages", 10, now=NOON)
        for _ in range(30):
            await dailies.progress(self.runtime, self.guild, 7, "voice", now=NOON)
        self.assertEqual(self.keys()[-2:], ["dailies:10:7:2026-12-17:voice", "dailies:10:7:2026-12-17:bonus"])
        self.assertEqual(len(self.keys()), 5)
        view = dailies.member_view(10, 7, now=NOON)
        self.assertEqual(view["done"], 4)
        self.assertTrue(all(line.startswith("✅") for line in view["lines"]))

    async def test_new_day_resets_at_berlin_midnight(self):
        before = datetime(2026, 12, 17, 23, 59, tzinfo=dailies.TIMEZONE).timestamp()
        after = datetime(2026, 12, 18, 0, 1, tzinfo=dailies.TIMEZONE).timestamp()
        await dailies.progress(self.runtime, self.guild, 7, "react", now=before)
        await dailies.progress(self.runtime, self.guild, 7, "react", now=after)
        self.assertEqual(self.keys(), ["dailies:10:7:2026-12-17:react", "dailies:10:7:2026-12-18:react"])
        self.assertEqual(dailies.next_reset(before), int(after) - 60)

    async def test_failed_award_is_retried(self):
        self.runtime.call_management.side_effect = RuntimeError("down")
        await dailies.progress(self.runtime, self.guild, 7, "react", now=NOON)
        self.assertEqual(store.pending_awards(10, "2026-12-17"), [(7, "react")])
        self.runtime.call_management.side_effect = None
        self.assertEqual(await dailies.retry_pending(self.runtime, self.guild, now=NOON), 1)
        self.assertEqual(store.pending_awards(10, "2026-12-17"), [])

    async def test_unknown_task_and_missing_runtime_do_nothing(self):
        self.assertFalse(await dailies.progress(self.runtime, self.guild, 7, "spam", now=NOON))
        self.assertFalse(await dailies.progress(None, self.guild, 7, "react", now=NOON))


    def test_rapid_messages_count_as_one(self):
        last = {}
        counted = [dailies.message_counts(10, 7, at, last) for at in (100, 101, 114, 115, 120, 130)]
        self.assertEqual(counted, [True, False, False, True, False, True])
        self.assertTrue(dailies.message_counts(10, 8, 101, last))


class DailiesAdapterTests(DailiesBase):
    def cog(self):
        cog = activity.ProgressionActivity.__new__(activity.ProgressionActivity)
        cog.bot = SimpleNamespace(skill_runtime=self.runtime, get_guild=lambda _id: self.guild)
        cog._cached_config = AsyncMock(return_value={"xpSources": {"dailies": {"enabled": True}}})
        cog._daily = AsyncMock()
        return cog

    async def test_reaction_on_own_message_does_not_count(self):
        cog = self.cog()
        member = SimpleNamespace(id=7, bot=False)
        await cog.on_raw_reaction_add(SimpleNamespace(guild_id=10, member=member, message_author_id=7))
        cog._daily.assert_not_awaited()
        await cog.on_raw_reaction_add(SimpleNamespace(guild_id=10, member=member, message_author_id=8))
        cog._daily.assert_awaited_once_with(self.guild, 7, "react")

    async def test_disabled_source_counts_nothing(self):
        cog = self.cog()
        cog._cached_config.return_value = {"xpSources": {}}
        await cog.on_raw_reaction_add(SimpleNamespace(guild_id=10, member=SimpleNamespace(id=7, bot=False),
                                                      message_author_id=8))
        cog._daily.assert_not_awaited()

    async def test_other_cogs_count_only_while_dailies_are_on(self):
        cog = self.cog()
        await cog.count_daily(self.guild, 7, "hunt")
        cog._daily.assert_awaited_once_with(self.guild, 7, "hunt")
        cog._cached_config.return_value = {"xpSources": {}}
        await cog.count_daily(self.guild, 7, "hunt")
        cog._daily.assert_awaited_once()

    def test_two_monster_hits_replace_the_hobbies_post(self):
        self.assertEqual(dailies.GOALS["hunt"], 2)
        self.assertNotIn("hobbies", dailies.TASK_KEYS)


class DailiesPolicyTests(unittest.TestCase):
    def test_repair_adds_source_once_and_keeps_owner_changes(self):
        sources, _, notes = structure.planned_policy({"xpSources": {}})
        self.assertEqual(sources["dailies"], {"enabled": True, "xp": 10, "dailyCap": 100})
        self.assertTrue(any("Dailies" in note for note in notes))
        owner = {"xpSources": {"dailies": {"enabled": False, "xp": 10}, "minigames": {"enabled": True, "xp": 1}}}
        sources, _, notes = structure.planned_policy(owner)
        self.assertFalse(sources["dailies"]["enabled"])
        self.assertEqual(notes, [])



class DailiesGuideTests(unittest.IsolatedAsyncioTestCase):
    def test_guide_lists_dailies_only_when_active(self):
        on = {"xpSources": {"dailies": {"enabled": True, "xp": 10}}}
        self.assertIn("## 📅 Dailies", structure.info_text(on))
        self.assertNotIn("## 📅 Dailies", structure.info_text({"xpSources": {}}))

    async def test_guide_buttons_are_persistent(self):
        from services.progression_member_ui import XpGuideEntry
        view = XpGuideEntry()
        self.assertTrue(view.is_persistent())
        self.assertEqual({item.label for item in view.children}, {"My Progression", "My Dailies", "Top 100 Legends",
                                                                    "Rank Perks"})


if __name__ == "__main__":
    unittest.main()
