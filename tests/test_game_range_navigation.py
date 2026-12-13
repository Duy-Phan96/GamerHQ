"""Private selector navigation: bounded components and no role writes."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import discord

from cogs.game_selector import GameSelectionSession, POPULAR
from database import db


class GameRangeNavigationTests(unittest.IsolatedAsyncioTestCase):
    def make_view(self, names, selected=()):
        games = [{"id": i + 1, "name": name, "role_id": 1000 + i}
                 for i, name in enumerate(names)]
        guild = SimpleNamespace(id=42, members=[])
        member = SimpleNamespace(id=99, guild=guild,
                                 roles=[SimpleNamespace(id=1000 + i) for i in selected])
        guild.members.append(member)
        self.member = member
        self.guild = guild
        return GameSelectionSession(member, games)

    def interaction(self, *, member=None, guild=None):
        return SimpleNamespace(
            user=member or self.member, guild=guild or self.guild,
            response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()),
        )

    @staticmethod
    def button(view, prefix):
        return next(button for button in view.children if button.label.startswith(prefix))

    async def test_first_middle_last_skip_empty_ranges_without_wrap(self):
        view = self.make_view(["Apex", "Minecraft", "Valorant", "123 Game"])
        await view.navigate(self.interaction(), group="A–E")
        self.assertTrue(self.button(view, "◀ Previous Range").disabled)
        forward = self.button(view, "Next Range")
        self.assertIn("K–O", forward.label)
        await forward.callback(self.interaction())
        self.assertEqual((view.current_group, view.page), ("K–O", 0))
        self.assertFalse(self.button(view, "◀ Previous Range").disabled)
        await self.button(view, "Next Range").callback(self.interaction())
        self.assertEqual(view.current_group, "U–Z")
        await self.button(view, "Next Range").callback(self.interaction())
        self.assertEqual(view.current_group, "#")
        end = self.button(view, "Next Range")
        self.assertTrue(end.disabled)
        interaction = self.interaction()
        await end.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertEqual(view.current_group, "#")
        await self.button(view, "◀ Previous Range").callback(self.interaction())
        self.assertEqual(view.current_group, "U–Z")

    async def test_range_navigation_preserves_selections_and_uses_no_role_or_db_writes(self):
        view = self.make_view(["Apex", "Minecraft", "Valorant"], selected=(0, 1))
        before = set(view.selected)
        roles = list(self.member.roles)
        with patch("cogs.game_selector.set_game_selection", AsyncMock()) as mutate, \
             patch.object(db, "get_selector_games", side_effect=AssertionError("unexpected DB lookup")), \
             patch("cogs.game_selector.member_counts", side_effect=AssertionError("unexpected reranking")):
            await view.navigate(self.interaction(), group="A–E")
            await self.button(view, "Next Range").callback(self.interaction())
            self.assertEqual(self.button(view, "✅ Minecraft").style, discord.ButtonStyle.success)
            await self.button(view, "◀ Previous Range").callback(self.interaction())
            self.assertEqual(self.button(view, "✅ Apex").style, discord.ButtonStyle.success)
            mutate.assert_not_awaited()
        self.assertEqual(view.selected, before)
        self.assertEqual(self.member.roles, roles)

    async def test_range_and_page_navigation_are_distinct_and_bounded(self):
        view = self.make_view([f"A Game {i:02}" for i in range(32)] + ["Minecraft"])
        self.assertEqual(view.current_group, POPULAR)
        self.assertEqual(sum(b.label.startswith("➕ ") for b in view.children), 20)
        await view.navigate(self.interaction(), group="A–E")
        reached = []
        for page in range(view.page_count()):
            self.assertEqual(view.page, page)
            reached += [b.custom_id for b in view.children if b.label.startswith("➕ ")]
            self.assertLessEqual(len(view.children), 25)
            self.assertLessEqual(max(Counter(b.row for b in view.children).values()), 5)
            if page + 1 < view.page_count():
                await self.button(view, "Next ▶").callback(self.interaction())
        self.assertEqual(len(reached), 32)
        self.assertEqual(len(set(reached)), 32)
        await self.button(view, "Next Range").callback(self.interaction())
        self.assertEqual((view.current_group, view.page), ("K–O", 0))
        await self.button(view, "◀ Previous Range").callback(self.interaction())
        self.assertEqual((view.current_group, view.page), ("A–E", 0))
        await self.button(view, "Browse A–Z").callback(self.interaction())
        self.assertTrue(view.browsing)
        await self.button(view, "Back to Popular").callback(self.interaction())
        self.assertEqual(view.current_group, POPULAR)

    async def test_stale_foreign_busy_and_closed_callbacks_are_rejected(self):
        view = self.make_view(["Apex", "Minecraft", "Valorant"])
        await view.navigate(self.interaction(), group="A–E")
        button = self.button(view, "Next Range")
        for interaction in (
            self.interaction(member=SimpleNamespace(id=777)),
            self.interaction(guild=SimpleNamespace(id=123)),
        ):
            await button.callback(interaction)
            interaction.response.send_message.assert_awaited_once()
            self.assertEqual(view.current_group, "A–E")
        view.busy = True
        busy = self.interaction()
        await button.callback(busy)
        busy.response.send_message.assert_awaited_once()
        view.busy = False
        await button.callback(self.interaction())
        self.assertEqual(view.current_group, "K–O")
        stale = self.interaction()
        await button.callback(stale)
        stale.response.send_message.assert_awaited_once()
        self.assertEqual(view.current_group, "K–O")
        view.finished = True
        closed = self.interaction()
        await self.button(view, "Next Range").callback(closed)
        closed.response.send_message.assert_awaited_once()
        self.assertEqual(view.current_group, "K–O")

    async def test_single_available_range_has_disabled_directions(self):
        view = self.make_view(["Minecraft"])
        await view.navigate(self.interaction(), group="K–O")
        self.assertTrue(self.button(view, "◀ Previous Range").disabled)
        self.assertTrue(self.button(view, "Next Range").disabled)
        self.assertIsNone(view.range_neighbor(-1))
        self.assertIsNone(view.range_neighbor(1))
