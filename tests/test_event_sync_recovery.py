"""Event synchronization must remain recoverable without reopening new writes."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import event_manager
from services import public_event_cards


def interaction(health="DEGRADED", **overrides):
    status = dict(installed=True, enabled=True, running=True, health=health,
                  missing_capabilities=())
    status.update(overrides)
    guild = SimpleNamespace(id=10)
    member = MagicMock(spec=discord.Member)
    member.id = 123
    member.guild_permissions = discord.Permissions.none()
    runtime = SimpleNamespace(
        status=AsyncMock(return_value=SimpleNamespace(**status)),
        registry=SimpleNamespace(contains=lambda _: True),
        call_management=AsyncMock(),
    )
    return SimpleNamespace(guild=guild, user=member, client=SimpleNamespace(skill_runtime=runtime))


@pytest.mark.asyncio
async def test_degraded_event_skill_allows_only_recovery():
    request = interaction("degraded")
    with pytest.raises(ValueError, match="not ready"):
        await event_manager.require_event_ready(request)
    await event_manager.require_event_ready(request, recovery=True)
    for request in (interaction("UNAVAILABLE"), interaction("ERROR"),
                    interaction("DEGRADED", enabled=False),
                    interaction("DEGRADED", missing_capabilities=("discord.resources.manage",))):
        with pytest.raises(ValueError):
            await event_manager.require_event_ready(request, recovery=True)


@pytest.mark.asyncio
async def test_manual_recovery_keeps_owner_and_public_authorization():
    request = interaction()
    runtime = request.client.skill_runtime
    runtime.call_management.return_value = {"state": {"ownerId": "999", "config": {"visibility": "public"}}}
    with pytest.raises(PermissionError):
        await event_manager.call(request, "reconcile", {"eventId": "existing"})
    assert runtime.call_management.await_count == 1
    runtime.call_management.return_value = {"state": {"ownerId": "123", "config": {"visibility": "public"}}}
    with patch.object(event_manager.db, "get_setting", return_value='{"allowPublic":false}'):
        with pytest.raises(ValueError, match="not authorized"):
            await event_manager.call(request, "reconcile", {"eventId": "existing"})
    assert runtime.call_management.await_count == 2


@pytest.mark.asyncio
async def test_public_recovery_reconciles_saved_event_and_its_card_only():
    request = interaction()
    runtime = request.client.skill_runtime
    runtime.call_management.side_effect = [
        {"state": {"ownerId": "123", "config": {"visibility": "public"}}},
        {"event": {"id": "existing"}},
    ]
    with patch.object(event_manager.db, "get_setting", return_value='{"allowPublic":true}'), \
            patch.object(public_event_cards, "sync", AsyncMock(return_value="PUBLISHED")) as sync:
        result = await event_manager.call(request, "reconcile", {"eventId": "existing"})
    assert result["publicCard"] == "PUBLISHED"
    assert [c.kwargs["contract_id"] for c in runtime.call_management.await_args_list] == [
        "event-manager.get.v1", "event-manager.reconcile.v1"]
    sync.assert_awaited_once_with(runtime, request.guild, only_event_id="existing")
