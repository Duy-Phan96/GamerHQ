"""Offline owner-channel lifecycle and privacy regressions."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from database import db
from services import my_event_channels as channels


def event(ident, owner="50", status="active", **fields):
    return {"id": ident, "ownerId": owner, "status": status, "nextOccurrence": 20000,
            "config": {"name": ident, "durationMinutes": 60, "visibility": "private"}, **fields}


def snapshot(*events, rows=()):
    return {"events": list(events), "occurrences": list(rows)}


def test_project_only_current_owners_with_open_events():
    result = channels.project(snapshot(
        event("a"), event("b"), event("other", "60"), event("deleted", status="deleted"),
        event("expired", "70", nextOccurrence=None), event("paused", "80", status="paused"),
        event("ongoing", "90", nextOccurrence=None),
        rows=[{"eventId": "ongoing", "status": "active", "startAt": 9900, "participants": ["50", "90"]}],
    ), now=10000)
    assert set(result) == {50, 60, 80, 90}
    assert [row[1] for row in result[50]] == ["a", "b"]
    assert result[90][0][1] == "ongoing"
    assert channels.project(snapshot(event("a", "60")), now=10000).keys() == {60}


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "my-events.db")
    monkeypatch.setattr(channels, "owns_events", lambda _: True)
    monkeypatch.setattr(channels, "CHANNELS_ENABLED", True)
    channels._LOCKS.clear()
    db.init_db()
    guild = MagicMock(spec=discord.Guild)
    guild.id = 1
    guild.me = MagicMock(spec=discord.Member)
    guild.me.id = 999
    guild.me.guild_permissions = discord.Permissions(**dict.fromkeys(channels.REQUIRED, True))
    guild.default_role = MagicMock(spec=discord.Role)
    guild.default_role.id = 1
    parent = MagicMock(spec=discord.CategoryChannel)
    parent.id, parent.guild = 10, guild
    parent.permissions_for.return_value = guild.me.guild_permissions
    members = {}
    for owner in (50, 60):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot = owner, guild, False
        member.guild_permissions = discord.Permissions(view_channel=True, send_messages=True)
        members[owner] = member
    guild.get_member.side_effect = members.get
    available = []
    guild.fetch_channels = AsyncMock(side_effect=lambda: list(available))
    guild.fetch_channel = AsyncMock(side_effect=lambda ident: next(c for c in [parent, *available] if c.id == ident))

    async def create(name, *, category, topic, overwrites, **kwargs):
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 100 + guild.create_text_channel.await_count
        channel.guild, channel.topic, channel.category_id = guild, topic, category.id
        channel.overwrites = dict(overwrites)
        messages = {}

        async def edit(**kwargs):
            channel.overwrites = dict(kwargs["overwrites"])
            return channel

        async def delete(**kwargs):
            available.remove(channel)

        async def send(*, embed, **kwargs):
            message = SimpleNamespace(id=200, author=guild.me, embeds=[embed])
            async def update(*, embed, **kwargs):
                message.embeds = [embed]
            message.edit = AsyncMock(side_effect=update)
            messages[200] = message
            return message

        channel.edit = AsyncMock(side_effect=edit)
        channel.delete = AsyncMock(side_effect=delete)
        channel.send = AsyncMock(side_effect=send)
        channel.fetch_message = AsyncMock(side_effect=messages.__getitem__)
        async def history(**kwargs):
            for message in messages.values():
                yield message
        channel.history.side_effect = history
        available.append(channel)
        return channel

    guild.create_text_channel = AsyncMock(side_effect=create)
    db.set_setting("managed_category:1:events", "10")
    runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _: True),
        state=SimpleNamespace(is_enabled=AsyncMock(return_value=True)),
        manager=SimpleNamespace(is_running=lambda **_: True),
        call_management=AsyncMock(return_value=snapshot()))
    monkeypatch.setattr(channels.time, "time", lambda: 10000)
    return SimpleNamespace(guild=guild, parent=parent, members=members, available=available, runtime=runtime)


def test_one_private_channel_per_owner_then_transfer_and_retire(environment):
    async def scenario():
        env = environment
        await channels.sync(env.runtime, env.guild)
        env.guild.create_text_channel.assert_not_awaited()
        env.runtime.call_management.return_value = snapshot(event("one"), event("two"))
        await channels.sync(env.runtime, env.guild)
        first = env.available[0]
        assert len(env.available) == 1
        assert first.overwrites[env.guild.default_role].view_channel is False
        assert first.overwrites[env.members[50]].view_channel is True
        assert env.members[60] not in first.overwrites
        assert first.overwrites[env.members[50]].send_messages is False
        # A restart must reuse the durable channel and message.
        channels._LOCKS.clear()
        await channels.sync(env.runtime, env.guild)
        first.send.assert_awaited_once()
        env.guild.create_text_channel.assert_awaited_once()
        # Host transfer; one retained event keeps the former owner's panel alive.
        env.runtime.call_management.return_value = snapshot(event("one", "60"), event("two"))
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 2
        second = env.available[1]
        assert env.members[50] not in second.overwrites
        assert second.overwrites[env.members[60]].view_channel is True
        assert "one" not in (await first.fetch_message(200)).embeds[0].description
        env.runtime.call_management.return_value = snapshot(event("one", "60"))
        await channels.sync(env.runtime, env.guild)
        assert env.available == [second]
        first.delete.assert_awaited_once()
        env.runtime.call_management.return_value = snapshot()
        await channels.sync(env.runtime, env.guild)
        assert not env.available and channels.records(1) == {}
        # A later event creates a fresh generation.
        env.runtime.call_management.return_value = snapshot(event("three"))
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 1 and env.available[0].id != first.id
    asyncio.run(scenario())


def test_retry_uncertain_channel_creation_recovers_marker(environment):
    async def scenario():
        env = environment
        create = env.guild.create_text_channel.side_effect
        async def uncertain(*args, **kwargs):
            await create(*args, **kwargs)
            raise TimeoutError("Lost create response")
        env.guild.create_text_channel.side_effect = uncertain
        env.runtime.call_management.return_value = snapshot(event("one"))
        with pytest.raises(TimeoutError):
            await channels.sync(env.runtime, env.guild)
        assert channels.records(1)[50]["creating"]
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 1
        env.guild.create_text_channel.assert_awaited_once()
        assert not channels.records(1)[50]["creating"]
    asyncio.run(scenario())


def test_privacy_repair_and_changed_ownership_refuses_deletion(environment):
    async def scenario():
        env = environment
        env.runtime.call_management.return_value = snapshot(event("one"))
        await channels.sync(env.runtime, env.guild)
        channel = env.available[0]
        channel.overwrites[env.members[60]] = discord.PermissionOverwrite(view_channel=True)
        await channels.sync(env.runtime, env.guild)
        assert env.members[60] not in channel.overwrites
        channel.edit.assert_awaited_once()
        channel.topic = "Unmanaged content"
        env.runtime.call_management.return_value = snapshot()
        with pytest.raises(ValueError, match="ownership"):
            await channels.sync(env.runtime, env.guild)
        channel.delete.assert_not_awaited()
        assert 50 in channels.records(1)
    asyncio.run(scenario())


def test_create_acl_is_accepted_by_nonadmin_discord_permission_contract(environment):
    async def scenario():
        env = environment
        original = env.guild.create_text_channel.side_effect
        async def checked(*args, **kwargs):
            for overwrite in kwargs["overwrites"].values():
                allow, deny = overwrite.pair()
                assert not allow.manage_roles and not deny.manage_roles
                assert not allow.manage_webhooks and not deny.manage_webhooks
                assert (allow.value | deny.value) & ~env.guild.me.guild_permissions.value == 0
            return await original(*args, **kwargs)
        env.guild.create_text_channel.side_effect = checked
        env.runtime.call_management.return_value = snapshot(event("one"))
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 1
        assert env.available[0].overwrites[env.guild.default_role].view_channel is False
        assert env.available[0].overwrites[env.members[50]].view_channel is True
        assert env.available[0].overwrites[env.members[50]].send_messages is False
    asyncio.run(scenario())


def forbidden():
    return discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                             {"code": 50013, "message": "Missing Permissions"})


def test_definitive_create_rejection_retries_without_new_marker(environment):
    async def scenario():
        env = environment
        original = env.guild.create_text_channel.side_effect
        env.guild.create_text_channel.side_effect = forbidden()
        env.runtime.call_management.return_value = snapshot(event("one"))
        with pytest.raises(discord.Forbidden):
            await channels.sync(env.runtime, env.guild)
        pending = channels.records(1)[50]
        assert pending["creating"] is False
        assert pending["channelId"] is None
        env.guild.create_text_channel.side_effect = original
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 1
        assert env.available[0].topic == pending["marker"]
        assert channels.records(1)[50]["marker"] == pending["marker"]
    asyncio.run(scenario())


def test_definitive_rejection_with_matching_marker_keeps_intent(environment):
    async def scenario():
        env = environment
        original = env.guild.create_text_channel.side_effect
        async def uncertain(*args, **kwargs):
            await original(*args, **kwargs)
            raise forbidden()
        env.guild.create_text_channel.side_effect = uncertain
        env.runtime.call_management.return_value = snapshot(event("one"))
        with pytest.raises(discord.Forbidden):
            await channels.sync(env.runtime, env.guild)
        assert channels.records(1)[50]["creating"]
        await channels.sync(env.runtime, env.guild)
        assert len(env.available) == 1
        env.guild.create_text_channel.assert_awaited_once()
    asyncio.run(scenario())


def test_failed_inventory_check_keeps_create_intent(environment):
    async def scenario():
        env = environment
        env.runtime.call_management.return_value = snapshot(event("one"))
        env.guild.create_text_channel.side_effect = forbidden()
        env.guild.fetch_channels.side_effect = [[], TimeoutError("inventory unavailable")]
        with pytest.raises(TimeoutError):
            await channels.sync(env.runtime, env.guild)
        assert channels.records(1)[50]["creating"] is True
    asyncio.run(scenario())


@pytest.mark.parametrize("flag", ["manage_roles", "manage_webhooks"])
def test_elevated_nonadmin_owner_cannot_modify_private_overview(environment, flag):
    async def scenario():
        env = environment
        env.runtime.call_management.return_value = snapshot(event("one"))
        await channels.sync(env.runtime, env.guild)
        owner = env.members[50]
        setattr(owner.guild_permissions, flag, True)
        await channels.sync(env.runtime, env.guild)
        assert env.available[0].overwrites[owner].view_channel is False
        assert env.available[0].overwrites[owner].send_messages is False
        setattr(owner.guild_permissions, flag, False)
        await channels.sync(env.runtime, env.guild)
        assert env.available[0].overwrites[owner].view_channel is True
        env.runtime.call_management.return_value = snapshot()
        await channels.sync(env.runtime, env.guild)
        setattr(owner.guild_permissions, flag, True)
        env.runtime.call_management.return_value = snapshot(event("two"))
        with pytest.raises(PermissionError, match="elevated"):
            await channels.sync(env.runtime, env.guild)
        assert not env.available and channels.records(1) == {}
    asyncio.run(scenario())


def test_missing_existing_core_permissions_blocks_before_reservation(environment):
    async def scenario():
        env = environment
        env.guild.me.guild_permissions.manage_roles = False
        env.runtime.call_management.return_value = snapshot(event("one"))
        with pytest.raises(PermissionError, match="Core channel permissions"):
            await channels.sync(env.runtime, env.guild)
        env.guild.create_text_channel.assert_not_awaited()
        assert channels.records(1) == {}
    asyncio.run(scenario())


def test_owner_decision_retires_existing_channel_and_creates_none(environment, monkeypatch):
    """Owner 2026-12-23: the My Events button is enough; no #my-events per owner."""
    async def scenario():
        env = environment
        env.runtime.call_management.return_value = snapshot(event("one"))
        await channels.sync(env.runtime, env.guild)
        first = env.available[0]
        monkeypatch.setattr(channels, "CHANNELS_ENABLED", False)
        channels._LOCKS.clear()
        await channels.sync(env.runtime, env.guild)
        first.delete.assert_awaited_once()
        assert not env.available and channels.records(1) == {}
        await channels.sync(env.runtime, env.guild)
        env.guild.create_text_channel.assert_awaited_once()
    asyncio.run(scenario())
