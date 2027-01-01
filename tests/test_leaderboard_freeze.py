"""Owner 2026-12-30: leaderboards are frozen until more members are here, with one switch to turn them on."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import config as settings
from cogs.progression_leaderboards import FreezeView, open_freeze
from cogs.server_management import ProgressionView as AdminView
from database import db
from services import (
    faq_channel, feature_selftest, progression_board, progression_legends as legends, progression_member_ui as ui,
    progression_ranks, progression_structure as structure, website_consent,
)
from services.progression_ranks import Rank
from tests.test_progression_member_ui import fixture, status

LADDER = (Rank(1, 11, "Bronze"), Rank(100, 99, "Legend"))
TOP = "Top 100 Legends"
CONFIG = {"revision": 1, "leaderboard": {"enabled": True}, "xpSources": {}, "achievements": [],
          "rewards": [{"id": "l", "name": "Legend", "enabled": True, "trigger": {"type": "level", "level": 100},
                       "grants": [{"type": "role", "roleId": 99}]}]}


def labels(view):
    return [item.label for item in view.children]


class FreezeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(folder.name) / "t.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()

    def test_frozen_by_default_and_per_server(self):
        self.assertFalse(legends.is_open(1))
        legends.set_open(1, True)
        self.assertEqual((legends.is_open(1), legends.is_open(2)), (True, False))
        legends.set_open(1, False)
        self.assertFalse(legends.is_open(1))

    async def test_my_progression_has_no_leaderboard_buttons_or_place(self):
        actor, runtime = fixture()
        actor.user.guild_permissions = SimpleNamespace(manage_guild=True)
        self.assertEqual(labels(ui.ProgressionView(actor, status())), ["Refresh", "Close"])
        with patch.object(ui, "member_ladder", AsyncMock(return_value=LADDER)):
            page = await ui.progress_page(actor, {**status(), "level": 100})
        self.assertNotIn(TOP, page.description)
        runtime.call_management.assert_not_awaited()
        legends.set_open(1, True)
        self.assertEqual(labels(ui.ProgressionView(actor, status())),
                         ["Refresh", TOP, "Leaderboard", "Leave Leaderboard" if status()["leaderboardVisible"]
                          else "Join Leaderboard", "Close"])

    async def test_website_asks_nobody_new_but_consent_can_be_withdrawn(self):
        actor, _ = fixture()
        given = MagicMock(return_value=False)
        with patch.object(settings, "GAMERHQ_PUBLIC_API_ENABLED", True), patch.object(settings, "GUILD_ID", 1), \
                patch.object(website_consent, "given", given):
            self.assertNotIn("Show Me on the Website", labels(ui.ProgressionView(actor, status())))
            given.return_value = True
            self.assertIn("Hide Me from the Website", labels(ui.ProgressionView(actor, status())))
            given.return_value = False
            legends.set_open(1, True)
            self.assertIn("Show Me on the Website", labels(ui.ProgressionView(actor, status())))

    async def test_an_old_button_says_paused(self):
        actor, _ = fixture()
        with self.assertRaisesRegex(ValueError, "paused until more members"):
            await ui.legends_page(actor)

    async def test_guide_text_and_buttons_follow_the_switch(self):
        self.assertNotIn(TOP, structure.info_text(CONFIG))
        self.assertIn("## 🏅 Ranks", structure.info_text(CONFIG))
        channel = MagicMock(spec=discord.TextChannel, id=5)
        guild = SimpleNamespace(id=1, get_channel=lambda _: channel)
        db.set_setting(structure.channel_key(guild), "5")
        runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True)),
            call_management=AsyncMock(return_value={"config": CONFIG}))
        bot = SimpleNamespace(skill_runtime=runtime)

        async def post(_channel, *, setting_key, **_):
            db.set_setting(setting_key, "9")
        with patch("services.server_service.upsert_fixed_message", AsyncMock(side_effect=post)) as send, \
                patch("cogs.server.resolve_channel_placeholders", side_effect=lambda g, text: text):
            self.assertTrue(await structure.refresh_texts(guild, bot))
            sent = send.await_args_list[0].kwargs
            self.assertNotIn(TOP, sent["content"])
            self.assertEqual(labels(sent["view"]), ["My Progression", "My Dailies", "Rank Perks"])
            self.assertFalse(await structure.refresh_texts(guild, bot))  # nothing changed
            legends.set_open(1, True)
            send.reset_mock()
            self.assertTrue(await structure.refresh_texts(guild, bot))
            sent = send.await_args_list[0].kwargs
            self.assertIn(TOP, sent["content"])
            self.assertIn(TOP, labels(sent["view"]))
        self.assertIn(TOP, labels(ui.XpGuideEntry()), "the registered view must answer older messages")

    def test_faq_names_the_list_only_while_it_is_open(self):
        self.assertIn(TOP, faq_channel.text())
        self.assertNotIn(TOP, faq_channel.text(leaderboards=False))
        self.assertIn("Grandmaster, Legend.\n", faq_channel.text(leaderboards=False))

    async def test_staff_board_lists_nobody(self):
        runtime = SimpleNamespace(
            status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True)),
            call_management=AsyncMock(return_value={"config": CONFIG}))
        text = await progression_board.build(runtime, SimpleNamespace(id=1), 7)
        self.assertEqual(runtime.call_management.await_args.kwargs["contract_id"], progression_ranks.GET_CONFIG_API)
        self.assertIn("currently disabled", text)
        self.assertNotIn("join the leaderboard", text)

    async def test_admin_switch_confirms_and_updates_the_texts(self):
        guild = SimpleNamespace(id=1)
        self.assertNotIn("Leaderboard", labels(AdminView(guild, 7, CONFIG)))
        interaction = SimpleNamespace(client=object(), edit_original_response=AsyncMock(),
                                      response=SimpleNamespace(defer=AsyncMock(), edit_message=AsyncMock()))
        await open_freeze(interaction, guild, 7, CONFIG)
        view = interaction.response.edit_message.await_args.kwargs["view"]
        self.assertEqual(labels(view), ["Turn On Leaderboards", "Cancel"])
        self.assertFalse(legends.is_open(1))
        with patch.object(structure, "refresh_texts", AsyncMock()) as guide, \
                patch.object(faq_channel, "publish", AsyncMock()) as faq:
            await view.confirm(interaction)
            guide.assert_awaited_once()
            faq.assert_awaited_once()
            self.assertTrue(legends.is_open(1))
            shown = labels(interaction.edit_original_response.await_args.kwargs["view"])
            self.assertIn("Leaderboards: On", shown)
            self.assertIn("Leaderboard", shown)
            guide.side_effect = RuntimeError
            await FreezeView(guild, 7, CONFIG).confirm(interaction)
        self.assertFalse(legends.is_open(1))
        self.assertIn("Apply Template", interaction.edit_original_response.await_args.kwargs["content"])

    async def test_self_test_compares_the_posted_guide_with_the_switch(self):
        message = SimpleNamespace(content="# 🏆 XP & Progression", components=[
            SimpleNamespace(children=[SimpleNamespace(label="My Progression")])])
        channel = SimpleNamespace(fetch_message=AsyncMock(return_value=message))
        guild = SimpleNamespace(id=1, get_channel=lambda _: channel)
        found = []
        await feature_selftest._leaderboards(guild, lambda *row: found.append(row[2]))
        db.set_setting(structure.channel_key(guild), "5")
        db.set_setting(structure.INFO_KEY.format(guild_id=1), "9")
        await feature_selftest._leaderboards(guild, lambda *row: found.append(row[2]))
        legends.set_open(1, True)
        await feature_selftest._leaderboards(guild, lambda *row: found.append(row[2]))
        self.assertEqual(found, ["SKIP", "PASS", "FAIL"])


if __name__ == "__main__":
    unittest.main()
