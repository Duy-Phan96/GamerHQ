import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from services import progression_member_ui as ui


def fixture(ident=7, guild_id=1):
    guild = SimpleNamespace(id=guild_id)
    member = MagicMock(spec=discord.Member)
    member.id, member.guild, member.bot = ident, guild, False
    manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=[SimpleNamespace(id=x) for x in ui.CONTRACTS]))
    runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest)),
        status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True)),
        call_management=AsyncMock())
    actor = SimpleNamespace(user=member, guild=guild, client=SimpleNamespace(skill_runtime=runtime),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())
    return actor, runtime


def status(visible=False, enabled=True):
    return {"level": 3, "totalXp": 300, "currentLevelXp": 30, "xpToNextLevel": 178,
        "achievementDetails": [{"name": "First Game", "emoji": "🎮", "occurrences": 1}],
        "leaderboardVisible": visible, "leaderboardEnabled": enabled}


class ProgressionMemberTests(unittest.IsolatedAsyncioTestCase):
    async def test_member_api_uses_trusted_actor_and_exact_contracts(self):
        actor, runtime = fixture()
        runtime.call_management.return_value = status()
        await ui.member_call(actor, ui.STATUS)
        self.assertEqual(runtime.call_management.await_args.kwargs,
            {"guild_id": 1, "skill_id": "progression", "contract_id": ui.STATUS, "actor_id": 7, "payload": {}})
        with self.assertRaises(PermissionError):
            await ui.member_call(actor, "progression.record-activity.v1", {"memberId": 7})
        actor.user.guild = SimpleNamespace(id=2)
        with self.assertRaises(PermissionError):
            await ui.member_call(actor, ui.STATUS)

    async def test_public_profile_button_opens_private_owner_only_view(self):
        actor, runtime = fixture()
        runtime.call_management.return_value = status()
        view = ui.ProgressionProfileEntry(actor)
        other, _ = fixture(8)
        await view.open.callback(other)
        other.response.send_message.assert_awaited_once()
        runtime.call_management.assert_not_awaited()
        await view.open.callback(actor)
        actor.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertTrue(actor.followup.send.await_args.kwargs["ephemeral"])
        self.assertIn("Level 3", actor.followup.send.await_args.kwargs["embed"].description)

    async def test_explicit_opt_in_confirmation_and_no_raw_ids_in_leaderboard(self):
        actor, runtime = fixture()
        runtime.call_management.side_effect = [status(), {"visible": True}, status(True)]
        view = ui.ProgressionView(actor, status())
        await view.visibility.callback(actor)
        confirm = actor.edit_original_response.await_args.kwargs["view"]
        self.assertIsInstance(confirm, ui.VisibilityConfirm)
        self.assertEqual(runtime.call_management.await_count, 1)
        await confirm.confirm.callback(actor)
        self.assertEqual(runtime.call_management.await_args_list[1].kwargs["contract_id"], ui.VISIBILITY)
        self.assertEqual(runtime.call_management.await_args_list[1].kwargs["payload"], {"visible": True})
        embed = ui.leaderboard_embed({"enabled": True, "entries": [{"rank": 1, "memberId": "1234567890123456789",
            "displayName": "@everyone", "level": 3, "totalXp": 300}]})
        self.assertNotIn("1234567890123456789", embed.description)
        self.assertNotIn("@everyone", embed.description)

    async def test_disabled_or_old_package_is_not_exposed(self):
        actor, runtime = fixture()
        runtime.registry.get = lambda _: SimpleNamespace(manifest=SimpleNamespace(management_apis=SimpleNamespace(exposes=[])))
        self.assertFalse(ui.supports_member_progression(actor.client))
        with self.assertRaises(ValueError):
            await ui.member_call(actor, ui.STATUS)
        runtime.call_management.assert_not_awaited()
        view = ui.ProgressionView(actor, status(enabled=False))
        self.assertTrue(view.leaderboard.disabled)
        self.assertTrue(view.visibility.disabled)


def collection_status(count):
    return {**status(), "achievementDetails": [
        {"id": f"award-{i}", "name": f"Award {i}", "emoji": "🏆", "occurrences": i + 1}
        for i in range(count)]}


