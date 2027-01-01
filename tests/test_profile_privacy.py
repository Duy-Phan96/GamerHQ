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
    def setUp(self):
        switch = patch.object(cog.friend_invites, "is_enabled", return_value=False)
        self.friend_links = switch.start()
        self.addCleanup(switch.stop)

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

    async def test_invite_friends_only_in_the_own_profile(self):
        self.friend_links.return_value = True
        guild = SimpleNamespace(id=1)
        actor, other = member(7, guild), member(8, guild)
        other.bot = False
        for target, shown in ((None, True), (other, False)):
            interaction = SimpleNamespace(guild=guild, user=actor, response=SimpleNamespace(send_message=AsyncMock()))
            with patch.object(cog, "project_member_profile"), patch.object(cog, "profile_embed"), \
                 patch.object(cog, "supports_member_progression", return_value=False), \
                 patch.object(cog.member_card_buttons, "view", return_value=discord.ui.View()), \
                 patch.object(cog.directory, "published_card", return_value=None):
                await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, target)
            view = interaction.response.send_message.await_args.kwargs["view"]
            self.assertEqual("Invite Friends" in [item.label for item in view.children], shown)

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


class OtherMemberCardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        switch = patch.object(cog.friend_invites, "is_enabled", return_value=False)
        self.friend_links = switch.start()
        self.addCleanup(switch.stop)

    async def test_other_member_shows_their_published_card_privately(self):
        guild = SimpleNamespace(id=1)
        actor, other = member(7, guild), member(8, guild)
        interaction = SimpleNamespace(guild=guild, user=actor, response=SimpleNamespace(send_message=AsyncMock()))
        card = discord.Embed(description="card")
        with patch.object(cog, "project_member_profile"), \
             patch.object(cog.directory, "published_card", return_value=(card, "https://discord.com/channels/1/2/3")) as lookup:
            await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, other)
        lookup.assert_called_once_with(other)
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertIs(kwargs["ephemeral"], True)
        self.assertIs(kwargs["embed"], card)
        self.assertIn("https://discord.com/channels/1/2/3", kwargs["content"])
        self.assertNotIn("view", kwargs)

    async def test_other_member_gets_the_card_buttons_with_and_without_a_card(self):
        guild = SimpleNamespace(id=1)
        actor, other = member(7, guild), member(8, guild)
        other.bot = False
        for card in ((discord.Embed(description="card"), "https://discord.com/channels/1/2/3"), None):
            interaction = SimpleNamespace(guild=guild, user=actor, response=SimpleNamespace(send_message=AsyncMock()))
            with patch.object(cog, "project_member_profile"), patch.object(cog, "profile_embed"), \
                 patch.object(cog, "profile_game_list_file", return_value=None), \
                 patch.object(cog.member_card_buttons, "view", return_value="buttons") as view, \
                 patch.object(cog.directory, "published_card", return_value=card):
                await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, other)
            view.assert_called_once_with(1, 8)
            self.assertEqual(interaction.response.send_message.await_args.kwargs["view"], "buttons")

    async def test_own_profile_never_looks_up_a_card(self):
        guild = SimpleNamespace(id=1)
        actor = member(7, guild)
        interaction = SimpleNamespace(guild=guild, user=actor, response=SimpleNamespace(send_message=AsyncMock()))
        with patch.object(cog, "project_member_profile"), patch.object(cog, "profile_embed"), \
             patch.object(cog, "supports_member_progression", return_value=False), \
             patch.object(cog.directory, "published_card") as lookup:
            await cog.Profile.profile.callback(cog.Profile(MagicMock()), interaction, None)
        lookup.assert_not_called()

    def test_unpublished_or_old_membership_has_no_card(self):
        from services import profile_directory_service as directory
        target = member(8, SimpleNamespace(id=1))
        target.bot = False
        for record in (None, {"state": "draft", "message_id": None, "channel_id": None, "membership_epoch": 5}):
            with patch.object(directory.store, "get", return_value=record):
                self.assertIsNone(directory.published_card(target))
        record = {"state": "published", "message_id": 3, "channel_id": 2, "membership_epoch": 4}
        with patch.object(directory.store, "get", return_value=record), \
             patch.object(directory, "membership_epoch", return_value=5):
            self.assertIsNone(directory.published_card(target))
        with patch.object(directory.store, "get", return_value=record), \
             patch.object(directory, "membership_epoch", return_value=4), \
             patch.object(directory, "render", return_value="embed"):
            self.assertEqual(directory.published_card(target), ("embed", "https://discord.com/channels/1/2/3"))
