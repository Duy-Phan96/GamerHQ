import unittest
from types import SimpleNamespace
from unittest.mock import patch

from services import progression_member_ui as ui
from tests.test_progression_member_ui import fixture, status


def with_history(actor):
    exposes = [SimpleNamespace(id=x) for x in ui.CONTRACTS | {ui.HISTORY}]
    manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=exposes))
    actor.client.skill_runtime.registry = SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest))
    return actor


class XpHistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        opened = patch.object(ui.progression_legends, "is_open", return_value=True)  # Freezing: test_leaderboard_freeze.py
        opened.start()
        self.addCleanup(opened.stop)

    async def test_history_is_read_for_the_actor_only_with_empty_payload(self):
        actor, runtime = fixture()
        with_history(actor)
        runtime.call_management.return_value = {"entries": []}
        await ui.member_call(actor, ui.HISTORY)
        self.assertEqual(runtime.call_management.await_args.kwargs,
            {"guild_id": 1, "skill_id": "progression", "contract_id": ui.HISTORY, "actor_id": 7, "payload": {}})

    async def test_button_only_with_supporting_package(self):
        actor, _ = fixture()
        self.assertFalse(ui.supports_history(actor.client))
        self.assertNotIn("Recent XP", [c.label for c in ui.ProgressionView(actor, status()).children])
        with_history(actor)
        self.assertTrue(ui.supports_history(actor.client))
        # Owner fix 2026-12-17: Recent XP is staff-only for now.
        self.assertNotIn("Recent XP", [c.label for c in ui.ProgressionView(actor, status()).children])
        actor.user.guild_permissions = SimpleNamespace(manage_guild=True)
        self.assertIn("Recent XP", [c.label for c in ui.ProgressionView(actor, status()).children])

    async def test_button_opens_private_history(self):
        actor, runtime = fixture()
        with_history(actor)
        runtime.call_management.return_value = {"entries": [{"source": "voice", "xp": 5, "awardedAt": 1790000000}]}
        view = ui.ProgressionView(actor, status())
        await view.history.callback(actor)
        kwargs = actor.edit_original_response.await_args.kwargs
        self.assertIn("🎙️ Voice · **+5 XP**", kwargs["embed"].description)
        self.assertIsInstance(kwargs["view"], ui.HistoryView)
        other, _ = fixture(8)
        await ui.HistoryView(actor).refresh.callback(other)
        other.response.send_message.assert_awaited_once()

    def test_history_embed_lists_newest_first_and_drops_bad_rows(self):
        embed = ui.history_embed({"entries": [
            {"source": "eventHost", "xp": 40, "awardedAt": 1790000100},
            {"source": "unknown-key", "xp": 3, "awardedAt": 1790000050},
            {"source": "voice", "xp": 0, "awardedAt": 1790000000},
            {"source": "voice", "xp": "x", "awardedAt": 1},
        ]})
        lines = embed.description.splitlines()
        self.assertEqual(lines, ["<t:1790000100:f> · 📣 Hosting events · **+40 XP**",
                                 "<t:1790000050:f> · ✨ Other · **+3 XP**"])
        self.assertIn("No XP recorded yet", ui.history_embed({"entries": []}).description)
        self.assertIn("Only you", ui.history_embed({}).footer.text)


def with_full_history(actor, version="0.7.0"):
    with_history(actor)
    manifest = actor.client.skill_runtime.registry.get("progression").manifest
    manifest.version = version
    return actor


class FullXpHistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        opened = patch.object(ui.progression_legends, "is_open", return_value=True)  # Freezing: test_leaderboard_freeze.py
        opened.start()
        self.addCleanup(opened.stop)

    async def test_full_history_is_for_every_member_and_paged(self):
        actor, runtime = fixture()
        with_full_history(actor)
        self.assertTrue(ui.supports_full_history(actor.client))
        self.assertIn("Recent XP", [c.label for c in ui.ProgressionView(actor, status()).children])
        rows = [{"source": "dailies", "xp": 10, "awardedAt": 1790000000 - i} for i in range(10)]
        runtime.call_management.return_value = {"entries": rows, "page": 0, "hasMore": True}
        await ui.ProgressionView(actor, status()).history.callback(actor)
        self.assertEqual(runtime.call_management.await_args.kwargs["payload"], {"page": 0})
        kwargs = actor.edit_original_response.await_args.kwargs
        self.assertEqual(kwargs["embed"].title, "XP History")
        self.assertIn("📅 Dailies", kwargs["embed"].description)
        view = kwargs["view"]
        self.assertEqual([c.label for c in view.children], ["Older", "Refresh", "My Progression"])
        runtime.call_management.return_value = {"entries": rows[:3], "page": 1, "hasMore": False}
        await view.older.callback(actor)
        self.assertEqual(runtime.call_management.await_args.kwargs["payload"], {"page": 1})
        view = actor.edit_original_response.await_args.kwargs["view"]
        self.assertEqual([c.label for c in view.children], ["Newer", "Refresh", "My Progression"])
        self.assertTrue(all(not c.disabled for c in view.children))

    async def test_older_package_keeps_latest_ten_for_staff_only(self):
        actor, runtime = fixture()
        with_full_history(actor, "0.6.1")
        self.assertFalse(ui.supports_full_history(actor.client))
        self.assertNotIn("Recent XP", [c.label for c in ui.ProgressionView(actor, status()).children])
        runtime.call_management.return_value = {"entries": []}
        self.assertEqual(await ui.history_page(actor), {"entries": []})
        self.assertEqual(runtime.call_management.await_args.kwargs["payload"], {})
        self.assertEqual([c.label for c in ui.HistoryView(actor, {"entries": []}).children], ["Refresh", "My Progression"])


if __name__ == "__main__":
    unittest.main()
