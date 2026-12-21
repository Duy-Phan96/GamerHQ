"""Integrated offline member journey over the existing role and profile services."""
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord
import test_role_settings as fixtures

from cogs.game_selector import GameSelectionSession
from database import db
from services import member_profile_service as profiles
from services import role_panel_service as panels
from services import role_service as roles


class MemberJourneyTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.RoleSettingsTests.setUp
    asyncSetUp = fixtures.RoleSettingsTests.asyncSetUp
    interaction = fixtures.RoleSettingsTests.interaction

    def second_member(self):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild = 78, self.guild
        member.bot = False
        member.name = member.display_name = "Second member"
        member.joined_at = None
        member.roles = []

        async def add(*items, **kwargs):
            member.roles.extend(role for role in items if role not in member.roles)

        async def remove(*items, **kwargs):
            member.roles[:] = [role for role in member.roles if role not in items]

        member.add_roles = AsyncMock(side_effect=add)
        member.remove_roles = AsyncMock(side_effect=remove)
        self.guild.members.append(member)
        members = {m.id: m for m in self.guild.members}
        self.guild.get_member = members.get
        self.guild.fetch_member = AsyncMock(side_effect=members.__getitem__)
        return member

    def reply_for(self, member):
        interaction = self.interaction()
        interaction.user = member
        return interaction

    async def test_select_profile_reopen_and_opt_out_for_two_members(self):
        first = self.member
        first.display_name = "First member"
        first.joined_at = None
        other = self.second_member()
        game_id = self.game["id"]
        game_role = self.guild.get_role(self.game["role_id"])
        unrelated = self.guild.custom
        first.roles.append(unrelated)
        game_name = self.game["name"]

        await roles.toggle_preference(first, "base", "pc", desired_enabled=True)
        await roles.ensure_lfg_roles(self.guild)  # retired from role sync; legacy helper
        await roles.toggle_preference(first, "lfg", str(game_id), desired_enabled=True)
        platform = roles.preference_role(self.guild, "base", "pc")
        notification = roles.preference_role(self.guild, "lfg", str(game_id))

        first_view = GameSelectionSession(first, db.get_selector_games())
        other_view = GameSelectionSession(other, db.get_selector_games())
        self.assertNotIn(game_id, first_view.selected)
        self.assertNotIn(game_id, other_view.selected)

        denied = self.reply_for(other)
        await first_view.toggle(denied, game_id)
        denied.response.send_message.assert_awaited_once()
        self.assertTrue(denied.response.send_message.call_args.kwargs["ephemeral"])
        other.add_roles.assert_not_awaited()
        self.assertNotIn(game_role, first.roles)

        await first_view.toggle(self.reply_for(first), game_id)
        self.assertIn(game_role, first.roles)
        self.assertEqual(profiles.project_member_profile(first).games, (game_name,))
        self.assertEqual(profiles.project_member_profile(other).games, ())
        self.assertEqual(profiles.project_member_profile(other).platforms, ())

        # A newly opened private selector reads current member state, not the
        # previous panel's transient selection.
        reopened = GameSelectionSession(first, db.get_selector_games())
        self.assertIn(game_id, reopened.selected)
        self.assertNotIn(game_id, GameSelectionSession(other, db.get_selector_games()).selected)

        await other_view.toggle(self.reply_for(other), game_id)
        self.assertEqual(profiles.project_member_profile(other).games, (game_name,))
        before_roles = list(first.roles)
        before_other = list(other.roles)
        board_ids = set(self.board.messages)
        role_ids = {role.id for role in self.guild.roles}

        # Repeated board synchronization must not change existing selections.
        await panels.sync(self.guild)
        await panels.sync(self.guild)
        self.assertEqual(set(self.board.messages), board_ids)
        self.assertEqual({role.id for role in self.guild.roles}, role_ids)
        self.assertEqual(first.roles, before_roles)
        self.assertEqual(other.roles, before_other)

        await reopened.toggle(self.reply_for(first), game_id)
        self.assertNotIn(game_role, first.roles)
        self.assertCountEqual(first.roles, [unrelated, platform, notification])
        self.assertIn(game_role, other.roles)
        self.assertEqual(profiles.project_member_profile(first).games, ())
        self.assertEqual(profiles.project_member_profile(first).platforms, ("PC",))
        self.assertEqual(profiles.project_member_profile(other).games, (game_name,))
        self.assertIsNone(db.get_game_by_id(game_id)["channel_id"])

        # Read-only projections do not persist a second profile or alter roles.
        with db.connect() as conn:
            before = list(conn.iterdump())
        before_roles = list(first.roles)
        before_other = list(other.roles)
        for _ in range(2):
            profiles.project_member_profile(first)
            profiles.project_member_profile(other)
        with db.connect() as conn:
            self.assertEqual(list(conn.iterdump()), before)
        self.assertEqual(first.roles, before_roles)
        self.assertEqual(other.roles, before_other)
