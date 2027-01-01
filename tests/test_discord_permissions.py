import asyncio
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock

import discord
import pytest

from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import discord_permissions as access
from skill_runtime.contracts import DiscordGuildPermission
from skill_runtime.contracts.manifest import validate_manifest
from tests.test_skill_discord_host import FakeSkill


class Member:
    id = 90

    @property
    def guild_permissions(self):
        return self.guild.default_role.permissions | self.guild.get_role(2).permissions


def guild_permissions_fixture(**flags):
    default = SimpleNamespace(id=1, permissions=discord.Permissions.none())
    host = SimpleNamespace(id=2, permissions=discord.Permissions(**flags))
    member = Member()
    guild = SimpleNamespace(id=1, owner_id=11, me=member, fetch_roles=AsyncMock(return_value=[default, host]),
                            fetch_member=AsyncMock(return_value=member))
    return guild, host


def test_core_install_url_requests_core_and_recommended_mask():
    query = parse_qs(urlparse(access.core_install_url(123)).query)
    granted = discord.Permissions(int(query['permissions'][0]))
    assert query['integration_type'] == ['0']
    assert set(query['scope'][0].split()) == {'bot', 'applications.commands'}
    assert granted.pin_messages
    assert granted.manage_messages
    assert set(access.TICKET_WRITE) <= set(access.CORE_INSTALL)
    assert granted == discord.Permissions(**dict.fromkeys((*access.CORE_INSTALL, *access.RECOMMENDED_INSTALL), True))
    assert granted.manage_threads and 'manage_threads' not in access.CORE_INSTALL
    assert granted.manage_guild and granted.move_members and granted.connect and granted.speak
    assert granted.create_instant_invite
    assert not (granted.administrator or granted.create_events)
    # Owner choice 2026-12-21: Discord server events are requested, never required.
    assert granted.manage_events and 'manage_events' not in access.CORE_INSTALL
    assert all(set(flags) <= set(access.CORE_INSTALL) for flags in access.CORE_FEATURE_PERMISSIONS.values())


def test_old_manifest_and_unsupported_permissions():
    manifest = FakeSkill().manifest
    legacy = SimpleNamespace(**{name: getattr(manifest, name) for name in manifest.__slots__
                               if name != 'discord_guild_permissions'})
    validate_manifest(legacy)
    assert manifest.discord_guild_permissions == ()
    for flags in [('administrator',), ('pin_messages', 'pin_messages'), (42,)]:
        with pytest.raises(ValueError, match='Discord guild permission'):
            replace(manifest, discord_guild_permissions=flags)


def test_activation_rechecks_grants_before_mutation_and_restore():
    asyncio.run(verify_activation_preflight())


async def verify_activation_preflight():
    guild, host = guild_permissions_fixture()
    runtime = GamerHQSkillRuntime(SimpleNamespace(get_guild=lambda _: guild))
    skill = FakeSkill()
    skill.manifest = replace(skill.manifest, discord_guild_permissions=(DiscordGuildPermission.PIN_MESSAGES,))
    runtime.register(skill)
    runtime.manager.enable = AsyncMock(return_value=True)
    runtime.manager.start = AsyncMock(return_value=True)
    runtime.context = AsyncMock()
    with pytest.raises(access.DiscordPermissionPreflightError, match='Pin Messages'):
        await runtime.enable_skill(guild_id=1, skill_id=skill.manifest.id)
    runtime.manager.enable.assert_not_awaited()
    runtime.manager.start.assert_not_awaited()
    runtime.context.assert_not_awaited()

    host.permissions.pin_messages = True
    assert await runtime.enable_skill(guild_id=1, skill_id=skill.manifest.id)
    runtime.manager.enable.assert_awaited_once()
    runtime.manager.start.assert_awaited_once()

    host.permissions.pin_messages = False
    runtime.state.enabled_skill_ids = AsyncMock(return_value=(skill.manifest.id,))
    assert await runtime.restore_guild(guild_id=1) == ()
    runtime.manager.start.assert_awaited_once()
    assert guild.fetch_roles.await_count == 3


def test_permission_remediation_distinguishes_synced_and_independent_overwrites():
    guild, host = guild_permissions_fixture(pin_messages=True)
    default = guild.fetch_roles.return_value[0]
    guild.get_role = {1: default, 2: host}.get
    denied = discord.Permissions.none()
    parent = SimpleNamespace(id=10, overwrites={1: 'deny'}, permissions_for=lambda _: denied)
    guild.get_channel = {parent.id: parent}.get
    synced = SimpleNamespace(category_id=parent.id, overwrites={1: 'deny'})
    independent = SimpleNamespace(category_id=parent.id, overwrites={90: 'deny'})
    assert 'Synced category' in access.channel_remediation(guild, synced, Member(), ('pin_messages',))
    assert 'independent overrides' in access.channel_remediation(guild, independent, Member(), ('pin_messages',))


def test_core_report_groups_missing_permissions_and_scopes_authorization():
    async def check():
        guild, host = guild_permissions_fixture(**dict.fromkeys(access.CORE_INSTALL, True))
        host.permissions.manage_messages = False
        host.permissions.move_members = False
        report = await access.core_permission_report(guild)
        assert report['state'] == 'MISSING'
        assert set(report['missing']) == {'manage_messages', 'move_members'}
        groups = dict(report['features'])
        assert groups['Support tickets'] == ('manage_messages',)
        assert groups['Temporary voice'] == ('move_members',)
        assert guild.fetch_roles.await_count == 1
        assert guild.fetch_member.await_count == 1
        host.permissions.manage_messages = True
        host.permissions.move_members = True
        assert (await access.core_permission_report(guild))['state'] == 'PASS'
        guild.fetch_roles.side_effect = TimeoutError
        assert (await access.core_permission_report(guild))['state'] == 'UNVERIFIED'
    asyncio.run(check())
    query = parse_qs(urlparse(access.core_install_url(123, guild_id=456)).query)
    assert query['client_id'] == ['123']
    assert query['guild_id'] == ['456']
    assert query['disable_guild_select'] == ['true']


def test_template_missing_permission_prevents_apply_and_completion():
    from services import server_templates
    draft = dict(install_permissions='Manage Messages missing',
                 structure={'rows': []}, choices={}, boards={'rows': []}, deferred=[])
    assert not server_templates.can_apply(draft)
    assert server_templates.core_remaining(draft) == 1
    assert list(server_templates.remaining_structure(draft)) == ['Host permissions · Manage Messages missing']


def test_missing_recommended_permission_never_gates_core():
    """Manage Threads (forum welcome pins) is requested, not required: a host
    without it still passes admission and setup (Staging rollback 2026-12-17)."""
    async def check():
        guild, host = guild_permissions_fixture(**dict.fromkeys(access.CORE_INSTALL, True))
        host.permissions.manage_threads = False
        host.permissions.manage_events = False
        host.permissions.set_voice_channel_status = False
        host.permissions.mention_everyone = False
        report = await access.core_permission_report(guild)
        assert report['state'] == 'PASS' and report['missing'] == ()
        assert dict(report['recommended']) == {'Community forums (pin welcome posts)': ('manage_threads',),
                                               'Discord server events (event list)': ('manage_events',),
                                               'Event voice hint (channel status)': ('set_voice_channel_status',),
                                               'Looking for players (ping the game role)': ('mention_everyone',)}
        assert await access.installation_issues(guild, access.CORE_INSTALL) == ''
    asyncio.run(check())