class AchievementCollectionTests(unittest.IsolatedAsyncioTestCase):
    def test_collection_pages_show_all_and_only_authoritative_unlocked_details(self):
        snapshot = collection_status(13)
        snapshot["achievements"] = ["historical-id-without-display-data"]
        snapshot["hiddenAchievements"] = [{"name": "Secret Requirement"}]
        pages = [ui.achievement_collection_embed(snapshot, i) for i in range(3)]
        self.assertEqual([len(embed.fields) for embed in pages], [6, 6, 1])
        self.assertEqual([field.name for embed in pages for field in embed.fields],
            [f"🏆 Award {i}" for i in range(13)])
        self.assertIn("13 unlocked achievements", pages[0].description)
        self.assertEqual(pages[0].fields[0].value, "Unlocked")
        self.assertEqual(pages[-1].fields[0].value, "Unlocked · 13 times")
        self.assertEqual(pages[-1].footer.text, "Page 3 of 3 · Only your unlocked achievements")
        self.assertNotIn("Secret Requirement", str([embed.to_dict() for embed in pages]))
        self.assertNotIn("historical-id-without-display-data", str([embed.to_dict() for embed in pages]))

    def test_empty_and_out_of_range_pages(self):
        actor, _ = fixture()
        view = ui.AchievementCollectionView(actor, collection_status(0), 999)
        self.assertEqual(view.page, 0)
        self.assertTrue(view.previous.disabled)
        self.assertTrue(view.next_page.disabled)
        embed = ui.achievement_collection_embed({}, -10)
        self.assertEqual(len(embed.fields), 0)
        self.assertIn("No unlocked", embed.description)

    def test_names_and_emoji_are_bounded_and_mentions_escaped(self):
        snapshot = collection_status(1)
        snapshot["achievementDetails"][0].update(name="@everyone **" + "x" * 500, emoji="a" * 500)
        field = ui.achievement_collection_embed(snapshot).fields[0]
        self.assertLessEqual(len(field.name), 121)
        self.assertNotIn("@everyone", field.name)

    async def test_open_refresh_page_and_back_use_current_private_actor_status(self):
        actor, runtime = fixture()
        snapshot = collection_status(13)
        runtime.call_management.side_effect = [snapshot, snapshot, collection_status(1), snapshot]
        entry = ui.ProgressionView(actor, snapshot)
        await entry.achievements.callback(actor)
        first = actor.edit_original_response.await_args.kwargs["view"]
        self.assertIsInstance(first, ui.AchievementCollectionView)
        self.assertTrue(first.previous.disabled)
        self.assertFalse(first.next_page.disabled)
        await first.next_page.callback(actor)
        second = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(second.page, 1)
        self.assertFalse(second.previous.disabled)
        await second.refresh.callback(actor)
        refreshed = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(refreshed.page, 0)
        self.assertTrue(refreshed.next_page.disabled)
        await refreshed.back.callback(actor)
        self.assertIsInstance(actor.edit_original_response.await_args.kwargs["view"], ui.ProgressionView)
        self.assertEqual(runtime.call_management.await_count, 4)
        for call in runtime.call_management.await_args_list:
            self.assertEqual(call.kwargs, {"guild_id": 1, "skill_id": "progression",
                "contract_id": ui.STATUS, "actor_id": 7, "payload": {}})

    async def test_foreign_actor_guild_and_stopped_view_never_request_status(self):
        actor, runtime = fixture()
        view = ui.AchievementCollectionView(actor, collection_status(13))
        for other in (fixture(8)[0], fixture(guild_id=2)[0]):
            await view.next_page.callback(other)
            other.response.send_message.assert_awaited_once()
        runtime.call_management.assert_not_awaited()
        view.stop()
        await view.refresh.callback(actor)
        actor.response.send_message.assert_awaited_once()
        runtime.call_management.assert_not_awaited()


    def test_removed_definitions_are_counted_without_revealing_ids(self):
        snapshot = collection_status(2)
        snapshot["achievements"] = ["award-0", "award-1", "retired-secret", "retired-secret"]
        self.assertEqual(ui.retained_achievement_count(snapshot), 1)
        collection = ui.achievement_collection_embed(snapshot)
        self.assertIn("1 additional unlocks are retained", collection.description)
        summary = ui.progress_embed(snapshot)
        self.assertIn("Retained achievement history", [field.name for field in summary.fields])
        for embed in (collection, summary):
            self.assertNotIn("retired-secret", str(embed.to_dict()))

    def test_only_retained_history_is_not_reported_as_no_achievements(self):
        snapshot = collection_status(0)
        snapshot["achievements"] = ["retired-private-a", "retired-private-b"]
        self.assertEqual(ui.retained_achievement_count(snapshot), 2)
        self.assertIn("2 additional unlocks", ui.achievement_collection_embed(snapshot).description)
        summary = ui.progress_embed(snapshot)
        self.assertEqual(summary.fields[0].value, "No achievement details available.")
        self.assertNotIn("retired-private", str(summary.to_dict()))

    def test_incomplete_or_inconsistent_id_projection_does_not_guess(self):
        cases = [
            collection_status(1),
            {**collection_status(1), "achievements": ["different-id"]},
            {**collection_status(1), "achievements": "award-0"},
            {**collection_status(1), "achievements": ["award-0", None]},
            {**status(), "achievements": ["historical-id"]},
        ]
        for snapshot in cases:
            with self.subTest(snapshot=snapshot):
                self.assertIsNone(ui.retained_achievement_count(snapshot))
                self.assertNotIn("additional unlocks", ui.achievement_collection_embed(snapshot).description)

    async def test_navigation_rechecks_running_skill_and_never_uses_stale_snapshot(self):
        actor, runtime = fixture()
        view = ui.AchievementCollectionView(actor, collection_status(13))
        runtime.status.return_value = SimpleNamespace(installed=True, enabled=False, running=False)
        with self.assertRaises(ValueError):
            await view.next_page.callback(actor)
        runtime.call_management.assert_not_awaited()
        actor.edit_original_response.assert_not_awaited()



