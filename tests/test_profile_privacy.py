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
                    self.assertNotIn("file", reply.await_args.kwargs)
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

    async def test_overflow_export_stays_private_and_progression_entry_is_preserved(self):
        from services.member_profile_service import MemberProfile
        guild = SimpleNamespace(id=1)
        actor, other = member(7, guild), member(8, guild)
        games = tuple(f"Game {i:03d} " + "🎮" * 30 for i in range(70))
        for target in (actor, other):
            with self.subTest(target=target.id):
                interaction = SimpleNamespace(
                    guild=guild, user=actor,
                    app_permissions=discord.Permissions(attach_files=True),
                    filesize_limit=8 * 1024 * 1024,
                    response=SimpleNamespace(send_message=AsyncMock()),
                )
                profile = MemberProfile(target.id, "Player", None, (), (), ("PC",), games, False)
                with (
                    patch.object(cog, "project_member_profile", return_value=profile) as project,
                    patch.object(cog, "supports_member_progression", return_value=True),
                    patch.object(cog, "ProgressionProfileEntry") as entry,
                ):
                    await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, target)
                    project.assert_called_once_with(target)
                    reply = interaction.response.send_message
                    reply.assert_awaited_once()
                    kwargs = reply.await_args.kwargs
                    self.assertIs(kwargs["ephemeral"], True)
                    self.assertEqual("view" in kwargs, target.id == actor.id)
                    if target.id == actor.id:
                        entry.assert_called_once_with(interaction)
                    else:
                        entry.assert_not_called()
                    exported = kwargs["file"]
                    try:
                        self.assertEqual(exported.fp.read().decode("utf-8"), "\n".join(games) + "\n")
                        self.assertLessEqual(len(kwargs["embed"].fields[0].value.encode("utf-16-le")) // 2, 1024)
                    finally:
                        exported.close()
                        exported.fp.close()

    async def test_unavailable_export_does_not_block_private_profile(self):
        from services.member_profile_service import MemberProfile
        guild = SimpleNamespace(id=1)
        actor = member(7, guild)
        games = tuple(f"Game {i:03d} " + "🎮" * 30 for i in range(70))
        profile = MemberProfile(actor.id, "Player", None, (), (), ("PC",), games, False)
        for allowed, limit in ((False, 8 * 1024 * 1024), (True, 1)):
            with self.subTest(attach_files=allowed, filesize_limit=limit):
                interaction = SimpleNamespace(
                    guild=guild, user=actor,
                    app_permissions=discord.Permissions(attach_files=allowed),
                    filesize_limit=limit,
                    response=SimpleNamespace(send_message=AsyncMock()),
                )
                export = cog.profile_game_list_file(profile)
                with (
                    patch.object(cog, "project_member_profile", return_value=profile),
                    patch.object(cog, "profile_game_list_file", return_value=export),
                    patch.object(cog, "supports_member_progression", return_value=True),
                    patch.object(cog, "ProgressionProfileEntry") as entry,
                ):
                    await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, None)
                    reply = interaction.response.send_message
                    reply.assert_awaited_once()
                    kwargs = reply.await_args.kwargs
                    self.assertIs(kwargs["ephemeral"], True)
                    self.assertIs(kwargs["view"], entry.return_value)
                    self.assertNotIn("file", kwargs)
                    self.assertIn("cannot be attached here", kwargs["content"])
                    self.assertIn("**Platforms:** PC", kwargs["embed"].fields[0].value)
                    self.assertTrue(export.fp.closed)
