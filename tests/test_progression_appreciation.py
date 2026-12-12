"""Offline qualification for the guarded, not-yet-wired Appreciation bridge."""
from hashlib import sha256
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from services import progression_appreciation as bridge


EPOCH = 100
NOW = 5000


def receipt(*, guild=1, giver="7", recipient="8", occurrence="event-fixture:200",
            accepted=4000, epoch=EPOCH):
    ident = sha256(f"{guild}:{occurrence}:{giver}:{recipient}".encode()).hexdigest()
    return {"receiptId": ident, "guildId": guild, "occurrenceId": occurrence,
            "giverId": giver, "recipientId": recipient, "acceptedAt": accepted, "epoch": epoch}


class AppreciationDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.row = receipt()
        self.guild = SimpleNamespace(id=1)
        self.calls = []
        self.pending = [self.row]
        self.result = {"receiptId": self.row["receiptId"], "memberId": 7,
                       "awardedXp": 5, "reason": "awarded"}
        self.ack_result = {"receiptId": self.row["receiptId"], "acknowledged": True}
        self.policy = {"enabled": True, "epoch": EPOCH}
        self.cursor = None
        self.manifests = {
            bridge.EVENT_SKILL: SimpleNamespace(permissions=("storage.atomic",),
                management_apis=SimpleNamespace(exposes=[
                    SimpleNamespace(id=x) for x in (bridge.PENDING, bridge.ACK)])),
            bridge.XP_SKILL: SimpleNamespace(permissions=("storage.atomic",),
                management_apis=SimpleNamespace(exposes=[
                    SimpleNamespace(id=x) for x in (bridge.AWARD, bridge.CONFIG)])),
        }
        self.runtime = SimpleNamespace(
            registry=SimpleNamespace(contains=lambda s: s in self.manifests,
                get=lambda s: SimpleNamespace(manifest=self.manifests[s])),
            status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True)),
            call_management=AsyncMock(side_effect=self.call))
        self.bot = SimpleNamespace(skill_runtime=self.runtime)

    async def call(self, *, guild_id, skill_id, contract_id, payload):
        self.assertEqual(guild_id, 1)
        self.calls.append((skill_id, contract_id, dict(payload)))
        if contract_id == bridge.CONFIG:
            return {"config": {"appreciationXp": self.policy}}
        if contract_id == bridge.PENDING:
            return {"receipts": self.pending, "nextCursor": self.cursor}
        if contract_id == bridge.AWARD:
            if isinstance(self.result, Exception):
                raise self.result
            return self.result
        if contract_id == bridge.ACK:
            if isinstance(self.ack_result, Exception):
                raise self.ack_result
            return self.ack_result
        self.fail(f"Unexpected contract: {contract_id}")

    async def deliver(self, **kwargs):
        with patch.object(bridge, "cutover", return_value=EPOCH):
            return await bridge.deliver_page(self.bot, self.guild, now=NOW, **kwargs)

    def mutations(self):
        return [(s, c, p) for s, c, p in self.calls if c in (bridge.AWARD, bridge.ACK)]

    async def test_exact_giver_receipt_and_verified_ack(self):
        self.assertEqual(await self.deliver(), "")
        self.assertEqual(self.mutations(), [
            (bridge.XP_SKILL, bridge.AWARD, self.row),
            (bridge.EVENT_SKILL, bridge.ACK, {"receiptId": self.row["receiptId"],
                "epoch": EPOCH, "terminal": "awarded"})])
        self.assertIn((bridge.EVENT_SKILL, bridge.PENDING, {"after": "", "limit": 5, "epoch": EPOCH}), self.calls)

    async def test_cap_and_duplicate_are_terminal_without_extra_xp(self):
        for result in ({"reason": "capped", "awardedXp": 0},
                       {"reason": "duplicate", "awardedXp": 0, "originalAwardedXp": 5},
                       {"reason": "duplicate", "awardedXp": 0, "originalAwardedXp": 0}):
            self.calls.clear()
            self.result = {"receiptId": self.row["receiptId"], "memberId": 7, **result}
            await self.deliver()
            self.assertEqual(self.mutations()[-1][2]["terminal"], result["reason"])

    async def test_unverified_responses_never_ack(self):
        for change in ({"reason": "disabled", "awardedXp": 0},
                       {"reason": "duplicate", "awardedXp": 0},
                       {"reason": "capped", "awardedXp": 5},
                       {"reason": "awarded", "awardedXp": True},
                       {"memberId": 8}, {"receiptId": "a" * 64}):
            self.calls.clear()
            self.result = {"receiptId": self.row["receiptId"], "memberId": 7,
                           "awardedXp": 5, "reason": "awarded", **change}
            await self.deliver()
            self.assertEqual([x[1] for x in self.mutations()], [bridge.AWARD])
        self.calls.clear()
        self.result = TimeoutError()
        await self.deliver()
        self.assertEqual([x[1] for x in self.mutations()], [bridge.AWARD])

    async def test_bad_ack_retries_identical_receipt(self):
        self.ack_result = TimeoutError()
        await self.deliver()
        self.result = {"receiptId": self.row["receiptId"], "memberId": 7,
                       "reason": "duplicate", "awardedXp": 0, "originalAwardedXp": 5}
        self.ack_result = {"receiptId": self.row["receiptId"], "acknowledged": True}
        await self.deliver()
        awards = [p for _, c, p in self.mutations() if c == bridge.AWARD]
        self.assertEqual(awards, [self.row, self.row])

    async def test_bad_or_foreign_page_fails_before_award(self):
        for bad in (receipt(guild=2), receipt(giver="7", recipient="7"),
                    receipt(occurrence="event:99"), receipt(accepted=NOW + 1),
                    receipt(epoch=99), receipt(giver="07"), {**self.row, "receiptId": "0"*64},
                    {**self.row, "extra": True}):
            self.calls.clear()
            self.pending = [self.row, bad]
            with self.assertRaises((ValueError, PermissionError)):
                await self.deliver()
            self.assertEqual(self.mutations(), [])
        self.pending = [self.row, self.row]
        with self.assertRaises(ValueError):
            await self.deliver()
        self.assertEqual(self.mutations(), [])

    async def test_disabled_missing_or_old_contract_never_delivers(self):
        with patch.object(bridge, "cutover", return_value=None):
            self.assertEqual(await bridge.deliver_page(self.bot, self.guild, now=NOW), "")
        self.assertEqual(self.calls, [])
        self.policy = {"enabled": False, "epoch": EPOCH}
        await self.deliver()
        self.assertEqual(self.mutations(), [])
        self.policy = {"enabled": True, "epoch": EPOCH+1}
        await self.deliver()
        self.assertEqual(self.mutations(), [])
        self.policy = {"enabled": True, "epoch": EPOCH}
        self.manifests[bridge.XP_SKILL].management_apis.exposes = []
        self.calls.clear()
        await self.deliver()
        self.assertEqual(self.calls, [])

    async def test_epoch_changes_after_award_keep_receipt_pending(self):
        with patch.object(bridge, "cutover", side_effect=[EPOCH, EPOCH, EPOCH+1]):
            self.assertEqual(await bridge.deliver_page(self.bot, self.guild, now=NOW), "")
        self.assertEqual([x[1] for x in self.mutations()], [bridge.AWARD])

    async def test_page_limit_cursor_and_rotation(self):
        self.pending = []
        self.cursor = "f"*64
        self.assertEqual(await self.deliver(after="e"*64, limit=1), self.cursor)
        self.assertEqual(self.mutations(), [])
        with self.assertRaises(ValueError):
            await self.deliver(after=self.cursor)
        with self.assertRaises(ValueError):
            await self.deliver(limit=26)