def catalog_snapshot(page=0, pages=2):
    return {"catalogCount": 13, "earnedCount": 3, "unavailableCount": 1,
        "hiddenLockedCount": 2, "visibleCount": 11, "page": page, "pageCount": pages, "pageSize": 6,
        "entries": [
            {"name": "Voice Starter", "description": "Play together", "emoji": "🎮", "kind": "standard",
             "unlocked": False, "occurrences": 0, "progress": {"current": 25, "target": 60}},
            {"name": "Found It", "kind": "hidden", "unlocked": True, "occurrences": 1,
             "firstUnlockedAt": 1700000000},
            {"name": "Legacy", "kind": "special", "unlocked": True, "occurrences": 2, "firstUnlockedAt": None},
        ]}


def enable_catalog(runtime):
    manifest = SimpleNamespace(management_apis=SimpleNamespace(
        exposes=[SimpleNamespace(id=x) for x in ui.CONTRACTS | {ui.COLLECTION}]))
    runtime.registry.get = lambda _: SimpleNamespace(manifest=manifest)


class PrivateCatalogTests(unittest.IsolatedAsyncioTestCase):
    def test_summary_field_limit_preserves_exact_remaining_count_and_full_collection(self):
        snapshot = collection_status(12)
        for item in snapshot["achievementDetails"]:
            item.update(name="x" * 100, emoji="y" * 20, occurrences=1000000000)
        embed = ui.progress_embed(snapshot)
        summary = embed.fields[0].value
        self.assertLessEqual(len(summary), 1024)
        shown = len(summary.splitlines())
        self.assertGreater(shown, 0)
        self.assertLess(shown, 8)
        more = next(field for field in embed.fields if field.name == "More")
        self.assertIn(f"{12 - shown} more achievements unlocked.", more.value)
        self.assertEqual(sum(len(ui.achievement_collection_embed(snapshot, page).fields)
                             for page in range(2)), 12)

    def test_catalog_renders_progress_dates_and_never_renders_locked_hidden_identity(self):
        snapshot = catalog_snapshot()
        snapshot["entries"].append({"name": "PRIVATE-ID", "description": "SECRET", "kind": "hidden",
                                     "unlocked": False})
        embed = ui.catalog_embed(snapshot)
        self.assertEqual(len(embed.fields), 3)
        self.assertIn("2 hidden achievements", embed.description)
        self.assertIn("25 / 60", embed.fields[0].value)
        self.assertIn("<t:1700000000:D>", embed.fields[1].value)
        self.assertIn("First unlock date unavailable", embed.fields[2].value)
        self.assertNotIn("PRIVATE-ID", str(embed.to_dict()))
        self.assertNotIn("SECRET", str(embed.to_dict()))

    async def test_optional_contract_uses_own_actor_and_fresh_pages_then_old_fallback(self):
        actor, runtime = fixture()
        self.assertFalse(ui.supports_achievement_collection(actor.client))
        enable_catalog(runtime)
        self.assertTrue(ui.supports_achievement_collection(actor.client))
        runtime.call_management.side_effect = [catalog_snapshot(), catalog_snapshot(1), collection_status(1)]
        entry = ui.ProgressionView(actor, status())
        await entry.achievements.callback(actor)
        first = actor.edit_original_response.await_args.kwargs["view"]
        self.assertIsInstance(first, ui.CatalogCollectionView)
        self.assertTrue(first.previous.disabled)
        await first.next_page.callback(actor)
        second = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(second.page, 1)
        self.assertTrue(second.next_page.disabled)
        runtime.registry.get = lambda _: SimpleNamespace(manifest=SimpleNamespace(management_apis=SimpleNamespace(
            exposes=[SimpleNamespace(id=x) for x in ui.CONTRACTS])))
        await second.refresh.callback(actor)
        legacy = actor.edit_original_response.await_args.kwargs["view"]
        self.assertIsInstance(legacy, ui.AchievementCollectionView)
        self.assertEqual(legacy.page, 0)
        self.assertEqual([x.kwargs["contract_id"] for x in runtime.call_management.await_args_list],
                         [ui.COLLECTION, ui.COLLECTION, ui.STATUS])
        self.assertEqual([x.kwargs["payload"] for x in runtime.call_management.await_args_list],
                         [{"page": 0, "pageSize": 6}, {"page": 1, "pageSize": 6}, {}])
        for call in runtime.call_management.await_args_list:
            self.assertEqual(call.kwargs["guild_id"], 1)
            self.assertEqual(call.kwargs["actor_id"], 7)

    async def test_catalog_foreign_actor_and_disabled_skill_do_not_call_contract(self):
        actor, runtime = fixture()
        enable_catalog(runtime)
        view = ui.CatalogCollectionView(actor, catalog_snapshot())
        other, _ = fixture(8)
        await view.next_page.callback(other)
        other.response.send_message.assert_awaited_once()
        runtime.call_management.assert_not_awaited()
        runtime.status.return_value = SimpleNamespace(installed=True, enabled=False, running=False)
        with self.assertRaises(ValueError):
            await view.refresh.callback(actor)
        runtime.call_management.assert_not_awaited()


