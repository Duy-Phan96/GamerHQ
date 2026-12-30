import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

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
    def setUp(self):
        opened = patch.object(ui.progression_legends, "is_open", return_value=True)  # Freezing: test_leaderboard_freeze.py
        opened.start()
        self.addCleanup(opened.stop)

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
        self.assertNotIn(view.leaderboard, view.children)
        self.assertNotIn(view.visibility, view.children)

    async def test_members_see_only_refresh_achievements_close(self):
        actor, _ = fixture()
        labels = [c.label for c in ui.ProgressionView(actor, status()).children]
        self.assertEqual(labels, ["Refresh", "Top 100 Legends", "Close"])  # My Achievements needs the collection package
        self.assertTrue(all(not c.disabled for c in ui.ProgressionView(actor, status()).children))
        self.assertEqual(ui.progress_embed(status()).footer.text, "Your activity details are private.")

    async def test_staff_see_leaderboard_controls_only_while_enabled(self):
        actor, _ = fixture()
        actor.user.guild_permissions = SimpleNamespace(manage_guild=True)
        labels = [c.label for c in ui.ProgressionView(actor, status()).children]
        self.assertIn("Leaderboard", labels)
        self.assertIn("Join Leaderboard", labels)
        labels = [c.label for c in ui.ProgressionView(actor, status(enabled=False)).children]
        self.assertNotIn("Leaderboard", labels)
        self.assertNotIn("Join Leaderboard", labels)
