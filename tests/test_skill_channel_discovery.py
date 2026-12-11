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
        self._roles = discord.utils.SnowflakeList(roles)

    def is_timed_out(self):
        return False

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
        self.position = ident
        self.send = AsyncMock(return_value=SimpleNamespace(id=9001))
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
    guild.get_channel_or_thread = lambda ident: next((c for c in channels if c.id == ident), None)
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


def test_discord_py_individual_and_synced_category_overwrites():
    """Exercise real discord.py permission resolution, not a visibility stub."""
    def role(guild, ident, **flags):
        value = object.__new__(discord.Role)
        value.guild, value.id = guild, ident
        value._permissions = discord.Permissions(**flags).value
        return value

    def overwrite(ident, kind, allow=None, deny=None):
        return {'id': str(ident), 'type': kind,
                'allow': str((allow or discord.Permissions.none()).value),
                'deny': str((deny or discord.Permissions.none()).value)}

    async def check():
        guild = SimpleNamespace(id=1, owner_id=20)
        everyone = role(guild, 1, view_channel=True, send_messages=True)
        admin_role = role(guild, 2, administrator=True)
        staff_role = role(guild, 3, manage_guild=True)
        roles = [everyone, admin_role, staff_role]
        bot, admin, staff = Member(guild, 10, [1]), Member(guild, 20, [1, 2]), Member(guild, 30, [1, 3])
        members = {member.id: member for member in (bot, admin, staff)}
        guild.me = bot
        guild.fetch_roles = AsyncMock(return_value=roles)
        guild.fetch_member = AsyncMock(side_effect=members.get)
        deny_public = overwrite(1, 0, deny=discord.Permissions(view_channel=True))
        allow_bot = overwrite(10, 1, allow=discord.Permissions(view_channel=True, send_messages=True))
        allow_staff = overwrite(3, 0, allow=discord.Permissions(view_channel=True))
        synced = [deny_public, allow_bot, allow_staff]
        category = discord.CategoryChannel(state=None, guild=guild, data={
            'id': '100', 'name': 'Staff fixture', 'position': 1, 'permission_overwrites': synced,
        })

        def text_channel(ident, overwrites):
            return discord.TextChannel(state=None, guild=guild, data={
                'id': str(ident), 'name': f'fixture-{ident}', 'type': 0, 'position': 1,
                'parent_id': '100', 'permission_overwrites': overwrites,
            })

        channel = text_channel(101, synced)
        denied = text_channel(102, [deny_public, allow_staff,
                                    overwrite(10, 1, allow=discord.Permissions(view_channel=True),
                                              deny=discord.Permissions(send_messages=True))])
        actor_denied = text_channel(103, [deny_public, allow_bot])
        channels = [category, channel, denied, actor_denied]
        guild.fetch_channels = AsyncMock(return_value=channels)
        guild.fetch_channel = AsyncMock(side_effect=lambda ident: next(c for c in channels if c.id == ident))
        assert not everyone.permissions.administrator
        assert {choice.id for choice in await message_channels(guild, actor_id=20)} == {101, 103}
        assert {choice.id for choice in await message_channels(guild, actor_id=30)} == {101}
        assert (await require_message_channel(guild, channel_id=101, actor_id=30)).id == 101
        with pytest.raises(HostPermissionDeniedError, match='Send Messages'):
            await require_message_channel(guild, channel_id=102, actor_id=20)
        with pytest.raises(HostPermissionDeniedError):
            await require_message_channel(guild, channel_id=103, actor_id=30)
    asyncio.run(check())


def test_adapter_delivery_revalidates_current_permissions_and_read_only_stays_read_only():
    from hosts.gamerhq.skill_discord import GamerHQDiscordAdapter
    from hosts.gamerhq.skill_host import CapabilityPermissions
    from skill_runtime.contracts.capabilities import SkillCapability

    async def check():
        guild, channels = fixture()
        capabilities = (SkillCapability.DISCORD_CHANNELS_READ.value, SkillCapability.DISCORD_MESSAGES_SEND.value)
        adapter = GamerHQDiscordAdapter(guild=guild, skill_id='fixture-skill',
                                       permissions=CapabilityPermissions(capabilities, available=capabilities))
        channel = channels[2]
        assert (await adapter.get_channel(channel_id=channel.id)).id == channel.id
        assert await adapter.send_message(channel_id=channel.id, content='fixture') == 9001
        channel.bot_send = False
        assert (await adapter.get_channel(channel_id=channel.id)).id == channel.id
        with pytest.raises(HostPermissionDeniedError):
            await adapter.send_message(channel_id=channel.id, content='fixture')
        channel.send.assert_awaited_once()
        channel.bot_view = False
        with pytest.raises(HostPermissionDeniedError):
            await adapter.get_channel(channel_id=channel.id)
    asyncio.run(check())


