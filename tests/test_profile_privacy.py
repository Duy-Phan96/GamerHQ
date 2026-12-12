"""Regression coverage for requester-only profile responses."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import profile as cog


def member(ident, guild):
    result = MagicMock(spec=discord.Member)
    result.id, result.guild = ident, guild
    return result


class ProfilePrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_profile_responses_are_private(self):
        guild = SimpleNamespace(id=1)
        actor = member(7, guild)
        other = member(8, guild)
        for target, supported, has_view in (
            (None, True, True),
            (actor, True, True),
            (None, False, False),
            (other, True, False),
        ):
            with self.subTest(target=target, supported=supported):
                interaction = SimpleNamespace(
                    guild=guild, user=actor,
                    response=SimpleNamespace(send_message=AsyncMock()),
                )
                instance = cog.Profile(MagicMock())
                with patch.object(cog, "project_member_profile") as project, \
                     patch.object(cog, "profile_embed") as embed, \
                     patch.object(cog, "supports_member_progression", return_value=supported), \
                     patch.object(cog, "ProgressionProfileEntry") as entry:
                    await cog.Profile.profile.callback(instance, interaction, target)
                    project.assert_called_once_with(target or actor)
                    reply = interaction.response.send_message
                    reply.assert_awaited_once()
                    self.assertIs(reply.await_args.kwargs["ephemeral"], True)
                    self.assertIs(reply.await_args.kwargs["embed"], embed.return_value)
                    self.assertEqual("view" in reply.await_args.kwargs, has_view)
                    if has_view:
                        entry.assert_called_once_with(interaction)
                        self.assertIs(reply.await_args.kwargs["view"], entry.return_value)
                    else:
                        entry.assert_not_called()

    async def test_dm_and_foreign_member_rejected_privately(self):
        guild = SimpleNamespace(id=1)
        actor = member(7, guild)
        for current, target in ((None, None), (guild, member(8, SimpleNamespace(id=2)))):
            interaction = SimpleNamespace(
                guild=current, user=actor,
                response=SimpleNamespace(send_message=AsyncMock()),
            )
            with patch.object(cog, "project_member_profile") as project:
                await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, target)
                project.assert_not_called()
                reply = interaction.response.send_message
                reply.assert_awaited_once()
                self.assertIs(reply.await_args.kwargs["ephemeral"], True)
                self.assertNotIn("embed", reply.await_args.kwargs)
