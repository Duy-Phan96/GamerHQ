from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from services import progression_completion as bridge


class CompletionBridgeTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild=SimpleNamespace(id=1)
        self.runtime=SimpleNamespace(call_management=AsyncMock())
        self.bot=SimpleNamespace(skill_runtime=self.runtime)
        self.raw={"receiptId":"fixture:100","guildId":1,"eventId":"fixture","startAt":100,
            "completedAt":200,"status":"completed","attendance":["7","8"],"confirmedHostId":"7","official":True}

    async def test_only_ack_terminal_delivery_and_rotate(self):
        self.runtime.call_management.side_effect=[{"receipts":[self.raw],"nextCursor":"fixture:100"},
            {"receiptId":"fixture:100","acknowledged":True}]
        with patch.object(bridge,"ready",new=AsyncMock(return_value=True)), patch.object(bridge,"cutover",return_value=150), \
                patch("services.progression_event_awards.award_confirmed_occurrence",new=AsyncMock(return_value={
                    "state":"processed","pending":(),"delivered":(7,),"skipped":(8,)})) as award:
            self.assertEqual(await bridge.deliver_page(self.bot,self.guild,now=250),"fixture:100")
            self.assertEqual(award.await_args.args[2].attendance,(7,8))
            self.assertEqual(self.runtime.call_management.await_args.kwargs["contract_id"],"event-manager.completion-ack.v1")
            self.assertNotIn("actor_id",self.runtime.call_management.await_args.kwargs)

    async def test_failure_foreign_receipt_and_missing_cutover_never_ack(self):
        self.runtime.call_management.return_value={"receipts":[self.raw,{**self.raw,"guildId":2}],"nextCursor":None}
        with patch.object(bridge,"ready",new=AsyncMock(return_value=True)), patch.object(bridge,"cutover",return_value=150), \
                patch("services.progression_event_awards.award_confirmed_occurrence",new=AsyncMock(return_value={
                    "state":"pending","pending":(7,),"delivered":(8,),"skipped":()})) as award:
            self.assertEqual(await bridge.deliver_page(self.bot,self.guild,now=250),"")
            self.assertEqual(award.await_count,1)
            self.runtime.call_management.assert_awaited_once()
        self.runtime.call_management.reset_mock()
        with patch.object(bridge,"ready",new=AsyncMock(return_value=True)),patch.object(bridge,"cutover",return_value=None):
            await bridge.deliver_page(self.bot,self.guild,now=250)
        self.runtime.call_management.assert_not_awaited()

    def test_only_current_historical_host_and_post_cutover_rows(self):
        event={"status":"active","ownerId":"7","members":["7","8"],"official":True}
        row={"status":"completed","startAt":100,"completionSnapshot":{"hostId":"7","official":True,"completedAt":200}}
        self.assertEqual(bridge.eligible_rows(event,[row],7,not_before=150,now=250),(row,))
        self.assertEqual(bridge.eligible_rows(event,[row],8,not_before=150,now=250),())
        self.assertEqual(bridge.eligible_rows(event,[row],7,not_before=201,now=250),())
        self.assertEqual(bridge.eligible_rows(event,[row],7,not_before=150,now=200+72*3600),())
