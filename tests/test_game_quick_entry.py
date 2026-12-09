"""Quick entry groups reuse the existing private selector without role mutations."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs.game_selector import GameSelectionSession, POPULAR
from cogs.games import open_game_selector


class GameQuickEntryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.games = [
            {"id": 1, "name": "Elden Ring", "role_id": 101},
            {"id": 2, "name": "Hearthstone", "role_id": 102},
            {"id": 3, "name": "Overwatch", "role_id": 103},
            {"id": 4, "name": "7 Days to Die", "role_id": 104},
            {"id": 5, "name": "World of Warcraft", "role_id": 105},
        ]
        self.guild = SimpleNamespace(id=1, members=[])
        self.member = SimpleNamespace(id=11, guild=self.guild, roles=[SimpleNamespace(id=102)])
        self.other = SimpleNamespace(id=12, guild=self.guild, roles=[SimpleNamespace(id=101)])
        self.guild.members = [self.member, self.other]

    async def test_default_and_direct_group_keep_existing_selection(self):
        default = GameSelectionSession(self.member, self.games)
        direct = GameSelectionSession(self.member, self.games, initial_group="F–J")
        self.addCleanup(default.stop)
        self.addCleanup(direct.stop)
        self.assertEqual(default.current_group, POPULAR)
        self.assertEqual(direct.current_group, "F–J")
        self.assertEqual(direct.page, 0)
        self.assertEqual(direct.selected, {2})
        self.assertEqual([g["id"] for g in direct.games_by_group["F–J"]], [2])
        self.assertTrue(any(b.label.startswith("✅ Hearthstone") for b in direct.children))

    async def test_private_entry_does_not_change_role_state(self):
        interaction = SimpleNamespace(user=self.member, guild=self.guild,
                                      response=SimpleNamespace(send_message=AsyncMock()))
        with patch("cogs.games.db.get_selector_games", return_value=self.games), \
             patch("cogs.game_selector.set_game_selection", new_callable=AsyncMock) as write:
            await open_game_selector(interaction, initial_group="A–E")
            write.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        session = kwargs["view"]
        self.addCleanup(session.stop)
        self.assertEqual(session.current_group, "A–E")
        self.assertEqual(session.selected, {2})
        outsider = SimpleNamespace(user=self.other, guild=self.guild,
                                    response=SimpleNamespace(send_message=AsyncMock()))
        self.assertFalse(await session.interaction_check(outsider))
        self.assertTrue(outsider.response.send_message.await_args.kwargs["ephemeral"])

    async def test_other_group_and_empty_range(self):
        session = GameSelectionSession(self.member, self.games, initial_group="#")
        self.addCleanup(session.stop)
        self.assertEqual([g["id"] for g in session.games_by_group["#"]], [4])
        interaction = SimpleNamespace(user=self.member, guild=self.guild,
                                      response=SimpleNamespace(send_message=AsyncMock()))
        with patch("cogs.games.db.get_selector_games", return_value=self.games), \
             patch("cogs.game_selector.set_game_selection", new_callable=AsyncMock) as write:
            await open_game_selector(interaction, initial_group="P–T")
            write.assert_not_awaited()
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertNotIn("view", kwargs)
        self.assertIn("No games", interaction.response.send_message.await_args.args[0])

    async def test_quick_entries_are_persistent_and_roundtrip_managed_renderer(self):
        from cogs.games import GameQuickEntryView, GAME_QUICK_ENTRIES
        from services import managed_message_service as managed
        view = GameQuickEntryView()
        self.addCleanup(view.stop)
        self.assertTrue(view.is_persistent())
        buttons = managed.serialize_view(view)
        self.assertEqual([b["target"] for b in buttons], list(GAME_QUICK_ENTRIES))
        rendered = managed.render(buttons)
        self.addCleanup(rendered.stop)
        self.assertEqual(managed.serialize_view(rendered), buttons)
