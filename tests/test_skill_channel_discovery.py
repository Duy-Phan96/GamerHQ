"""Offline coverage for the Host message-destination permission boundary."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from services.skill_channels import message_channels, require_message_channel, require_readable_text_channel
from skill_runtime.contracts.errors import HostPermissionDeniedError, ResourceNotFoundError


class Member:
    def __init__(self, guild, ident, roles):
        self.guild, self.id, self.roles = guild, ident, roles

    @property
    def guild_permissions(self):
        result = discord.Permissions.none()
        for role_id in self.roles:
            result = result | self.guild.get_role(role_id).permissions
        return result


class Channel:
    def __init__(self, guild, ident, *, kind=discord.ChannelType.text, private=False, bot_send=True, bot_view=True, category_id=None):
        self.guild, self.id, self.type = guild, ident, kind
        self.name = f'fixture-{ident}'
        self.category_id = category_id
        self.private, self.bot_send, self.bot_view = private, bot_send, bot_view

    def permissions_for(self, subject):
        if subject.id == 1:  # @everyone
            return discord.Permissions(view_channel=not self.private)
        if subject.id == 10:  # explicit bot overwrite
            return discord.Permissions(view_channel=self.bot_view, send_messages=self.bot_send)
        if subject.guild_permissions.administrator:
            return discord.Permissions.all()
        return discord.Permissions(view_channel=not self.private)


def fixture():
    guild = SimpleNamespace(id=1, owner_id=20)
    roles = [SimpleNamespace(id=1, permissions=discord.Permissions.none()),
             SimpleNamespace(id=2, permissions=discord.Permissions(administrator=True)),
             SimpleNamespace(id=3, permissions=discord.Permissions(manage_guild=True))]
    bot = Member(guild, 10, [1])
    admin = Member(guild, 20, [1, 2])
    manager = Member(guild, 30, [1, 3])
    normal = Member(guild, 40, [1])
    members = {member.id: member for member in (bot, admin, manager, normal)}
    channels = [Channel(guild, 100, kind=discord.ChannelType.category, private=True),
                Channel(guild, 101),
                Channel(guild, 102, private=True, category_id=100),
                Channel(guild, 103, private=True, bot_view=False, category_id=100),
                Channel(guild, 104, bot_send=False),
                Channel(guild, 105, kind=discord.ChannelType.voice)]
    guild.me = bot
    guild.fetch_roles = AsyncMock(return_value=roles)
    guild.fetch_member = AsyncMock(side_effect=lambda ident: members[ident])
    guild.fetch_channels = AsyncMock(side_effect=lambda: list(channels))
    guild.fetch_channel = AsyncMock(side_effect=lambda ident: next((c for c in channels if c.id == ident), None))
    return guild, channels


def test_private_and_public_choices_use_effective_permissions():
    async def check():
        guild, channels = fixture()
        choices = await message_channels(guild, actor_id=20)
        assert {choice.id for choice in choices} == {101, 102}
        private = next(choice for choice in choices if choice.id == 102)
        assert private.private and private.category == 'fixture-100'
        assert (await require_message_channel(guild, channel_id=102, actor_id=20)).id == 102
        assert {choice.id for choice in await message_channels(guild, actor_id=30)} == {101}
        with pytest.raises(HostPermissionDeniedError):
            await message_channels(guild, actor_id=40)
        with pytest.raises(HostPermissionDeniedError):
            await require_message_channel(guild, channel_id=102, actor_id=30)
        with pytest.raises(HostPermissionDeniedError):
            await require_message_channel(guild, channel_id=103, actor_id=20)
        with pytest.raises(HostPermissionDeniedError):
            await require_message_channel(guild, channel_id=104, actor_id=20)
        assert (await require_readable_text_channel(guild, channel_id=104)).id == 104
        with pytest.raises(ResourceNotFoundError):
            await require_message_channel(guild, channel_id=105, actor_id=20)
    asyncio.run(check())


def test_refresh_and_revocation_and_cross_guild():
    async def check():
        guild, channels = fixture()
        assert {choice.id for choice in await message_channels(guild, actor_id=20)} == {101, 102}
        channels.append(Channel(guild, 106, private=True))
        channels[2].bot_send = False
        foreign = Channel(SimpleNamespace(id=2), 107)
        channels.append(foreign)
        assert {choice.id for choice in await message_channels(guild, actor_id=20)} == {101, 106}
        with pytest.raises(HostPermissionDeniedError):
            await require_message_channel(guild, channel_id=102)
        with pytest.raises(ResourceNotFoundError):
            await require_message_channel(guild, channel_id=107, actor_id=20)
    asyncio.run(check())
