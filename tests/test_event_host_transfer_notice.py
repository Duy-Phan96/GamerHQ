"""Host transfer notices follow authoritative Skill reconciliation only."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs import event_manager as events


@pytest.fixture
def scenario(monkeypatch):
    guild = MagicMock(spec=discord.Guild)
    guild.id, guild.name = 1, "Gaming"
    owner = MagicMock(spec=discord.Member)
    owner.id, owner.guild, owner.bot, owner.mention = 60, guild, False, "<@60>"
    owner.send = AsyncMock()
    guild.fetch_member = AsyncMock(return_value=owner)
    channel = MagicMock(spec=discord.TextChannel)
    channel.guild, channel.id = guild, 100
    channel.send = AsyncMock()
    channel.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite(view_channel=target is owner)
    guild.fetch_channel = AsyncMock(return_value=channel)
    interaction = SimpleNamespace(guild=guild, user=SimpleNamespace(id=50),
                                  followup=SimpleNamespace(send=AsyncMock()))
    result = {"event": {"id": "event1", "status": "active", "ownerId": "60",
        "members": ["60"], "revokedAccess": ["50"], "chat": {"channelId": "100"},
        "config": {"name": "Game night"}}}
    reconcile = AsyncMock(return_value=result)
    monkeypatch.setattr(events, "call", reconcile)
    monkeypatch.setattr(events, "event_channel_identity", lambda *a, **k: "event1")
    monkeypatch.setattr(events.tenants, "require_guild", lambda guild_id: None)
    return SimpleNamespace(guild=guild, owner=owner, channel=channel, interaction=interaction,
                           result=result, reconcile=reconcile)


def finish(env, message=events.HOST_TRANSFER_MESSAGE):
    return asyncio.run(events.EventManager(None).finish(
        env.interaction, "event1", message, after_member_change=True))


def test_notice_mentions_only_new_host_after_reconcile(scenario):
    env = scenario
    finish(env)
    env.reconcile.assert_awaited_once()
    env.channel.send.assert_awaited_once()
    args, kwargs = env.channel.send.await_args
    assert "<@60>" in args[0]
    assert kwargs["allowed_mentions"].users == [env.owner]
    assert kwargs["allowed_mentions"].roles is False
    assert kwargs["allowed_mentions"].everyone is False
    env.owner.send.assert_not_awaited()
    env.interaction.followup.send.assert_awaited_once_with(events.HOST_TRANSFER_MESSAGE, ephemeral=True)


@pytest.mark.parametrize("message", ["You joined the next session.", "You left the event and its future sessions.",
                                    "You left the event. The empty event has ended."])
def test_other_attendance_results_do_not_send_notice(scenario, message):
    finish(scenario, message)
    scenario.guild.fetch_member.assert_not_awaited()
    scenario.channel.send.assert_not_awaited()


@pytest.mark.parametrize("change", [{"ownerId": "50"}, {"status": "deleted"}, {"revokedAccess": []},
                                   {"members": []}, {"id": "other"}])
def test_unverified_transfer_never_notifies(scenario, change):
    scenario.result["event"].update(change)
    finish(scenario)
    scenario.channel.send.assert_not_awaited()
    scenario.owner.send.assert_not_awaited()


def test_wrong_channel_marker_does_not_notify(scenario, monkeypatch):
    monkeypatch.setattr(events, "event_channel_identity", lambda *a, **k: "wrong")
    finish(scenario)
    scenario.channel.send.assert_not_awaited()
    scenario.owner.send.assert_not_awaited()


def test_public_destination_does_not_notify(scenario):
    scenario.channel.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite(view_channel=True)
    finish(scenario)
    scenario.channel.send.assert_not_awaited()


def test_chat_disabled_uses_private_notice(scenario):
    scenario.result["event"]["chat"] = None
    finish(scenario)
    scenario.owner.send.assert_awaited_once()
    scenario.channel.send.assert_not_awaited()


def test_notification_failure_does_not_change_successful_membership(scenario):
    scenario.channel.send.side_effect = TimeoutError("unknown delivery")
    finish(scenario)
    scenario.channel.send.assert_awaited_once()
    scenario.owner.send.assert_not_awaited()
    scenario.interaction.followup.send.assert_awaited_once_with(events.HOST_TRANSFER_MESSAGE, ephemeral=True)


def test_failed_reconcile_does_not_send_notice(scenario):
    scenario.reconcile.side_effect = RuntimeError("pending")
    finish(scenario)
    scenario.channel.send.assert_not_awaited()
    scenario.owner.send.assert_not_awaited()
    assert "synchronization are pending" in scenario.interaction.followup.send.await_args.args[0]


def not_found(code):
    response = SimpleNamespace(status=404, reason="Not Found")
    return discord.NotFound(response, {"code": code, "message": "Unknown"})


def test_retired_invoking_channel_does_not_fail_completed_change(scenario):
    # Deleting an event from its own chat retires that channel before the notice.
    scenario.interaction.followup.send.side_effect = not_found(events.UNKNOWN_CHANNEL)
    finish(scenario, "Event ended. Database attendance history retained.")
    scenario.reconcile.assert_awaited_once()
    scenario.interaction.followup.send.assert_awaited_once()


def test_other_missing_resources_still_raise(scenario):
    scenario.interaction.followup.send.side_effect = not_found(10015)
    with pytest.raises(discord.NotFound):
        finish(scenario, "Event ended. Database attendance history retained.")