def test_runtime_scopes_discovery_and_save_before_management_handler(tmp_path):
    from dataclasses import replace
    from database import tenants
    from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
    from skill_runtime.contracts.capabilities import SkillCapability
    from skill_runtime.runtime.management_router import SkillManagementError
    from tests.test_skill_discord_host import FakeSkill

    async def check():
        guild, channels = fixture()
        runtime = GamerHQSkillRuntime(SimpleNamespace(get_guild=lambda ident: guild if ident == guild.id else None))
        skill = FakeSkill((SkillCapability.DISCORD_CHANNELS_READ.value, SkillCapability.DISCORD_MESSAGES_SEND.value))
        skill.manifest = replace(skill.manifest, id='recurring-posts')
        runtime.register(skill)
        runtime.state.is_installed = AsyncMock(return_value=True)
        runtime.state.is_enabled = AsyncMock(return_value=True)
        runtime.management.call = AsyncMock(return_value={'valid': True})
        runtime.state.set_configured = AsyncMock()
        args = dict(guild_id=1, skill_id='recurring-posts', actor_id=20)
        assert {choice.id for choice in await runtime.list_message_channels(**args)} == {101, 102}
        for contract in ('recurring-posts.validate.v1', 'recurring-posts.create.v1', 'recurring-posts.update.v1'):
            with pytest.raises(SkillManagementError):
                await runtime.call_management(**args, contract_id=contract, payload={'channelId': 104})
        runtime.management.call.assert_not_awaited()
        await runtime.call_management(**args, contract_id='recurring-posts.validate.v1', payload={'channelId': 102})
        runtime.management.call.assert_awaited_once()
        channels[2].bot_send = False
        with pytest.raises(SkillManagementError):
            await runtime.call_management(**args, contract_id='recurring-posts.create.v1', payload={'channelId': 102})
        runtime.management.call.assert_awaited_once()
        runtime.state.is_enabled.return_value = False
        with pytest.raises(SkillManagementError):
            await runtime.list_message_channels(**args)
        database = tmp_path / 'fixture.sqlite'
        database.touch()
        store = tenants.GuildTenantStore(primary_guild=2, primary_database=database, tenant_directory=tmp_path)
        with store.scope(2):
            with pytest.raises(PermissionError):
                await runtime.list_message_channels(**args)
    asyncio.run(check())


def test_generic_web_resource_projection_requires_current_actor_visibility():
    from hosts.gamerhq.web_platform import GamerHQWebPlatformService, WebPlatformAuthorizationError

    async def check():
        guild, _ = fixture()
        service = GamerHQWebPlatformService(bot=SimpleNamespace(get_guild=lambda _: guild), skill_runtime=None)
        args = dict(guild_id=1, authorized_guild_ids=[1])
        choices = await service.list_discord_channels(**args, actor_id=20)
        assert next(item for item in choices if item['id'] == '102')['private']
        assert not next(item for item in choices if item['id'] == '104')['canSendMessages']
        manager_choices = await service.list_discord_channels(**args, actor_id=30)
        assert not {'100', '102', '103'} & {item['id'] for item in manager_choices}
        with pytest.raises(WebPlatformAuthorizationError):
            await service.list_discord_channels(**args, actor_id=40)
    asyncio.run(check())


def test_real_guild_serverhome_does_not_abort_message_destination_discovery():
    """Reproduce the known raw type-20 decoder failure using the pinned library."""
    from unittest.mock import PropertyMock, patch
    from tests.test_serverhome_setup_inventory import fixture as inventory_fixture

    async def check():
        guild, raw = inventory_fixture()
        def role(ident, **flags):
            value = object.__new__(discord.Role)
            value.guild, value.id = guild, ident
            value._permissions = discord.Permissions(**flags).value
            return value

        everyone = role(guild.id, view_channel=True, send_messages=True)
        manager = role(112, administrator=True)
        bot = Member(guild, 10, [guild.id])
        actor = Member(guild, 20, [guild.id, 112])
        members = {member.id: member for member in (bot, actor)}
        deny = {'id': str(guild.id), 'type': 0, 'allow': '0',
                'deny': str(discord.Permissions(view_channel=True).value)}
        allow_bot = {'id': str(bot.id), 'type': 1, 'deny': '0',
                     'allow': str(discord.Permissions(view_channel=True, send_messages=True).value)}
        raw.extend([
            {'id': '224', 'type': 0, 'name': 'staff-fixture', 'position': 1,
             'parent_id': '222', 'permission_overwrites': [deny, allow_bot]},
            {'id': '225', 'type': 0, 'name': 'hidden-fixture', 'position': 2,
             'parent_id': '222', 'permission_overwrites': [deny]},
        ])
        with (
            patch.object(discord.Guild, 'me', new_callable=PropertyMock, return_value=bot),
            patch.object(discord.Guild, 'fetch_roles', new_callable=AsyncMock, return_value=[everyone, manager]),
            patch.object(discord.Guild, 'fetch_member', new_callable=AsyncMock, side_effect=members.get),
            patch.object(type(guild._state.http), 'get_all_guild_channels', new_callable=AsyncMock) as rest,
        ):
            rest.return_value = raw
            # The previous RC19 snapshot used this exact failing path.
            with pytest.raises(discord.InvalidData):
                await guild.fetch_channels()
            # Exercise the actual service, not just the inventory helper.
            choices = await message_channels(guild, actor_id=actor.id)
            assert {choice.id for choice in choices} == {223, 224}
            assert next(choice for choice in choices if choice.id == 224).private
            assert list(guild.channels) == []  # never use stale Gateway state
            # Unknown or malformed opaque resources still fail closed.
            rest.return_value = [dict(row, type=99) if row['type'] == 20 else row for row in raw]
            with pytest.raises(ValueError, match='Unsupported Discord channel type'):
                await message_channels(guild, actor_id=actor.id)
            rest.return_value = [dict(row, parent_id='222') if row['type'] == 20 else row for row in raw]
            with pytest.raises(ValueError, match='Unsupported ServerHome resource shape'):
                await message_channels(guild, actor_id=actor.id)
    asyncio.run(check())
