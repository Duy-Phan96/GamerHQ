"""Friendly Server Check dashboard over the existing read-only health scan."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

import test_onboarding as fixtures
from cogs.health import AreaSelect, HealthView, dashboard, group_detail, group_for, grouped, open_server_check
from services.health_service import Finding
from database import db


class ServerCheckDashboardTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    def owner(self):
        self.guild.owner_id = 42
        owner = SimpleNamespace(
            id=42,
            guild=self.guild,
            guild_permissions=discord.Permissions(administrator=True),
            roles=[],
        )
        self.guild.members = [owner]
        return owner

    def interaction(self, owner=None):
        owner = owner or self.owner()
        return SimpleNamespace(
            guild=self.guild,
            user=owner,
            client=self.bot,
            response=SimpleNamespace(
                defer=AsyncMock(),
                send_message=AsyncMock(),
                edit_message=AsyncMock(),
                is_done=lambda: False,
            ),
            edit_original_response=AsyncMock(),
        )

    def findings(self):
        return [
            Finding("Database", "PASS", "Required tables readable."),
            Finding("Game channel", "MANUAL_REVIEW", "Minecraft mapping needs review."),
            Finding("Create Voice", "PASS", "1 entry point detected."),
            Finding("Ticket System", "PASS", "Private support ready."),
            Finding("Amazon bot #amazon access", "REPAIRABLE", "Scoped overwrite drifted."),
            Finding("Staff suggestions privacy", "PASS", "Private inbox checks passed."),
        ]

    def test_findings_are_grouped_into_owner_friendly_areas(self):
        rows = grouped(self.findings())
        self.assertEqual(len(rows["Games"]), 1)
        self.assertEqual(len(rows["LFG & Voice"]), 1)
        self.assertEqual(len(rows["Support"]), 1)
        self.assertEqual(len(rows["Integrations"]), 1)
        self.assertEqual(len(rows["Security & Privacy"]), 1)
        self.assertEqual(group_for(Finding("Runtime / commands", "PASS", "ok")), "Core")

    def test_dashboard_prioritizes_actions_and_hides_raw_details(self):
        text = dashboard(self.findings())
        self.assertIn("# 🩺 GamerHQ Server Check", text)
        self.assertIn("ACTION REQUIRED", text)
        self.assertIn("Game channel configuration", text)
        self.assertIn("Amazon bot channel access", text)
        self.assertIn("Recommended next actions", text)
        self.assertNotIn("Other", text)
        self.assertNotIn("Minecraft mapping needs review", text)

    def test_selected_area_shows_only_important_findings_and_pass_count(self):
        text = group_detail(self.findings(), "Games")
        self.assertIn("Game channel configuration", text)
        self.assertIn("Next: Review the existing game setup.", text)
        self.assertNotIn("Minecraft mapping needs review", text)
        self.assertNotIn("Required tables readable", text)
        self.assertIn("No repair is performed here", text)

    async def test_open_server_check_runs_fast_read_only_scan(self):
        interaction = self.interaction()
        rows = self.findings()
        with patch("cogs.health.health_service.scan", AsyncMock(return_value=rows)) as scan:
            await open_server_check(interaction)
        scan.assert_awaited_once_with(self.guild, self.bot, messages=False)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True)
        final = interaction.edit_original_response.await_args.kwargs
        self.assertIn("GamerHQ Server Check", final["content"])
        self.assertIsInstance(final["view"], HealthView)

    async def test_refresh_and_deep_check_reuse_same_health_service(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        interaction = self.interaction(owner)
        fast = self.findings()
        with patch("cogs.health.health_service.scan", AsyncMock(return_value=fast)) as scan:
            await view.refresh(interaction)
        scan.assert_awaited_once_with(self.guild, self.bot, messages=False)

        interaction = self.interaction(owner)
        with patch("cogs.health.health_service.scan", AsyncMock(return_value=fast)) as scan, \
             patch("cogs.health.health_service.command_inventory", return_value=[("server health", "check")]):
            await view.details(interaction)
        scan.assert_awaited_once_with(self.guild, self.bot, messages=True)
        final = interaction.edit_original_response.await_args.kwargs
        self.assertIn("Complete technical results are attached", final["content"])
        self.assertEqual(final["attachments"][0].filename, "gamerhq-server-check.txt")

    async def test_area_selection_changes_no_server_or_database_state(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        before_channels = [(c.id, c.name) for c in self.guild.channels]
        view.selected = "Games"
        view.rebuild()
        self.assertEqual(before_channels, [(c.id, c.name) for c in self.guild.channels])
        self.assertIn("Game channel configuration", view.text())

    async def test_area_select_callback_keeps_parent_view_after_rebuild(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        select = next(child for child in view.children if isinstance(child, AreaSelect))
        interaction = self.interaction(owner)
        select._values = ["Games"]

        await select.callback(interaction)

        interaction.response.edit_message.assert_awaited_once()
        payload = interaction.response.edit_message.await_args.kwargs
        self.assertIs(payload["view"], view)
        self.assertIn("Game channel configuration", payload["content"])
        self.assertEqual(view.selected, "Games")

    async def test_other_member_cannot_use_existing_server_check_session(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        other = SimpleNamespace(id=999, guild=self.guild, guild_permissions=discord.Permissions.none(), roles=[])
        interaction = self.interaction(other)
        allowed = await view.interaction_check(interaction)
        self.assertFalse(allowed)
        interaction.response.send_message.assert_awaited_once()

    async def test_pagination_shows_every_nonpass_finding_without_mutations(self):
        owner = self.owner()
        rows = [Finding("Database", "PASS", "ok")] + [
            Finding("Game channel", "MANUAL_REVIEW", f"raw channel {i}")
            for i in range(7)
        ]
        view = HealthView(self.guild, owner.id, rows, selected="Games")
        interaction = self.interaction(owner)
        before = [(c.id, c.name) for c in self.guild.channels]
        before_db = db.current_path().read_bytes()
        self.assertIn("Page 1 of 3", view.text())
        self.assertEqual(view.text().count("Game channel configuration"), 3)
        await view.next_page(interaction)
        self.assertIn("Page 2 of 3", view.text())
        await view.next_page(self.interaction(owner))
        self.assertIn("Page 3 of 3", view.text())
        self.assertEqual(view.text().count("Game channel configuration"), 1)
        await view.next_page(self.interaction(owner))
        self.assertEqual(view.page, 2)
        self.assertEqual(before, [(c.id, c.name) for c in self.guild.channels])
        self.assertNotIn("raw channel", view.text())
        self.assertEqual(before_db, db.current_path().read_bytes())

    async def test_review_action_routes_only_visible_allowed_destination(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        interaction = self.interaction(owner)
        fake_view = SimpleNamespace(text=lambda: "Games management")
        with patch("cogs.game_channels.GamesMenu", return_value=fake_view) as menu:
            await view.open_destination(interaction, "games")
        menu.assert_called_once_with(self.guild, owner.id)
        interaction.response.edit_message.assert_awaited_once_with(
            content="Games management", view=fake_view)
        interaction = self.interaction(owner)
        await view.open_destination(interaction, "support")
        interaction.response.send_message.assert_awaited_once()
        interaction.response.edit_message.assert_not_awaited()

    async def test_cross_guild_callback_denied_even_for_same_admin(self):
        owner = self.owner()
        view = HealthView(self.guild, owner.id, self.findings())
        interaction = self.interaction(owner)
        interaction.guild = SimpleNamespace(id=self.guild.id + 1)
        self.assertFalse(await view.interaction_check(interaction))
        interaction.response.send_message.assert_awaited_once()

    async def test_admin_cannot_open_owner_only_support_repair(self):
        self.owner()
        admin = SimpleNamespace(id=43, guild=self.guild,
                                guild_permissions=discord.Permissions(administrator=True), roles=[])
        view = HealthView(self.guild, admin.id, [
            Finding("Database", "PASS", "ok"),
            Finding("Ticket System", "MANUAL_REVIEW", "private detail"),
        ])
        interaction = self.interaction(admin)
        with patch("cogs.ticket_entry_repair.open_management", AsyncMock()) as repair:
            await view.open_destination(interaction, "support")
        repair.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()

    def test_dashboard_contains_no_more_than_three_action_titles(self):
        rows = [Finding("Database", "PASS", "ok")] + [
            Finding(name, "MANUAL_REVIEW", "raw") for name in (
                "Host permissions", "Game channel", "Game role", "Ticket System",
                "Staff suggestions privacy", "Affiliate Stats")
        ]
        text = dashboard(rows)
        self.assertIn("1. **", text)
        self.assertIn("3. **", text)
        self.assertNotIn("4. **", text)
        self.assertLess(len(text), 1900)
