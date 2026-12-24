import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from services import progression_event_awards as awards


class CompletedOccurrenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=1)
        self.members = {i: SimpleNamespace(id=i, guild=self.guild, bot=(i==9)) for i in (7,8,9)}
        self.guild.get_member = self.members.get
        self.guild.fetch_member = AsyncMock(side_effect=discord.NotFound(SimpleNamespace(status=404,reason="Not Found"),"missing"))
        manifest = SimpleNamespace(permissions=("storage.atomic",), management_apis=SimpleNamespace(
            exposes=[SimpleNamespace(id="progression.validate-config.v1")]))
        self.runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _:True,
            get=lambda _:SimpleNamespace(manifest=manifest)),
            status=AsyncMock(return_value=SimpleNamespace(installed=True,enabled=True,running=True)),
            call_management=AsyncMock(return_value={}))
        self.bot = SimpleNamespace(skill_runtime=self.runtime)
        self.evidence = awards.CompletedOccurrenceEvidence(1,"event-fixture",100,200,"completed",(7,8,8,9,10),7,False)

    async def consume(self, evidence):
        return await awards.award_confirmed_occurrence(self.bot,self.guild,evidence,not_before=150,now=250)

    async def test_verified_attendance_and_host_only_with_stable_identity(self):
        with patch.object(awards,"emit_progression_award_notice",new=AsyncMock()):
            result = await self.consume(self.evidence)
            self.assertEqual(result["state"],"processed")
            self.assertEqual(result["delivered"],(7,8))
            self.assertEqual(result["skipped"],(9,10))
            payloads = [x.kwargs["payload"] for x in self.runtime.call_management.await_args_list]
            self.assertEqual([(x["memberId"],x["source"]) for x in payloads],
                [(7,"lfgParticipation"),(7,"eventHost"),(8,"lfgParticipation")])
            self.runtime.call_management.reset_mock()
            await self.consume(replace(self.evidence,official=True))
            official = [x.kwargs["payload"] for x in self.runtime.call_management.await_args_list]
            self.assertEqual([x["source"] for x in official],["lfgParticipation","eventHost","lfgParticipation"])
            self.assertEqual([x["dedupeKey"] for x in payloads],[x["dedupeKey"] for x in official])

    async def test_event_alone_gives_no_xp_and_is_final(self):
        result = await self.consume(replace(self.evidence, attendance=(7,)))
        self.assertEqual((result["state"], result["pending"], result["skipped"], result["delivered"]),
            ("processed", (), (7,), ()))
        self.runtime.call_management.assert_not_awaited()

    async def test_reject_cross_tenant_cancelled_unconfirmed_host_and_pre_cutover(self):
        for evidence in (replace(self.evidence,guild_id=2),replace(self.evidence,status="cancelled"),
                replace(self.evidence,confirmed_host_id=99),replace(self.evidence,completed_at=140),
                replace(self.evidence,completed_at=251)):
            with self.subTest(evidence=evidence), self.assertRaises((ValueError,PermissionError)):
                await self.consume(evidence)
        self.runtime.call_management.assert_not_awaited()

    async def test_partial_delivery_retains_exact_retry_payload_and_notice_failure_is_not_award_failure(self):
        self.runtime.call_management.side_effect=[TimeoutError(),{},{}]
        with patch.object(awards,"emit_progression_award_notice",new=AsyncMock(side_effect=RuntimeError)):
            first = await self.consume(self.evidence)
            self.assertEqual(first["pending"],(7,))
            self.assertEqual(first["delivered"],(8,))
            payloads = [x.kwargs["payload"] for x in self.runtime.call_management.await_args_list]
            self.runtime.call_management.side_effect=None
            self.runtime.call_management.reset_mock()
            second = await self.consume(self.evidence)
            self.assertEqual(second["state"],"processed")
            self.assertEqual(payloads,[x.kwargs["payload"] for x in self.runtime.call_management.await_args_list])

    async def test_disabled_or_old_progression_never_awards(self):
        self.runtime.status.return_value.enabled=False
        self.assertEqual((await self.consume(self.evidence))["state"],"disabled")
        self.runtime.call_management.assert_not_awaited()
