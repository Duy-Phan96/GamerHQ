"""Regression for RC10 accepted invitation without resource access."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs import event_manager as events
from cogs.event_attendance import InvitationView


@pytest.mark.parametrize("accept,state,pending,expected", [
    (True, "accepted", True, True),
    (False, "declined", False, False),
    (True, "resolved", False, False),
    (False, "accepted", True, False),
    (True, "declined", True, False),
    (False, "declined", True, True),
    (True, "accepted", False, False),
    (False, "resolved", True, False),
    (True, "resolved", True, False),
])
def test_invitation_reconciles_only_matching_committed_response(monkeypatch, accept, state, pending, expected):
    async def scenario():
        call = AsyncMock(return_value={"state": state, "synchronizationPending": pending})
        monkeypatch.setattr(events, "call", call)
        interaction = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock()),
                                      edit_original_response=AsyncMock())
        view = SimpleNamespace(selected={"eventId": "event1", "revision": 7},
                               stop=MagicMock(), cog=SimpleNamespace(finish=AsyncMock()))
        await InvitationView.respond(view, interaction, accept)
        call.assert_awaited_once_with(interaction, "invite-response",
                                     {"eventId": "event1", "revision": 7, "accept": accept})
        if expected:
            view.cog.finish.assert_awaited_once_with(interaction, "event1",
                ("You are now an event member." if accept else
                 "Invitation declined. Event chat access is being synchronized."),
                after_member_change=True)
        else:
            view.cog.finish.assert_not_awaited()
    asyncio.run(scenario())


def test_notification_fetches_uncached_member_and_reports_blocked_dm(monkeypatch):
    async def scenario():
        guild = MagicMock(spec=discord.Guild)
        guild.id, guild.name = 1, "Gaming"
        guild.get_member.return_value = None
        good = SimpleNamespace(id=50, guild=guild, bot=False, send=AsyncMock())
        blocked = SimpleNamespace(id=60, guild=guild, bot=False, send=AsyncMock(
            side_effect=discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                                         {"code": 50007, "message": "Cannot send messages to this user"})))
        guild.fetch_member = AsyncMock(side_effect=[good, blocked])
        monkeypatch.setattr(events.tenants, "require_guild", lambda guild_id: None)
        result = await events.notify_invited(guild, {"50", "60"})
        assert result == {"delivered": 1, "blocked": 1, "rejected": 0, "skipped": 0, "unconfirmed": 0}
        good.send.assert_awaited_once()
        assert "/lfg invitations" in good.send.await_args.args[0]
        blocked.send.assert_awaited_once()
    asyncio.run(scenario())


def test_invitation_notification_refuses_wrong_guild_member(monkeypatch):
    async def scenario():
        guild = MagicMock(spec=discord.Guild)
        guild.id = 1
        member = SimpleNamespace(id=50, guild=SimpleNamespace(id=2), bot=False, send=AsyncMock())
        guild.get_member.return_value = member
        monkeypatch.setattr(events.tenants, "require_guild", lambda guild_id: None)
        assert await events.notify_invited(guild, {"50"}) == {
            "delivered": 0, "blocked": 0, "rejected": 0, "skipped": 1, "unconfirmed": 0}
        member.send.assert_not_awaited()
    asyncio.run(scenario())


@pytest.mark.parametrize("failure,outcome", [
    (discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                       {"code": 50007, "message": "DM not allowed"}), "blocked"),
    (discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                       {"code": 50013, "message": "Missing permissions"}), "rejected"),
    (discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "Lost"), "unconfirmed"),
    (TimeoutError("response lost"), "unconfirmed"),
])
def test_invitation_dm_send_outcomes_are_distinct(monkeypatch, failure, outcome):
    async def scenario():
        guild = SimpleNamespace(id=1, name="Fixture", get_member=lambda _: None)
        member = SimpleNamespace(id=50, guild=guild, bot=False, send=AsyncMock(side_effect=failure))
        guild.fetch_member = AsyncMock(return_value=member)
        monkeypatch.setattr(events.tenants, "require_guild", lambda guild_id: None)
        result = await events.notify_invited(guild, {"50"})
        assert result[outcome] == 1
        assert sum(result.values()) == 1
        member.send.assert_awaited_once()
        assert member.send.await_args.kwargs["allowed_mentions"].to_dict() == discord.AllowedMentions.none().to_dict()
    asyncio.run(scenario())


def test_notification_lookup_failure_is_not_a_dm_rejection_and_limit_is_preserved(monkeypatch):
    async def scenario():
        guild = SimpleNamespace(id=1, name="Fixture", get_member=lambda _: None,
            fetch_member=AsyncMock(side_effect=discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"), {"code": 50007, "message": "Fixture"})))
        monkeypatch.setattr(events.tenants, "require_guild", lambda guild_id: None)
        result = await events.notify_invited(guild, {str(n) for n in range(1, 28)})
        assert result == {"delivered": 0, "blocked": 0, "rejected": 0, "skipped": 27, "unconfirmed": 0}
        assert guild.fetch_member.await_count == 25
    asyncio.run(scenario())