def filtered_snapshot(selected="all", category="all", page=0, pages=2):
    result = catalog_snapshot(page, pages)
    result.update(filtersSupported=True, filter=selected, category=category, matchingCount=3)
    result["entries"][0]["category"] = "voice"
    return result


class CatalogFilterTests(unittest.IsolatedAsyncioTestCase):
    async def test_filter_controls_reset_page_preserve_other_filter_and_actor(self):
        actor, runtime = fixture()
        enable_catalog(runtime)
        runtime.call_management.side_effect = [
            filtered_snapshot(page=1), filtered_snapshot("unlocked"),
            filtered_snapshot("unlocked", "appreciation"), filtered_snapshot("unlocked", "appreciation", 1)]
        await ui.show_achievement_collection(actor, 1)
        first = actor.edit_original_response.await_args.kwargs["view"]
        select = next(x for x in first.children if isinstance(x, discord.ui.Select) and x.row == 2)
        select._values = ["unlocked"]
        await select.callback(actor)
        second = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(second.page, 0)
        self.assertEqual(second.selected_filter, "unlocked")
        category = next(x for x in second.children if isinstance(x, discord.ui.Select) and x.row == 3)
        category._values = ["appreciation"]
        await category.callback(actor)
        third = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(third.category, "appreciation")
        await third.next_page.callback(actor)
        self.assertEqual([x.kwargs["payload"] for x in runtime.call_management.await_args_list],
            [{"page": 1, "pageSize": 6},
             {"page": 0, "pageSize": 6, "filter": "unlocked", "category": "all"},
             {"page": 0, "pageSize": 6, "filter": "unlocked", "category": "appreciation"},
             {"page": 1, "pageSize": 6, "filter": "unlocked", "category": "appreciation"}])
        for call in runtime.call_management.await_args_list:
            self.assertEqual((call.kwargs["guild_id"], call.kwargs["actor_id"]), (1, 7))

    async def test_foreign_actor_and_stopped_view_cannot_filter(self):
        actor, runtime = fixture()
        enable_catalog(runtime)
        view = ui.CatalogCollectionView(actor, filtered_snapshot())
        select = next(x for x in view.children if isinstance(x, discord.ui.Select))
        select._values = ["locked"]
        for other in (fixture(8)[0], fixture(guild_id=2)[0]):
            await select.callback(other)
            other.response.send_message.assert_awaited_once()
        view.stop()
        await select.callback(actor)
        actor.response.send_message.assert_awaited_once()
        runtime.call_management.assert_not_awaited()

    async def test_old_catalog_no_controls_and_downgrade_retries_unfiltered(self):
        actor, runtime = fixture()
        enable_catalog(runtime)
        old = ui.CatalogCollectionView(actor, catalog_snapshot())
        self.assertFalse(any(isinstance(x, discord.ui.Select) for x in old.children))
        current = ui.CatalogCollectionView(actor, filtered_snapshot("unlocked", "voice"))
        runtime.call_management.side_effect = [ui.SkillManagementError("Unknown fields"), catalog_snapshot()]
        await current.refresh.callback(actor)
        replacement = actor.edit_original_response.await_args.kwargs["view"]
        self.assertFalse(replacement.filters_supported)
        self.assertEqual([x.kwargs["payload"] for x in runtime.call_management.await_args_list],
            [{"page": 0, "pageSize": 6, "filter": "unlocked", "category": "voice"},
             {"page": 0, "pageSize": 6}])

    def test_empty_filter_keeps_global_history_and_hidden_summary(self):
        snapshot = filtered_snapshot("hidden", "appreciation")
        snapshot.update(entries=[], matchingCount=0, pageCount=1)
        embed = ui.catalog_embed(snapshot)
        self.assertIn("0 matching", embed.description)
        self.assertIn("No visible achievements match", embed.description)
        self.assertIn("2 hidden achievements", embed.description)
        self.assertIn("1 historical unlocks", embed.description)
        self.assertEqual(len(embed.fields), 0)


    async def test_conflict_or_disabled_catalog_does_not_retry(self):
        actor, runtime = fixture()
        enable_catalog(runtime)
        current = ui.CatalogCollectionView(actor, filtered_snapshot())
        runtime.call_management.side_effect = ui.SkillManagementConflictError("Changed")
        with self.assertRaises(ui.SkillManagementConflictError):
            await current.refresh.callback(actor)
        self.assertEqual(runtime.call_management.await_count, 1)
        actor.edit_original_response.assert_not_awaited()
        runtime.call_management.reset_mock()
        runtime.status.return_value = SimpleNamespace(installed=True, enabled=False, running=False)
        with self.assertRaises(ValueError):
            await current.refresh.callback(actor)
        runtime.call_management.assert_not_awaited()


