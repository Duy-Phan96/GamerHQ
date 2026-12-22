"""Offline owner authorization and readback for the template system destination."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from services import template_system_messages as system
from services.server_templates import GAMERHQ
from services.server_service import ServerMessageError


class TemplateSystemMessagesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.owner = SimpleNamespace(id=77)
        self.guild = SimpleNamespace(id=101, owner_id=77, default_role=object(),
                                     me=SimpleNamespace(id=88))
        self.flags = 7
        self.authority = SimpleNamespace(id=101, owner_id=77, _system_channel_id=201,
                                         system_channel_flags=SimpleNamespace(value=self.flags))
        self.client = SimpleNamespace(fetch_guild=AsyncMock(side_effect=lambda ident: self.authority))
        self.old = MagicMock(spec=discord.TextChannel)
        self.old.id, self.old.guild, self.old.name = 201, self.guild, "Allgemein"
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.id, self.channel.guild, self.channel.name = 202, self.guild, "introductions"
        self.channel.category_id = 203
        self.channel.is_nsfw.return_value = False
        self.channel.topic = None
        self.channel.permissions_for.return_value = discord.Permissions(view_channel=True, read_message_history=True)
        self.parent = MagicMock(spec=discord.CategoryChannel)
        self.parent.id, self.parent.guild = 203, self.guild
        self.parent.permissions_for.return_value = discord.Permissions(view_channel=True)
        self.guild.fetch_channels = AsyncMock(return_value=[self.old, self.channel, self.parent])
        self.guild.fetch_member = AsyncMock(return_value=SimpleNamespace(
            id=88, guild=self.guild, guild_permissions=discord.Permissions(manage_guild=True)))
        async def edit(**kwargs):
            self.authority._system_channel_id = kwargs["system_channel"].id
        self.guild.edit = AsyncMock(side_effect=edit)
        self.store = {"managed_channel:101:introductions": "202", "managed_category:101:community": "203"}
        self.owned = set()
        for item in (patch.object(system.db, "get_setting", side_effect=self.store.get),
                     patch.object(system.structure, "channel_mapping", return_value="introductions"),
                     patch.object(system.structure, "category_mapping", return_value="community"),
                     patch.object(system, "owned_ids", side_effect=lambda guild: self.owned)):
            item.start()
            self.addCleanup(item.stop)
        system._locks.clear()

    async def preview(self):
        return await system.review(self.guild, self.owner, self.client, GAMERHQ)

    async def test_preview_and_confirm_only_change_system_channel(self):
        plan = await self.preview()
        self.assertEqual((plan["before"], plan["target"]), (201, 202))
        self.guild.edit.assert_not_awaited()
        self.assertTrue(await system.confirm(self.guild, self.owner, self.client, GAMERHQ, plan))
        self.guild.edit.assert_awaited_once_with(system_channel=self.channel,
            reason="Owner-confirmed GamerHQ template system messages")
        self.assertEqual(self.authority.system_channel_flags.value, self.flags)
        self.assertFalse(await system.confirm(self.guild, self.owner, self.client, GAMERHQ, await self.preview()))
        self.guild.edit.assert_awaited_once()

    async def test_stale_review_and_owner_change_block_write(self):
        plan = await self.preview()
        self.authority._system_channel_id = None
        with self.assertRaisesRegex(ServerMessageError, "changed"):
            await system.confirm(self.guild, self.owner, self.client, GAMERHQ, plan)
        self.authority.owner_id = 99
        with self.assertRaisesRegex(ServerMessageError, "ownership"):
            await self.preview()
        self.guild.edit.assert_not_awaited()

    async def test_private_skill_owned_or_unmapped_target_is_rejected(self):
        self.owned.add(202)
        with self.assertRaisesRegex(ServerMessageError, "verified public"):
            await self.preview()
        self.owned.clear()
        self.channel.permissions_for.return_value = discord.Permissions.none()
        with self.assertRaisesRegex(ServerMessageError, "verified public"):
            await self.preview()
        self.store.pop("managed_channel:101:introductions")
        with self.assertRaisesRegex(ServerMessageError, "Community"):
            await self.preview()
        self.guild.edit.assert_not_awaited()

    async def test_uncertain_readback_does_not_report_success(self):
        plan = await self.preview()
        self.guild.edit.side_effect = None
        with self.assertRaisesRegex(ServerMessageError, "not fully verified"):
            await system.confirm(self.guild, self.owner, self.client, GAMERHQ, plan)
        self.guild.edit.assert_awaited_once()
