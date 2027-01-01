"""Offline management actor policy and optional portable port."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import tenants
from hosts.gamerhq.management_actor_authority import (
    ADMINISTER, ORGANIZE, MODERATE, ManagementActorAuthority, ManagementInvocation,
)
from services import team_recruitment_roles as roles
from skill_runtime import ManagementActorAuthorityPort
from skill_runtime.contracts.context import SkillContext
import pytest


@pytest.fixture(autouse=True)
def _settings_table():
    # The organizer policy reads the stored Streamer role mapping.
    from database import db
    db.init_db()


def test_port_is_additive_and_optional():
    assert ManagementActorAuthorityPort is not None
    assert SkillContext.__dataclass_fields__["management_authority"].default is None


def test_actor_policy_fresh_roles_owner_admin_and_subject_denial():
    async def scenario():
        guild = SimpleNamespace(id=1, owner_id=10)
        role = SimpleNamespace(id=90)
        def member(uid, *, admin=False, role_ids=(), bot=False):
            return SimpleNamespace(id=uid, guild=guild, bot=bot,
                guild_permissions=discord.Permissions(administrator=admin),
                roles=[SimpleNamespace(id=r) for r in role_ids])
        members = {10: member(10), 20: member(20, admin=True),
                   30: member(30, role_ids=(90,)), 40: member(40), 50: member(50, bot=True)}
        async def fetch(uid):
            return members[uid]
        guild.fetch_member = AsyncMock(side_effect=fetch)
        signature = {"role_id": 90, "permissions": 0}
        with patch.object(tenants, "require_guild"), patch.object(roles, "mapping", return_value=signature), \
             patch.object(roles, "inspect_role", new=AsyncMock(return_value=(role, signature))):
            def port(uid, skill="event-manager"):
                return ManagementActorAuthority(guild, ManagementInvocation(guild.id, skill, uid))
            assert await port(10).allows(ADMINISTER)
            assert await port(20).allows(ADMINISTER)
            organizer = port(30)
            assert await organizer.allows(ORGANIZE)
            # Event team (owner 2026-12-21): manages every event, official included.
            assert await organizer.allows(ADMINISTER)
            assert not await organizer.allows(ORGANIZE, subject_id=40)
            assert await organizer.allows(ORGANIZE, subject_id=30)
            assert not await port(40).allows(ADMINISTER)
            assert await port(20).allows(ORGANIZE, subject_id=30)
            assert not await port(20).allows(ORGANIZE, subject_id=40)
            assert not await port(40).allows(ORGANIZE)
            assert not await port(50).allows(ORGANIZE)
            assert not await port(30, "other-skill").allows(ORGANIZE)
            assert not await port(None).allows(ORGANIZE)
            assert not await organizer.allows("forged")
            members[30].roles.clear()
            assert not await organizer.allows(ORGANIZE)
            assert not await organizer.allows(ADMINISTER)
            assert not await port(20).allows(ORGANIZE, subject_id=30)

    asyncio.run(scenario())

def test_authority_fails_closed_after_invocation_and_foreign_tenant():
    async def scenario():
        guild = SimpleNamespace(id=1, owner_id=10)
        guild.fetch_member = AsyncMock(return_value=SimpleNamespace(
            id=10, guild=guild, bot=False, guild_permissions=discord.Permissions.none()))
        call = ManagementInvocation(1, "event-manager", 10)
        authority = ManagementActorAuthority(guild, call)
        with patch.object(tenants, "require_guild", side_effect=PermissionError):
            assert not await authority.allows(ADMINISTER)
        guild.fetch_member.assert_not_awaited()
        with patch.object(tenants, "require_guild"):
            assert await authority.allows(ADMINISTER)
            call.active = False
            assert not await authority.allows(ADMINISTER)
        assert guild.fetch_member.await_count == 1
    asyncio.run(scenario())


def test_lobby_moderation_uses_only_current_reviewed_role():
    async def scenario():
        guild = SimpleNamespace(id=1, owner_id=10)
        other = SimpleNamespace(id=2)
        def member(uid, *, role_ids=(), admin=False, bot=False, home=guild, manage_messages=False):
            return SimpleNamespace(id=uid, guild=home, bot=bot,
                guild_permissions=discord.Permissions(administrator=admin, manage_messages=manage_messages),
                roles=[SimpleNamespace(id=r) for r in role_ids])
        members = {10: member(10), 20: member(20, admin=True),
                   30: member(30, role_ids=(90,)), 40: member(40, manage_messages=True),
                   50: member(50, role_ids=(90,), bot=True),
                   60: member(60, role_ids=(90,), home=other), 70: member(70, role_ids=(91,))}
        guild.fetch_member = AsyncMock(side_effect=lambda uid: members[uid])
        signature = {"role_id": 90, "permissions": discord.Permissions(manage_messages=True).value}
        event_signature = {"role_id": 91, "permissions": 0}
        mappings = {roles.MOD: signature, roles.EVENT: event_signature}
        async def inspect(_guild, kind, role_id):
            return SimpleNamespace(id=role_id), dict(mappings[kind])
        def port(uid, skill="event-manager"):
            return ManagementActorAuthority(guild, ManagementInvocation(guild.id, skill, uid))
        with patch.object(tenants, "require_guild"), \
             patch.object(roles, "mapping", side_effect=lambda _guild, kind: mappings.get(kind)), \
             patch.object(roles, "inspect_role", new=AsyncMock(side_effect=inspect)) as verified:
            assert await port(10).allows(MODERATE)
            assert await port(20).allows(MODERATE)
            moderator = port(30)
            assert await moderator.allows(MODERATE)
            verified.assert_awaited_with(guild, roles.MOD, 90)
            assert not await moderator.allows(ADMINISTER)
            assert not await moderator.allows(ORGANIZE)
            assert not await port(10).allows(MODERATE, subject_id=30)
            assert not await port(40).allows(MODERATE)
            assert not await port(50).allows(MODERATE)
            assert not await port(60).allows(MODERATE)
            assert not await port(70).allows(MODERATE)
            assert not await port(30, "other-skill").allows(MODERATE)
            assert not await port(None).allows(MODERATE)
            members[30].roles.clear()
            assert not await moderator.allows(MODERATE)
            members[30].roles = [SimpleNamespace(id=90)]
            mappings.pop(roles.MOD)
            assert not await moderator.allows(MODERATE)
            mappings[roles.MOD] = signature
            verified.side_effect = lambda *_: (SimpleNamespace(id=90), {**signature, "permissions": 0})
            assert not await moderator.allows(MODERATE)
            verified.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "denied")
            assert not await moderator.allows(MODERATE)
            moderator._invocation.active = False
            assert not await moderator.allows(MODERATE)
    asyncio.run(scenario())


def test_lobby_moderation_denies_mapping_change_during_fresh_member_fetch():
    async def scenario():
        guild = SimpleNamespace(id=1, owner_id=10)
        member = SimpleNamespace(id=30, guild=guild, bot=False,
            guild_permissions=discord.Permissions.none(), roles=[SimpleNamespace(id=90)])
        signature = {"role_id": 90, "permissions": discord.Permissions(manage_messages=True).value}
        mapping = [signature]
        async def fetch(uid):
            if guild.fetch_member.await_count == 2:
                mapping[0] = {"role_id": 92, "permissions": signature["permissions"]}
            return member
        guild.fetch_member = AsyncMock(side_effect=fetch)
        with patch.object(tenants, "require_guild"), \
             patch.object(roles, "mapping", side_effect=lambda *_: mapping[0]), \
             patch.object(roles, "inspect_role", new=AsyncMock(return_value=(SimpleNamespace(id=90), signature))):
            authority = ManagementActorAuthority(guild, ManagementInvocation(1, "event-manager", 30))
            assert not await authority.allows(MODERATE)
    asyncio.run(scenario())


def test_streamer_role_can_organize_assigned_events_only_by_stored_id():
    """Streamer Hub: an administrator can hand a slot event to a streamer."""
    async def scenario():
        from database import db
        db.init_db()
        guild = SimpleNamespace(id=77, owner_id=10)
        streamer_role = SimpleNamespace(id=95, permissions=discord.Permissions.none(), managed=False)
        guild.get_role = {95: streamer_role}.get
        def member(uid, *, admin=False, role_ids=()):
            return SimpleNamespace(id=uid, guild=guild, bot=False,
                guild_permissions=discord.Permissions(administrator=admin),
                roles=[SimpleNamespace(id=r) for r in role_ids])
        members = {20: member(20, admin=True), 60: member(60, role_ids=(95,)), 70: member(70)}
        guild.fetch_member = AsyncMock(side_effect=lambda uid: members[uid])
        def port(uid):
            return ManagementActorAuthority(guild, ManagementInvocation(guild.id, "event-manager", uid))
        with patch.object(tenants, "require_guild"), patch.object(roles, "mapping", return_value=None):
            db.set_setting("managed_role:77:streamer", "")
            assert not await port(60).allows(ORGANIZE)
            db.set_setting("managed_role:77:streamer", "95")
            assert await port(60).allows(ORGANIZE)
            assert await port(20).allows(ORGANIZE, subject_id=60)
            assert not await port(20).allows(ORGANIZE, subject_id=70)
            assert not await port(60).allows(ADMINISTER)
            assert not await port(60).allows(ORGANIZE, subject_id=60)
            streamer_role.permissions = discord.Permissions(manage_messages=True)
            assert not await port(60).allows(ORGANIZE)
    asyncio.run(scenario())


def test_members_from_silver_organize_assigned_events_but_never_administer():
    """Rank perks (owner 2026-12-31): the event team hands a confirmed event to its host."""
    async def scenario():
        from database import db
        db.init_db()
        guild = SimpleNamespace(id=78, owner_id=10)
        silver = SimpleNamespace(id=96, permissions=discord.Permissions.none(), managed=False)
        guild.get_role = {96: silver, 97: SimpleNamespace(id=97, permissions=discord.Permissions.none(), managed=False)}.get
        members = {uid: SimpleNamespace(id=uid, guild=guild, bot=False,
                                        guild_permissions=discord.Permissions(administrator=uid == 20),
                                        roles=[SimpleNamespace(id=r) for r in role_ids])
                   for uid, role_ids in ((20, ()), (60, (96,)), (70, (97,)))}
        guild.fetch_member = AsyncMock(side_effect=lambda uid: members[uid])
        def port(uid):
            return ManagementActorAuthority(guild, ManagementInvocation(guild.id, "event-manager", uid))
        with patch.object(tenants, "require_guild"), patch.object(roles, "mapping", return_value=None):
            db.set_setting("progression_rank_role:78:silver", "96")
            db.set_setting("progression_rank_role:78:bronze", "97")
            assert await port(20).allows(ORGANIZE, subject_id=60)
            assert not await port(20).allows(ORGANIZE, subject_id=70)
            assert not await port(60).allows(ADMINISTER)
            assert not await port(60).allows(ORGANIZE, subject_id=60)
            silver.permissions = discord.Permissions(manage_messages=True)
            assert not await port(20).allows(ORGANIZE, subject_id=60)
    asyncio.run(scenario())