class AppreciationStatsEmbedTests(unittest.TestCase):
    def test_only_aggregate_private_counters_are_rendered(self):
        result = {"given": 1200, "received": 4, "distinctRecipients": 12, "distinctGivers": 3}
        embed = ui.appreciation_stats_embed(result)
        self.assertEqual(embed.title, "My Appreciation")
        self.assertEqual([(x.name, x.value) for x in embed.fields], [
            ("Thanks Given", "1,200"), ("Thanks Received", "4"),
            ("Unique Recipients", "12"), ("Unique Supporters", "3")])
        self.assertIn("private", embed.footer.text)
        self.assertNotIn("memberId", str(embed.to_dict()))

    def test_zero_counts_distinct_from_unavailable_or_malformed_data(self):
        zero = dict.fromkeys(("given", "received", "distinctRecipients", "distinctGivers"), 0)
        self.assertEqual([x.value for x in ui.appreciation_stats_embed(zero).fields], ["0"] * 4)
        for invalid in (None, {}, {**zero, "memberId": "123"},
                        {**zero, "given": True}, {**zero, "received": -1},
                        {**zero, "distinctRecipients": 1}, {**zero, "distinctGivers": 1},
                        {**zero, "given": 2**63}, {**zero, "given": "0"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ui.appreciation_stats_embed(invalid)
