"""A member hears about their saved change before Discord is up to date (2026-12-24)."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs import event_manager

PENDING = "Discord access and resource synchronization are pending. Ask staff to review Event Manager health."


def run(finishes, reconcile):
    """The order of everything the members and the Event Manager saw."""
    seen = []
    cog = event_manager.EventManager.__new__(event_manager.EventManager)

    async def call(interaction, operation, payload, *, after_member_change=False):
        seen.append("update starts")
        await asyncio.sleep(0)
        reconcile()
        seen.append("update ends")
        return {}

    async def send(message, **_):
        seen.append(message)

    async def scenario():
        interaction = SimpleNamespace(guild=SimpleNamespace(id=1), followup=SimpleNamespace(send=send))
        with patch.object(event_manager, "call", call):
            await asyncio.gather(*(cog.finish(interaction, *args, **options) for args, options in finishes))
    asyncio.run(scenario())
    assert event_manager._turns == {}
    return seen


def test_a_member_change_is_confirmed_first():
    assert run([(("e", "You joined."), {"after_member_change": True})], lambda: None) == [
        "You joined.", "update starts", "update ends"]


def test_a_failed_update_is_reported_after_the_confirmation():
    seen = run([(("e", "You joined."), {"after_member_change": True})], MagicMock(side_effect=ValueError))
    assert seen == ["You joined.", "update starts", "Your change is saved. " + PENDING]


def test_other_changes_still_report_the_complete_result():
    assert run([(("e", "Event paused."), {})], lambda: None)[-1] == "Event paused."
    assert run([(("e", "Event paused."), {})], MagicMock(side_effect=ValueError))[-1] == "Event paused. " + PENDING


@pytest.mark.parametrize("second,overlap", [("e", False), ("other", True)])
def test_updates_of_one_event_never_overlap(second, overlap):
    seen = run([(("e", "one"), {"after_member_change": True}), ((second, "two"), {"after_member_change": True})], lambda: None)
    updates = [step for step in seen if step.startswith("update")]
    assert (updates[:2] == ["update starts"] * 2) is overlap


def test_an_interrupted_update_is_repeated_right_after_the_restart():
    cog = event_manager.EventManager.__new__(event_manager.EventManager)
    runtime = SimpleNamespace(call_management=AsyncMock())
    cog.bot = SimpleNamespace(guilds=[SimpleNamespace(id=1, unavailable=True)], skill_runtime=runtime)
    with patch.object(event_manager.event_claim_recovery, "clear_stale", return_value=["e"]), \
            patch.object(event_manager.public_event_cards, "sync", AsyncMock()), \
            patch.object(event_manager.my_event_channels, "sync", AsyncMock()), \
            patch("services.streamer_schedule.sync", AsyncMock()):
        asyncio.run(event_manager.EventManager.public_cards.coro(cog))
    assert runtime.call_management.await_args_list[0].kwargs == {
        "guild_id": 1, "skill_id": "event-manager", "contract_id": "event-manager.reconcile.v1", "payload": {"eventId": "e"}}


def test_a_change_waits_for_the_running_update_of_its_event():
    async def scenario():
        order = []

        async def update():
            async with event_manager.event_turn(1, "e"):
                await asyncio.sleep(0.01)
                order.append("updated")

        async def write():
            order.append("saved")
            return "message"
        running = asyncio.create_task(update())
        await asyncio.sleep(0)
        assert await event_manager.member_write(1, "e", write) == "message"
        await running
        assert order == ["updated", "saved"]
    asyncio.run(scenario())


@pytest.mark.parametrize("conflict", event_manager.CONFLICTS)
def test_a_change_is_repeated_while_the_event_manager_is_busy(conflict):
    write = AsyncMock(side_effect=[conflict("busy"), conflict("busy"), "message"])
    with patch.object(event_manager.asyncio, "sleep", AsyncMock()):
        assert asyncio.run(event_manager.member_write(1, "e", write)) == "message"
        assert write.await_count == 3
        write.side_effect = conflict("busy")
        with pytest.raises(conflict):  # it does not try forever
            asyncio.run(event_manager.member_write(1, "e", write))


def test_a_refusal_is_not_repeated():
    write = AsyncMock(side_effect=ValueError("This session is full."))
    with pytest.raises(ValueError):
        asyncio.run(event_manager.member_write(1, "e", write))
    write.assert_awaited_once()
