"""Offline native reminder transport and verified-link regression tests."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from hosts.gamerhq.skill_resources import event_card_id
from services import event_reminders as reminders

ITEM = {"eventId": "raid", "name": "Raid", "startAt": 2000000000, "eventRevision": 2,
        "occurrenceRevision": 3, "voiceEnabled": True, "sendBefore": 2000000000,
        "card": {"channelId": "100", "messageId": "200", "resourceKey": "event:raid"},
        "targets": ["chat", "10"]}


class EventReminderTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=999), unavailable=False)
        channel = MagicMock(spec=discord.TextChannel)
        channel.id, channel.guild, channel.topic = 100, guild, "skill-resource:" + "a" * 48
        channel.send = AsyncMock()
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True,
                                                                  read_message_history=True)
        message = SimpleNamespace(id=200, channel=channel, guild=guild, author=guild.me,
            components=[SimpleNamespace(children=[SimpleNamespace(label="Join Event Voice",
                custom_id=event_card_id(channel.topic, "voice"))])])
        channel.fetch_message = AsyncMock(return_value=message)
        guild.fetch_channel = AsyncMock(return_value=channel)
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot = 10, guild, False
        member.send = AsyncMock()
        guild.fetch_member = AsyncMock(return_value=member)
        runtime = SimpleNamespace(call_management=AsyncMock(), registry=SimpleNamespace(contains=lambda _: True,
            get=lambda _: SimpleNamespace(manifest=SimpleNamespace(management_apis=SimpleNamespace(exposes=[
                SimpleNamespace(id=contract) for contract in reminders.CONTRACTS])))),
            state=SimpleNamespace(is_enabled=AsyncMock(return_value=True)),
            manager=SimpleNamespace(is_running=lambda **kw: True))
        return runtime, guild, channel, message, member

    async def test_chat_and_personal_reminder_link_to_card_not_voice(self):
        runtime, guild, channel, message, member = self.fixture()
        with patch.object(reminders, "event_reminder_identity", return_value=True), \
             patch.object(reminders, "event_invitation_identity", return_value=True), \
             patch.object(reminders.time, "time", return_value=ITEM["startAt"] - 30):
            card = await reminders.verified_card(guild, ITEM)
            for target, recipient in (("chat", channel), ("10", member)):
                runtime.call_management.return_value = {**ITEM, "target": target, "sendAuthorized": True}
                assert await reminders.dispatch(runtime, guild, ITEM, target, card)
                sent = recipient.send.await_args
                assert "Join Event Voice" in sent.args[0]
                assert sent.kwargs["view"].children[0].url == "https://discord.com/channels/1/100/200"
                runtime.call_management.assert_awaited_with(guild_id=1, skill_id="event-manager",
                    contract_id="event-manager.reminder-claim.v1", payload={
                        "eventId": "raid", "startAt": ITEM["startAt"], "eventRevision": 2,
                        "occurrenceRevision": 3, "target": target})

    async def test_invalid_card_never_receives_chat_notice_and_dm_falls_back(self):
        runtime, guild, channel, message, member = self.fixture()
        with patch.object(reminders, "event_reminder_identity", return_value=False), \
             patch.object(reminders.time, "time", return_value=ITEM["startAt"] - 30):
            assert await reminders.verified_card(guild, ITEM) is None
            assert not await reminders.dispatch(runtime, guild, ITEM, "chat", None)
            runtime.call_management.assert_not_awaited()
            runtime.call_management.return_value = {**ITEM, "target": "10", "sendAuthorized": True}
            assert await reminders.dispatch(runtime, guild, ITEM, "10", None)
            assert "My Events" in member.send.await_args.args[0]
            assert member.send.await_args.kwargs["view"] is None
            channel.send.assert_not_awaited()

    async def test_claim_denial_mismatch_or_expiry_does_not_send(self):
        runtime, guild, channel, message, member = self.fixture()
        with patch.object(reminders.time, "time", return_value=ITEM["startAt"] - 30):
            for result in ({"sendAuthorized": False}, {**ITEM, "target": "11", "sendAuthorized": True},
                           {**ITEM, "target": "10", "sendAuthorized": True, "eventRevision": 9}):
                runtime.call_management.return_value = result
                assert not await reminders.dispatch(runtime, guild, ITEM, "10", None)
        with patch.object(reminders.time, "time", return_value=ITEM["startAt"]):
            runtime.call_management.return_value = {**ITEM, "target": "10", "sendAuthorized": True}
            assert not await reminders.dispatch(runtime, guild, ITEM, "10", None)
        member.send.assert_not_awaited()

    async def test_foreign_member_or_missing_voice_control_denied(self):
        runtime, guild, channel, message, member = self.fixture()
        member.guild = SimpleNamespace(id=2)
        assert not await reminders.dispatch(runtime, guild, ITEM, "10", None)
        runtime.call_management.assert_not_awaited()
        message.components = []
        with patch.object(reminders, "event_reminder_identity", return_value=True):
            assert await reminders.verified_card(guild, ITEM) is None

    async def test_sync_uses_existing_contract_gate_and_isolates_failed_delivery(self):
        runtime, guild, channel, message, member = self.fixture()
        with patch.object(reminders, "owns_events", return_value=True), \
             patch.object(reminders, "verified_card", AsyncMock(return_value=(channel, message))), \
             patch.object(reminders, "dispatch", AsyncMock(side_effect=[TimeoutError(), True])) as dispatch, \
             patch.object(reminders.time, "time", return_value=ITEM["startAt"] - 30):
            runtime.call_management.return_value = {"reminders": [ITEM]}
            await reminders.sync(runtime, guild)
            assert dispatch.await_count == 2
            runtime.call_management.assert_awaited_once_with(guild_id=1, skill_id="event-manager",
                contract_id="event-manager.reminders-due.v1", payload={})
            runtime.call_management.reset_mock()
            runtime.registry.get = lambda _: SimpleNamespace(
                manifest=SimpleNamespace(management_apis=SimpleNamespace(exposes=[])))
            await reminders.sync(runtime, guild)
            runtime.call_management.assert_not_awaited()


    async def test_at_start_deadline_and_exact_voice_control(self):
        runtime, guild, channel, message, member = self.fixture()
        item = {**ITEM, "sendBefore": ITEM["startAt"] + 60}
        runtime.call_management.return_value = {**item, "target": "10", "sendAuthorized": True}
        with patch.object(reminders.time, "time", return_value=ITEM["startAt"]), \
             patch.object(reminders, "event_reminder_identity", return_value=True) as identity:
            assert await reminders.dispatch(runtime, guild, item, "10", None)
            assert "Started" in member.send.await_args.args[0]
            # The exact button is compared with the stored marker, not the channel topic.
            assert await reminders.verified_card(guild, item) == (channel, message)
            assert identity.call_args.kwargs["voice"] is True
            identity.return_value = False
            assert await reminders.verified_card(guild, item) is None
        with patch.object(reminders.time, "time", return_value=item["sendBefore"]):
            assert not await reminders.dispatch(runtime, guild, item, "10", None)
        member.send.assert_awaited_once()

    async def test_projection_cycle_bounds_dispatch_work(self):
        runtime, guild, channel, message, member = self.fixture()
        runtime.call_management.return_value = {"reminders": [{**ITEM, "targets": [str(i) for i in range(1, 80)]}]}
        with patch.object(reminders, "owns_events", return_value=True), \
             patch.object(reminders, "verified_card", AsyncMock(return_value=None)), \
             patch.object(reminders, "dispatch", AsyncMock(return_value=True)) as dispatch, \
             patch.object(reminders.time, "time", return_value=ITEM["startAt"] - 30), \
             patch.object(reminders.time, "monotonic", return_value=1):
            await reminders.sync(runtime, guild)
        assert dispatch.await_count == reminders.MAX_DISPATCHES
