"""Offline Host acceptance for the first, existing-contract membership step (#551)."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord

from cogs.event_attendance import LeaveMembershipView
from cogs.event_manager import EventManager
from cogs.event_navigation import EventActions, can_offer_membership_leave

CONTRACT = "event-manager.leave-membership.v1"
NOW = 2_000_000_000


def event(ident="raid", **changes):
    return {
        "id": ident, "ownerId": "20", "members": ["10", "20"], "invited": [],
        "status": "active", "revision": 7,
        "config": {"name": ident, "kind": "recurring", "visibility": "private",
                   "durationMinutes": 60, "maxPlayers": 5, "timezone": "UTC"},
        **changes,
    }


def session(ident="raid", participants=("10",), **changes):
    return {"eventId": ident, "status": "scheduled", "startAt": NOW,
            "participants": list(participants), "revision": 3, **changes}


def fixture(*, actor=10, guild=1, admin=False, bot=False, supports=True, detail=None):
    guild_obj = SimpleNamespace(id=guild)
    member = MagicMock(spec=discord.Member)
    member.id, member.bot, member.guild = actor, bot, guild_obj
    member.guild_permissions = SimpleNamespace(administrator=admin, manage_guild=False)
    guild_obj.fetch_member = AsyncMock(return_value=member)
    manifest = SimpleNamespace(management_apis=SimpleNamespace(
        exposes=[SimpleNamespace(id=CONTRACT)] if supports else []))
    registry = SimpleNamespace(contains=lambda name: name == "event-manager",
                               get=lambda _: SimpleNamespace(manifest=manifest))
    result = detail or {"state": event(), "history": {"occurrences": [session()]}}
    async def dispatch(*, guild_id, skill_id, contract_id, payload, actor_id=None):
        assert guild_id == guild and actor_id == actor and skill_id == "event-manager"
        if contract_id == "event-manager.get.v1":
            return deepcopy(result)
        if contract_id == CONTRACT:
            return {"message": "You left the event and its future sessions."}
        raise AssertionError(f"Unexpected operation: {contract_id}")
    runtime = SimpleNamespace(registry=registry, call_management=AsyncMock(side_effect=dispatch))
    interaction = SimpleNamespace(user=member, guild=guild_obj, channel=None,
        client=SimpleNamespace(skill_runtime=runtime),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())
    return interaction, runtime.call_management, manifest


def button(view, label):
    return next(item for item in view.children if getattr(item, "label", None) == label)


class MembershipHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_recurring_controls_separate_skip_and_leave_without_changing_skip(self):
        interaction, _, _ = fixture()
        cog = SimpleNamespace(member_action=AsyncMock(), action=AsyncMock())
        view = EventActions(cog, interaction, event(), [session()], False, membership_leave=True)
        await button(view, "Skip Session").callback(interaction)
        cog.member_action.assert_awaited_once_with(interaction, "raid", "leave", start_at=NOW)
        await button(view, "Leave Event").callback(interaction)
        cog.action.assert_awaited_once_with(interaction, "raid", "leave-event")
        self.assertNotIn("Players & Invitations", [item.label for item in view.children])
        skipped = EventActions(cog, interaction, event(), [session(participants=())], False,
                               membership_leave=True)
        self.assertIn("Join Session", [item.label for item in skipped.children])
        self.assertIn("Leave Event", [item.label for item in skipped.children])

    async def test_older_skill_keeps_legacy_controls_and_explicit_entry_rejects(self):
        interaction, api, _ = fixture(supports=False)
        cog = EventManager(None)
        view = EventActions(cog, interaction, event(), [session()], False)
        self.assertIn("Players & Invitations", [item.label for item in view.children])
        self.assertNotIn("Leave Event", [item.label for item in view.children])
        with self.assertRaisesRegex(ValueError, "compatible"):
            await cog.action(interaction, "raid", "leave-event")
        api.assert_not_awaited()

    async def test_picker_only_own_current_membership_or_open_legacy_participation(self):
        interaction, api, _ = fixture(admin=True)
        events = [
            event("mine"),
            event("session-only", members=["20"]),
            event("old-attendance", members=["20"]),
            event("invite-only", members=["20"], invited=["10"]),
            event("revoked", members=["20"], revokedAccess=["10"]),
            event("unrelated", members=["20"],
                  config={**event()["config"], "visibility": "public"}),
            event("future-mode", membershipMode="unified"),
            event("deleted", status="deleted"),
            event("paused", status="paused"),
        ]
        rows = [session("session-only"), session("old-attendance", status="completed"),
                session("revoked"), session("unrelated", participants=("20",))]
        api.side_effect = None
        api.return_value = {"events": events, "occurrences": rows}
        cog = EventManager(None)
        await cog.navigate(interaction, "leave-event", ignore_channel=True)
        api.assert_awaited_once_with(guild_id=1, skill_id="event-manager",
            contract_id="event-manager.list.v1", payload={}, actor_id=10)
        picker = interaction.followup.send.await_args.kwargs["view"]
        self.assertEqual({row["id"] for row in picker.events}, {"mine", "session-only", "paused"})
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_confirmation_calls_existing_self_only_contract_and_reconciles(self):
        interaction, api, _ = fixture()
        cog = EventManager(None)
        cog.finish = AsyncMock()
        await cog.action(interaction, "raid", "leave-event")
        view = interaction.followup.send.await_args.kwargs["view"]
        self.assertIsInstance(view, LeaveMembershipView)
        self.assertTrue(view.explicit)
        self.assertEqual(view.confirm.label, "Leave Event")
        self.assertIn("Skip Session", view.content())
        self.assertEqual(api.await_count, 1)
        await view.confirm.callback(interaction)
        interaction.guild.fetch_member.assert_awaited_once_with(10)
        self.assertEqual([x.kwargs["contract_id"] for x in api.await_args_list],
                         ["event-manager.get.v1", "event-manager.get.v1", CONTRACT])
        self.assertEqual(api.await_args.kwargs, {"guild_id": 1, "skill_id": "event-manager",
            "contract_id": CONTRACT, "payload": {"eventId": "raid", "revision": 7}, "actor_id": 10})
        cog.finish.assert_awaited_once_with(interaction, "raid",
            "You left the event and its future sessions.", after_member_change=True)
        self.assertIn("Synchronizing", interaction.edit_original_response.await_args.kwargs["content"])

    async def test_confirmation_bound_to_actor_and_tenant_cancel_no_write(self):
        interaction, api, _ = fixture()
        cog = EventManager(None)
        cog.finish = AsyncMock()
        view = LeaveMembershipView(cog, interaction, "raid", event(), explicit=True)
        for outsider in (fixture(actor=11)[0], fixture(guild=2)[0]):
            await view.confirm.callback(outsider)
            outsider.response.send_message.assert_awaited_once()
            outsider.guild.fetch_member.assert_not_awaited()
        await view.cancel.callback(interaction)
        api.assert_not_awaited()
        cog.finish.assert_not_awaited()
        interaction.response.edit_message.assert_awaited_once_with(content="Membership kept.", view=None)

    async def test_stale_revision_changed_mode_or_roster_cannot_write(self):
        for changed in (event(revision=8), event(membershipMode="unified"),
                        event(members=["20"]), event(revokedAccess=["10"])):
            with self.subTest(changed=changed):
                interaction, api, _ = fixture(detail={"state": changed, "history": {"occurrences": []}})
                cog = EventManager(None)
                cog.finish = AsyncMock()
                view = LeaveMembershipView(cog, interaction, "raid", event(), explicit=True)
                await view.confirm.callback(interaction)
                self.assertEqual([x.kwargs["contract_id"] for x in api.await_args_list],
                                 ["event-manager.get.v1"])
                cog.finish.assert_not_awaited()
                interaction.followup.send.assert_awaited_once()
                self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_capability_loss_or_invalid_human_before_confirmation_never_writes(self):
        for outcome in ("contract", "bot", "departed", "foreign"):
            with self.subTest(outcome=outcome):
                interaction, api, manifest = fixture()
                cog = EventManager(None)
                cog.finish = AsyncMock()
                view = LeaveMembershipView(cog, interaction, "raid", event(), explicit=True)
                if outcome == "contract":
                    manifest.management_apis.exposes.clear()
                elif outcome == "bot":
                    interaction.user.bot = True
                elif outcome == "departed":
                    interaction.guild.fetch_member.side_effect = discord.NotFound(
                        SimpleNamespace(status=404, reason="Not Found"), "missing")
                else:
                    interaction.guild.fetch_member.return_value = fixture(guild=2)[0].user
                await view.confirm.callback(interaction)
                api.assert_not_awaited()
                cog.finish.assert_not_awaited()
                interaction.followup.send.assert_awaited_once()

    async def test_unified_or_unknown_mode_never_offers_legacy_controls(self):
        interaction, api, _ = fixture()
        for mode in ("unified", None, "unknown"):
            state = event(membershipMode=mode)
            self.assertFalse(can_offer_membership_leave(state, [session()], "10"))
            view = EventActions(None, interaction, state, [session()], False, membership_leave=True)
            self.assertEqual(view.children, [])
            self.assertIn("unavailable", view.content())
        api.assert_not_awaited()

    async def test_skill_conflict_does_not_retry_or_claim_success(self):
        interaction, api, _ = fixture()
        api.side_effect = [{"state": event(), "history": {"occurrences": [session()]}},
                           {"error": "Membership changed.", "code": "conflict"}]
        cog = EventManager(None)
        cog.finish = AsyncMock()
        view = LeaveMembershipView(cog, interaction, "raid", event(), explicit=True)
        await view.confirm.callback(interaction)
        self.assertEqual(api.await_count, 2)
        cog.finish.assert_not_awaited()
        interaction.edit_original_response.assert_not_awaited()
        interaction.followup.send.assert_awaited_once_with("Membership changed.", ephemeral=True)

    async def test_existing_confirmation_rejects_future_mode_before_legacy_mutation(self):
        interaction, api, _ = fixture(detail={"state": event(membershipMode="unified")})
        cog = EventManager(None)
        cog.finish = AsyncMock()
        view = LeaveMembershipView(cog, interaction, "raid", event())
        await view.confirm.callback(interaction)
        self.assertEqual(api.await_count, 1)
        self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.get.v1")
        cog.finish.assert_not_awaited()

    async def test_guessed_private_event_or_invite_cannot_open_leave_confirmation(self):
        for state in (event(members=["20"], invited=["10"]),
                      event(members=["20"], revokedAccess=["10"]),
                      event(membershipMode="unified")):
            with self.subTest(state=state):
                interaction, api, _ = fixture(detail={"state": state, "history": {"occurrences": []}})
                cog = EventManager(None)
                with self.assertRaises(PermissionError):
                    await cog.action(interaction, "raid", "leave-event")
                self.assertEqual(api.await_count, 1)
                self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.get.v1")
                interaction.followup.send.assert_not_awaited()

    async def test_wrong_guild_identity_rejected_before_public_api(self):
        interaction, api, _ = fixture()
        interaction.user.guild = SimpleNamespace(id=2)
        with self.assertRaises(PermissionError):
            await EventManager(None).navigate(interaction, "leave-event", ignore_channel=True)
        api.assert_not_awaited()
