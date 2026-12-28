"""Offline Phase 3 Host adapter regressions. Real domain behavior remains in Skill tests."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs.event_applications import (
    APPLICATION_CONTRACTS, AnswerModal, ApplicationDraft, ApplicationStatus, MyApplicationsEntry,
    ReviewApplications, editor_policy, supports_applications,
)
from cogs.event_attendance import InvitationView
from cogs.event_editor import ParticipationView, SettingsView, SkillEventEditor
from cogs.event_manager import EventManager, call, deliver_application_notice, open_editor
from cogs.event_navigation import EventActions
from hosts.gamerhq.web_platform import GamerHQWebPlatformService, WebPlatformAuthorizationError
from services import public_event_cards
from skill_runtime import ManagementConflictError
from skill_runtime.runtime.management_router import SkillManagementError

POLICY = {"default": "direct_join", "maxQuestions": 5, "maxQuestionLength": 45,
    "maxAnswerLength": 500, "privateInvitationRequired": True,
    "modes": [{"value": "direct_join", "label": "Direct Join"},
              {"value": "application_required", "label": "Application Required",
               "eventKinds": ["once"], "nativeOnly": True}]}
QUESTION = {"id": "rank", "label": "Current rank?", "required": True}
EVENT_ID = "fixture-event"
DRAFT = {"name": "Raid", "kind": "once", "weekdays": [], "visibility": "public", "startDate": "2030-01-02",
         "localTime": "19:00", "timezone": "UTC", "maxPlayers": 5, "members": "10", "durationMinutes": 60}
STATE = {"id": EVENT_ID, "ownerId": "10", "revision": 7, "status": "active",
         "members": ["10"], "invited": ["20"], "config": {**DRAFT, "participationMode": "application_required"}}
PREVIEW = {"eventId": EVENT_ID, "eventRevision": 7, "name": "Raid", "questions": [QUESTION]}
PENDING = {"eventId": EVENT_ID, "memberId": "20", "revision": 1, "status": "pending",
           "questions": [QUESTION], "answers": {"rank": "Gold"}}
LISTING = {"applications": [PENDING], "eventRevision": 7, "capacity": 5, "members": 1, "nextCursor": None}


def interaction(actor=10, *, guild_id=1, contracts=APPLICATION_CONTRACTS, admin=False):
    guild = SimpleNamespace(id=guild_id, name="Fixture", get_member=lambda _: None, fetch_member=AsyncMock())
    user = MagicMock(spec=discord.Member)
    user.id, user.guild, user.bot = actor, guild, False
    user.guild_permissions = SimpleNamespace(administrator=admin, manage_guild=False)
    manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=[SimpleNamespace(id=ident) for ident in contracts]))
    registry = SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest))
    runtime = SimpleNamespace(registry=registry, call_management=AsyncMock(),
        status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True, health="PASS")))
    return SimpleNamespace(user=user, guild=guild, channel=None, client=SimpleNamespace(skill_runtime=runtime),
        response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock(),
            send_modal=AsyncMock(), is_done=lambda: True), followup=SimpleNamespace(send=AsyncMock()),
        edit_original_response=AsyncMock())


def button(view, label):
    return next(item for item in view.children if getattr(item, "label", None) == label)


class EventApplicationsHostTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Editor tests exercise the builder itself; the Events V2 creation
        # gate (team only) is covered in tests/test_event_creation_policy.py.
        gate = patch("cogs.event_manager.can_create_events", return_value=True)
        gate.start()
        self.addCleanup(gate.stop)

    def test_manifest_and_descriptor_gate_requires_complete_pair(self):
        assert supports_applications(interaction())
        for missing in APPLICATION_CONTRACTS:
            assert not supports_applications(interaction(contracts=APPLICATION_CONTRACTS - {missing}))
        assert editor_policy({"participationPolicy": POLICY}) == POLICY
        assert editor_policy({"participationPolicy": {**POLICY, "maxQuestions": 6}}) is None
        assert editor_policy({}) is None


    async def test_existing_editor_settings_draft_isolated_cancel_apply_and_preview(self):
        actor = interaction()
        editor = SkillEventEditor(10, (), dict(DRAFT), guild_id=1, participation_policy=POLICY)
        assert len(editor.children) == 9
        assert "participationMode" not in editor.payload()
        assert not any(getattr(item, "label", None) == "Participation" for item in editor.children)
        settings = SettingsView(editor)
        await button(settings, "Participation").callback(actor)
        page = actor.response.edit_message.await_args.kwargs["view"]
        assert isinstance(page, ParticipationView)
        await page.required.callback(actor)
        page.questions = [dict(QUESTION)]
        await page.back.callback(actor)
        assert "participationMode" not in settings.draft
        page = ParticipationView(settings)
        await page.required.callback(actor)
        page.questions = [dict(QUESTION)]
        await page.apply.callback(actor)
        assert "participationMode" not in editor.draft
        assert settings.draft["applicationQuestions"] == [QUESTION]
        await settings.apply.callback(actor)
        assert editor.payload()["participationMode"] == "application_required"
        assert editor.payload()["applicationQuestions"] == [QUESTION]
        request_id = editor.request_id
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[{"nextOccurrence": 1900000000}, {"event": STATE}, {}])) as api:
            await editor.preview.callback(actor)
            assert "Current rank?" in actor.edit_original_response.await_args.kwargs["content"]
            await editor.save(actor)
            assert [item.args[1] for item in api.await_args_list] == ["validate", "create", "reconcile"]
            assert api.await_args_list[1].args[2]["requestId"] == request_id
        legacy = SkillEventEditor(10, (), {**DRAFT, "kind": "recurring"}, participation_policy=POLICY)
        assert ParticipationView(SettingsView(legacy)).required.disabled
        old = SkillEventEditor(10, (), dict(DRAFT))
        assert not any(getattr(item, "label", None) == "Participation" for item in SettingsView(old).children)


    async def test_existing_editor_discovers_policy_for_create_and_edit(self):
        actor = interaction()
        actor.client.skill_runtime.management_ui_schema = lambda _: SimpleNamespace(sections=[
            SimpleNamespace(fields=[SimpleNamespace(collection=SimpleNamespace(item_fields=()))])])
        with patch("cogs.event_manager.db.get_setting", return_value=None), patch("cogs.event_manager.call", AsyncMock(
                return_value={"defaultDraft": DRAFT, "participationPolicy": POLICY})):
            await open_editor(actor)
        assert actor.followup.send.await_args.kwargs["view"].participation_policy == POLICY
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[
                {"event": {**DRAFT, "id": EVENT_ID, "revision": 7}, "state": STATE},
                {"participationPolicy": POLICY}])) as api:
            await open_editor(actor, EVENT_ID)
        assert [item.args[1] for item in api.await_args_list] == ["get", "describe"]
        assert actor.followup.send.await_args.kwargs["view"].event_id == EVENT_ID


    async def test_application_submits_directly_after_required_answers(self):
        actor = interaction(20)
        view = ApplicationDraft(None, actor, PREVIEW)
        assert [item.label for item in view.children] == ["Answer Questions", "Submit Application", "Cancel"]
        assert view.submit.disabled
        with patch("cogs.event_manager.call", AsyncMock()) as api:
            await view.submit.callback(actor)
            await view.submit.callback(interaction(21))
            await view.submit.callback(interaction(20, guild_id=2))
            api.assert_not_awaited()
        modal = AnswerModal(view)
        modal.inputs[0][1]._value = "Gold"
        await modal.on_submit(actor)
        assert not view.submit.disabled
        assert "Gold" in actor.response.edit_message.await_args.kwargs["embed"].fields[0].value
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[{**PREVIEW, "answers": {"rank": "Gold"}}, PENDING])) as api:
            await view.submit.callback(actor)
            assert [item.args[1] for item in api.await_args_list] == ["application-preview", "application-submit"]
            assert api.await_args_list[1].args[2] == {"eventId": EVENT_ID, "eventRevision": 7,
                "requestId": view.request_id, "answers": {"rank": "Gold"}}
            assert actor.edit_original_response.await_args.kwargs["embed"] is None
            await view.submit.callback(actor)
            assert api.await_count == 2


    async def test_application_without_required_questions_can_be_sent_at_once(self):
        optional = {**QUESTION, "required": False}
        assert not ApplicationDraft(None, interaction(20), {**PREVIEW, "questions": [optional]}).submit.disabled
        empty = ApplicationDraft(None, interaction(20), {**PREVIEW, "questions": []})
        assert empty.fill.disabled and not empty.submit.disabled


    async def test_changed_event_and_cancel_do_not_submit(self):
        actor = interaction(20)
        view = ApplicationDraft(None, actor, PREVIEW)
        view.answers = {"rank": "Gold"}
        with patch("cogs.event_manager.call", AsyncMock(return_value={**PREVIEW, "eventRevision": 8, "answers": view.answers})) as api:
            await view.submit.callback(actor)
            await view.cancel.callback(actor)
            assert [item.args[1] for item in api.await_args_list] == ["application-preview"]
        assert "The event changed" in actor.followup.send.await_args.args[0]


    async def test_owner_review_requires_explicit_confirmation_and_fresh_revision(self):
        actor = interaction()
        cog = SimpleNamespace(finish=AsyncMock())
        view = ReviewApplications(cog, actor, EVENT_ID, LISTING)
        view.selected = PENDING
        view.rebuild(actor.guild)
        accepted = {**PENDING, "status": "accepted", "revision": 2, "synchronizationPending": True, "answers": {}, "questions": []}
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[LISTING, LISTING, accepted])) as api, \
                patch("cogs.event_manager.deliver_application_notice", AsyncMock(return_value="unconfirmed")) as notice:
            await button(view, "Accept").callback(actor)
            assert [item.args[1] for item in api.await_args_list] == ["application-list"]
            await button(view, "Confirm Accept").callback(actor)
            assert [item.args[1] for item in api.await_args_list] == ["application-list", "application-list", "application-review"]
            assert api.await_args.args[2] == {"eventId": EVENT_ID, "memberId": "20", "revision": 1, "eventRevision": 7, "accept": True}
            cog.finish.assert_awaited_once_with(actor, EVENT_ID, "Membership saved.", after_member_change=True)
            notice.assert_awaited_once_with(actor, EVENT_ID, "20", 2)
            assert actor.edit_original_response.await_args.kwargs["embed"] is None
        stale = ReviewApplications(cog, actor, EVENT_ID, LISTING)
        stale.selected = PENDING
        stale.decision = True
        with patch("cogs.event_manager.call", AsyncMock(return_value={**LISTING, "eventRevision": 8})) as api:
            await stale.confirm(actor)
            assert [item.args[1] for item in api.await_args_list] == ["application-list"]
            assert actor.edit_original_response.await_args.kwargs["embed"] is None


    async def test_review_refresh_revoked_owner_removes_private_answers(self):
        actor = interaction()
        view = ReviewApplications(None, actor, EVENT_ID, LISTING)
        view.selected = PENDING
        assert "Gold" in view.embed(actor.guild).fields[0].value
        with patch("cogs.event_manager.call", AsyncMock(side_effect=PermissionError("Only the current event host can manage applications."))):
            await view.turn(actor, 0)
        assert view.selected is None and view.is_finished()
        assert actor.edit_original_response.await_args.kwargs["embed"] is None


    async def test_host_acceptance_guards_public_policy_owner_and_current_non_bot_member(self):
        actor = interaction()
        runtime = actor.client.skill_runtime
        runtime.call_management.side_effect = lambda **kw: {"state": STATE} if kw["contract_id"] == "event-manager.get.v1" else {"status": "accepted"}
        payload = {"eventId": EVENT_ID, "eventRevision": 7, "memberId": "20", "revision": 1, "accept": True}
        target = SimpleNamespace(id=20, guild=actor.guild, bot=False)
        actor.guild.fetch_member.return_value = target
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": false}'):
            with pytest.raises(ValueError, match="not authorized"):
                await call(actor, "application-review", payload)
        actor.guild.fetch_member.assert_not_awaited()
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": true}'):
            actor.user.id = 30
            actor.user.guild_permissions.administrator = True
            with pytest.raises(PermissionError, match="current event host"):
                await call(actor, "application-review", payload)
            actor.user.id = 10
            for wrong in (SimpleNamespace(id=20, guild=actor.guild, bot=True),
                          SimpleNamespace(id=20, guild=SimpleNamespace(id=2), bot=False)):
                actor.guild.fetch_member.return_value = wrong
                with pytest.raises(PermissionError, match="eligible server member"):
                    await call(actor, "application-review", payload)
            actor.guild.fetch_member.return_value = target
            with pytest.raises(ManagementConflictError):
                await call(actor, "application-review", {**payload, "eventRevision": 8})
            assert all(item.kwargs["contract_id"] == "event-manager.get.v1" for item in runtime.call_management.await_args_list)
            assert await call(actor, "application-review", payload) == {"status": "accepted"}
            assert runtime.call_management.await_args.kwargs["actor_id"] == 10
            assert runtime.call_management.await_args.kwargs["guild_id"] == 1


    async def test_private_preview_does_not_disclose_guessed_event_or_bypass_ready(self):
        actor = interaction(30)
        runtime = actor.client.skill_runtime
        runtime.call_management.return_value = {"state": {**STATE, "config": {**STATE["config"], "visibility": "private"}}}
        with pytest.raises(PermissionError, match="This event is unavailable"):
            await call(actor, "application-preview", {"eventId": EVENT_ID})
        assert runtime.call_management.await_count == 1
        for failure in (ValueError("Event does not exist in this tenant."),
                        SkillManagementError("Target Skill rejected the management request.")):
            runtime.call_management.side_effect = failure
            with pytest.raises(PermissionError, match="This event is unavailable"):
                await call(actor, "application-preview", {"eventId": "unknown"})


    async def test_application_dm_exact_claim_verified_recipient_and_no_repeat(self):
        actor = interaction()
        claim = {"eventId": EVENT_ID, "memberId": "20", "revision": 2, "attemptId": "attempt", "expiresAt": 4102444800,
            "sendAuthorized": True, "notificationState": "claimed"}
        target = SimpleNamespace(id=20, guild=actor.guild, bot=False, send=AsyncMock())
        actor.guild.fetch_member.return_value = target
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[
                claim, {"notificationState": "delivered"}, {"notificationState": "delivered", "sendAuthorized": False}])) as api:
            assert await deliver_application_notice(actor, EVENT_ID, "20", 2) == "delivered"
            assert await deliver_application_notice(actor, EVENT_ID, "20", 2) == "delivered"
            target.send.assert_awaited_once()
            actor.guild.fetch_member.assert_awaited_once_with(20)
            assert "My Events" in target.send.await_args.args[0]
            assert "Raid" not in target.send.await_args.args[0]
            assert "Gold" not in target.send.await_args.args[0]
            assert api.await_args_list[1].kwargs["notification_transport"] is True
            assert api.await_args_list[1].args[2]["delivered"] is True
        target.send.reset_mock()
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[
                {**claim, "expiresAt": 1}, {"notificationState": "unconfirmed"}])) as api:
            assert await deliver_application_notice(actor, EVENT_ID, "20", 2) == "unconfirmed"
            target.send.assert_not_awaited()
            assert api.await_args_list[1].args[2]["delivered"] is False
        with pytest.raises(PermissionError, match="trusted Host"):
            await call(actor, "application-notification-result", {"eventId": EVENT_ID})


    async def test_no_membership_yet_my_events_and_stale_join_use_same_paths(self):
        actor = interaction(20)
        manager = EventManager(None)
        with patch("cogs.event_manager.call", AsyncMock(return_value={"events": []})):
            await manager.navigate(actor, "manage", ignore_channel=True)
        assert isinstance(actor.followup.send.await_args.kwargs["view"], MyApplicationsEntry)
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": STATE})) as api, \
                patch("cogs.event_manager.open_application", AsyncMock()) as draft:
            assert await manager.member_action(actor, EVENT_ID, "join", start_at=123, defer_finish=True) is None
            draft.assert_awaited_once_with(manager, actor, EVENT_ID)
            assert [item.args[1] for item in api.await_args_list] == ["get"]
        actions = EventActions(manager, actor, STATE, [], False, applications=True)
        assert button(actions, "Apply")
        assert not any(getattr(item, "label", None) == "Manage Applications" for item in actions.children)
        owner_actor = interaction()
        owner = EventActions(manager, owner_actor, STATE, [], True, applications=True)
        assert button(owner, "Players & Invitations")
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": STATE})) as api:
            await button(owner, "Players & Invitations").callback(owner_actor)
            menu = owner_actor.edit_original_response.await_args.kwargs["view"]
            assert button(menu, "Manage Applications")
            assert button(menu, "Manage Players")
            await button(menu, "Back").callback(owner_actor)
            root = owner_actor.edit_original_response.await_args.kwargs["view"]
            assert button(root, "Players & Invitations")
            assert [item.args[1] for item in api.await_args_list] == ["get", "get"]


    async def test_invitation_uses_apply_not_direct_admission_even_for_stale_view(self):
        actor = interaction(20)
        old = {"eventId": EVENT_ID, "name": "Raid", "revision": 7}
        current = {**old, "participationMode": "application_required"}
        cog = SimpleNamespace(finish=AsyncMock())
        view = InvitationView(cog, actor, [old])
        view.selected = old
        with patch("cogs.event_manager.call", AsyncMock(return_value={"invitations": [current]})) as api, \
                patch("cogs.event_applications.open_application", AsyncMock()) as draft:
            await view.respond(actor, True)
            draft.assert_awaited_once_with(cog, actor, EVENT_ID)
            assert [item.args[1] for item in api.await_args_list] == ["invitations"]
            cog.finish.assert_not_awaited()
        fresh = InvitationView(cog, actor, [current])
        fresh.selected = current
        fresh.rebuild()
        assert fresh.accept.label == "Apply"


    async def test_public_card_updates_same_identity_without_answers_and_default_digest(self):
        snapshot = {"events": [{**STATE, "id": "one", "config": {**DRAFT}}],
                    "occurrences": [{"eventId": "one", "status": "scheduled", "startAt": 20000, "participants": ["10"]}]}
        direct = public_event_cards.project(snapshot, now=10000)["one"]
        snapshot["events"][0]["config"].update(participationMode="application_required", applicationQuestions=[QUESTION])
        opt_in = public_event_cards.project(snapshot, now=10000)["one"]
        assert direct.event_id == opt_in.event_id and direct.start_at == opt_in.start_at
        old_view, new_view = public_event_cards.controls(1, direct), public_event_cards.controls(1, opt_in)
        assert [item.label for item in old_view.children] == ["Join", "Leave", "Details", "Share"]
        assert [item.label for item in new_view.children] == ["Apply", "Leave", "Details", "Share"]
        assert old_view.children[0].custom_id.replace(":join:", ":apply:") == new_view.children[0].custom_id
        assert public_event_cards.render(1, direct).footer.text == public_event_cards.render(1, opt_in).footer.text
        assert "Current rank?" not in str(public_event_cards.render(1, opt_in).to_dict())


    async def test_web_generic_management_rejects_all_application_contracts_and_opt_in_drafts(self):
        guild = SimpleNamespace(id=1)
        runtime = SimpleNamespace(call_management=AsyncMock())
        service = GamerHQWebPlatformService(bot=SimpleNamespace(get_guild=lambda _: guild), skill_runtime=runtime)
        for actor in (None, 10, 20):
            for contract in APPLICATION_CONTRACTS | {"event-manager.create.v1", "event-manager.update.v1", "event-manager.validate.v1"}:
                with pytest.raises(WebPlatformAuthorizationError, match="managed in Discord"):
                    await service.call_management(guild_id=1, skill_id="event-manager", contract_id=contract,
                        payload={"participationMode": "application_required"}, authorized_guild_ids=[1], actor_id=actor)
        runtime.call_management.assert_not_awaited()


def test_event_menu_partition_preserves_operations_and_future_completion():
    from cogs.event_navigation import EVENT_MENUS, event_menu

    actions = [("join", "Join"), ("switch-event", "Switch Event"),
               ("future-action", "Future Action")]
    actions += [(key, key) for _, _, keys in EVENT_MENUS for key in keys]
    root_name, root = event_menu(actions)
    assert root_name == "main"
    restored = [action for action, _ in root if not action.startswith("menu:")]
    for action, _ in root:
        if action.startswith("menu:"):
            name = action.removeprefix("menu:")
            selected, children = event_menu(actions, name)
            assert selected == name
            assert children[-1] == ("menu:main", "Back")
            restored.extend(key for key, _ in children[:-1])
            assert len(children) <= 20
    assert sorted(restored) == sorted(key for key, _ in actions)
    assert len(root) <= 20
    assert event_menu([("join", "Join")], "organizer") == ("main", [("join", "Join")])


class EventExperienceNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_refreshes_official_authority_and_actor_binding(self):
        actor = interaction(admin=True)
        manager = EventManager(None)
        state = {**STATE, "official": True, "canManageOfficial": True, "canReassignOfficial": True}
        root = EventActions(manager, actor, state, [], True, applications=True)
        group = button(root, "Organizer & Team")
        outsider = interaction(actor=20, admin=True)
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": state})) as api:
            await group.callback(outsider)
            api.assert_not_awaited()
            outsider.response.send_message.assert_awaited_once()
            await group.callback(actor)
            sub = actor.edit_original_response.await_args.kwargs["view"]
            assert button(sub, "Assign Organizer")
            assert button(sub, "Back")
            assert api.await_args.args[1] == "get"
        revoked = {**state, "canManageOfficial": False, "canReassignOfficial": False}
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": revoked})) as api:
            await group.callback(actor)
            refreshed = actor.edit_original_response.await_args.kwargs["view"]
            assert refreshed.menu == "main"
            assert not any(item.label in ("Organizer & Team", "Assign Organizer", "Event Settings")
                           for item in refreshed.children)
            api.assert_awaited_once()

    async def test_navigation_does_not_disclose_a_private_event_after_revocation(self):
        actor = interaction(actor=20)
        manager = EventManager(None)
        event = {**STATE, "members": ["10", "20"], "config": {**STATE["config"], "visibility": "private",
                  "kind": "recurring"}}
        root = EventActions(manager, actor, event, [], False, attendance=True, applications=True)
        # Members see their options directly (no submenus since 2026-12-20).
        assert button(root, "Leave Event Permanently") and not any(
            getattr(item, "label", "") == "Players & Invitations" for item in root.children)
        group = button(root, "Leave Event Permanently")
        revoked = {**event, "members": ["10"], "revokedAccess": ["20"]}
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": revoked})):
            await group.callback(actor)
        actor.edit_original_response.assert_not_awaited()
        sent = actor.followup.send.await_args
        assert "Only a current event member" in (sent.args[0] if sent.args else sent.kwargs.get("content", ""))


DIRECT_INVITE_CONTRACTS = frozenset(("event-manager.invite-notification-claim.v1",
                                    "event-manager.invite-notification-result.v1"))
DIRECT_INVITE_PAYLOAD = {"eventId": EVENT_ID, "memberId": "20", "generation": 7}


class DirectInvitationHostTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        actor = interaction(contracts=APPLICATION_CONTRACTS | DIRECT_INVITE_CONTRACTS)
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot = 20, actor.guild, False
        member.send = AsyncMock()
        channel = MagicMock(spec=discord.TextChannel)
        channel.id, channel.guild = 300, actor.guild
        actor.guild.fetch_member.return_value = member
        actor.guild.fetch_channel = AsyncMock(return_value=channel)
        claim = {**DIRECT_INVITE_PAYLOAD, "sendAuthorized": True, "attemptId": "a" * 32,
                 "resourceKey": "event:" + EVENT_ID, "channelId": "300", "expiresAt": 2000, "name": "Raid"}
        state = {**STATE, "config": {**STATE["config"], "chatEnabled": True},
                 "directInviteGenerations": {"20": 7}, "directInviteSynced": {"20": 7},
                 "chat": {"channelId": "300"}}
        return actor, member, channel, claim, state

    async def test_direct_message_requires_matching_claim_current_invitation_and_effective_acl(self):
        from cogs.event_manager import deliver_direct_invite
        actor, member, channel, claim, state = self.fixture()
        for fresh, verified, now in ((state, True, 1000), (state, False, 1000),
                ({**state, "invited": []}, True, 1000), ({**state, "directInviteSynced": {}}, True, 1000),
                (state, True, 2000), ({**state, "chat": {"channelId": "999"}}, True, 1000)):
            member.send.reset_mock()
            delivered = fresh == state and verified and now < 2000
            status = "delivered" if delivered else "unconfirmed"
            with patch("cogs.event_manager.call", AsyncMock(side_effect=[claim, {"state": fresh},
                    {"notificationState": status}])) as api, \
                 patch("cogs.event_manager.event_invitation_identity", return_value=verified), \
                 patch("cogs.event_manager.time.time", return_value=now):
                assert await deliver_direct_invite(actor, EVENT_ID, "20", 7) == ("delivered" if delivered else "skipped")
                api.assert_awaited_with(actor, "invite-notification-result", {**DIRECT_INVITE_PAYLOAD,
                    "attemptId": "a" * 32, "delivered": delivered}, notification_transport=True)
                if delivered:
                    member.send.assert_awaited_once()
                    message = member.send.await_args
                    assert "https://discord.com/channels/1/300" in message.args[0]
                    assert "Review Invitation" in message.args[0]
                    assert message.kwargs["view"].children[0].label == "Open Event Chat"
                    assert message.kwargs["view"].children[0].url == "https://discord.com/channels/1/300"
                else:
                    member.send.assert_not_awaited()

    async def test_claim_mismatch_and_uncertain_send_never_trigger_second_dm(self):
        from cogs.event_manager import deliver_direct_invite
        actor, member, channel, claim, state = self.fixture()
        with patch("cogs.event_manager.call", AsyncMock(return_value={**claim, "memberId": "21"})):
            with pytest.raises(ValueError):
                await deliver_direct_invite(actor, EVENT_ID, "20", 7)
        actor.guild.fetch_member.assert_not_awaited()
        member.send.assert_not_awaited()
        member.send.side_effect = TimeoutError("synthetic response loss")
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[claim, {"state": state},
                {"notificationState": "unconfirmed"}, {"sendAuthorized": False, "notificationState": "unconfirmed"}])) as api, \
             patch("cogs.event_manager.event_invitation_identity", return_value=True), \
             patch("cogs.event_manager.time.time", return_value=1000):
            assert await deliver_direct_invite(actor, EVENT_ID, "20", 7) == "unconfirmed"
            api.assert_awaited_with(actor, "invite-notification-result", {**DIRECT_INVITE_PAYLOAD,
                "attemptId": "a" * 32, "delivered": False}, notification_transport=True)
            assert await deliver_direct_invite(actor, EVENT_ID, "20", 7) == "unconfirmed"
        member.send.assert_awaited_once()

    async def test_new_invite_sync_failure_does_not_send_unverified_link_or_fallback_duplicate(self):
        from cogs.event_manager import notify_saved_invites
        actor, member, channel, claim, state = self.fixture()
        with patch("cogs.event_manager.deliver_direct_invite", AsyncMock(return_value="unconfirmed")) as direct, \
             patch("cogs.event_manager.notify_invited", AsyncMock(return_value={
                 "delivered": 1, "blocked": 0, "rejected": 0, "skipped": 0, "unconfirmed": 0})) as legacy:
            assert await notify_saved_invites(actor, state, {"20"}, synchronized=False) == {
                "delivered": 0, "blocked": 0, "rejected": 0, "skipped": 1, "unconfirmed": 0}
            direct.assert_not_awaited()
            legacy.assert_not_awaited()
            assert await notify_saved_invites(actor, state, {"20"}, synchronized=True) == {
                "delivered": 0, "blocked": 0, "rejected": 0, "skipped": 0, "unconfirmed": 1}
            direct.assert_awaited_once_with(actor, EVENT_ID, "20", 7)
            legacy.assert_not_awaited()
            old = interaction()
            assert await notify_saved_invites(old, state, {"20"}, synchronized=False) == {
                "delivered": 1, "blocked": 0, "rejected": 0, "skipped": 0, "unconfirmed": 0}
            legacy.assert_awaited_once_with(old.guild, {"20"})

    async def test_direct_dm_rejection_reports_50007_and_keeps_durable_single_attempt(self):
        from cogs.event_manager import notify_saved_invites
        actor, member, channel, claim, state = self.fixture()
        member.send.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
            {"code": 50007, "message": "Cannot send messages to this user"})
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[claim, {"state": state},
                {"notificationState": "unconfirmed"}, {"sendAuthorized": False, "notificationState": "unconfirmed"}])) as api, \
             patch("cogs.event_manager.event_invitation_identity", return_value=True), \
             patch("cogs.event_manager.time.time", return_value=1000), \
             patch("cogs.event_manager.notify_invited", AsyncMock()) as legacy:
            counts = await notify_saved_invites(actor, state, {"20"}, synchronized=True)
            assert counts == {"delivered": 0, "blocked": 1, "rejected": 0, "skipped": 0, "unconfirmed": 0}
            api.assert_awaited_with(actor, "invite-notification-result", {**DIRECT_INVITE_PAYLOAD,
                "attemptId": "a" * 32, "delivered": False}, notification_transport=True)
            again = await notify_saved_invites(actor, state, {"20"}, synchronized=True)
            assert again["unconfirmed"] == 1
            legacy.assert_not_awaited()
        member.send.assert_awaited_once()

    async def test_direct_dm_lookup_failure_skips_without_confusing_discord_rejection(self):
        from cogs.event_manager import notify_saved_invites
        actor, member, channel, claim, state = self.fixture()
        actor.guild.fetch_member.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
            {"code": 50007, "message": "Fixture"})
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[claim, {"notificationState": "unconfirmed"}])) as api:
            counts = await notify_saved_invites(actor, state, {"20"}, synchronized=True)
            assert counts["skipped"] == 1 and sum(counts.values()) == 1
            api.assert_awaited_with(actor, "invite-notification-result", {**DIRECT_INVITE_PAYLOAD,
                "attemptId": "a" * 32, "delivered": False}, notification_transport=True)
        member.send.assert_not_awaited()

    async def test_direct_dm_receipt_loss_remains_unconfirmed_without_fallback(self):
        from cogs.event_manager import notify_saved_invites
        actor, member, channel, claim, state = self.fixture()
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[claim, {"state": state},
                TimeoutError("receipt lost"), {"sendAuthorized": False, "notificationState": "claimed"}])), \
             patch("cogs.event_manager.event_invitation_identity", return_value=True), \
             patch("cogs.event_manager.time.time", return_value=1000), \
             patch("cogs.event_manager.notify_invited", AsyncMock()) as legacy:
            for _ in range(2):
                counts = await notify_saved_invites(actor, state, {"20"}, synchronized=True)
                assert counts["unconfirmed"] == 1 and sum(counts.values()) == 1
            legacy.assert_not_awaited()
        member.send.assert_awaited_once()

    async def test_review_invitation_only_opens_current_actors_row_and_preserves_apply(self):
        from cogs.event_manager import review_event_invitation
        actor = interaction(20, contracts=APPLICATION_CONTRACTS | DIRECT_INVITE_CONTRACTS)
        actor.guild.fetch_member.return_value = actor.user
        actor.channel = SimpleNamespace(id=300)
        actor.guild.fetch_channel = AsyncMock(return_value=actor.channel)
        row = {"eventId": EVENT_ID, "name": "Raid", "revision": 7, "participationMode": "application_required"}
        cog = SimpleNamespace(finish=AsyncMock())
        with patch("cogs.event_manager.event_invitation_identity", return_value=False), \
             patch("cogs.event_manager.call", AsyncMock()) as api:
            with pytest.raises(PermissionError):
                await review_event_invitation(cog, actor, EVENT_ID)
            api.assert_not_awaited()
        with patch("cogs.event_manager.event_invitation_identity", return_value=True), \
             patch("cogs.event_manager.call", AsyncMock(return_value={"invitations": []})):
            with pytest.raises(ValueError):
                await review_event_invitation(cog, actor, EVENT_ID)
        with patch("cogs.event_manager.event_invitation_identity", return_value=True), \
             patch("cogs.event_manager.call", AsyncMock(return_value={"invitations": [
                {"eventId": "other", "name": "Other", "revision": 1}, row]})):
            await review_event_invitation(cog, actor, EVENT_ID)
        view = actor.followup.send.await_args.kwargs["view"]
        assert view.rows == [row] and view.selected == row and view.accept.label == "Apply"
        assert not view.decline.disabled

    async def test_declined_direct_invite_reconciles_but_legacy_decline_does_not(self):
        actor = interaction(20)
        row = {"eventId": EVENT_ID, "name": "Raid", "revision": 7}
        for pending in (False, True):
            cog = SimpleNamespace(finish=AsyncMock())
            view = InvitationView(cog, actor, [row])
            view.selected = row
            with patch("cogs.event_manager.call", AsyncMock(return_value={
                    "state": "declined", "synchronizationPending": pending})) as api:
                await view.respond(actor, False)
                api.assert_awaited_once_with(actor, "invite-response", {
                    "eventId": EVENT_ID, "revision": 7, "accept": False})
            if pending:
                cog.finish.assert_awaited_once_with(actor, EVENT_ID,
                    "Invitation declined. Event chat access is being synchronized.", after_member_change=True)
            else:
                cog.finish.assert_not_awaited()

    async def test_untrusted_notification_and_web_experience_calls_are_denied(self):
        actor = interaction(contracts=APPLICATION_CONTRACTS | DIRECT_INVITE_CONTRACTS)
        with pytest.raises(PermissionError):
            await call(actor, "invite-notification-claim", DIRECT_INVITE_PAYLOAD)
        actor.client.skill_runtime.call_management.assert_not_awaited()
        guild = SimpleNamespace(id=1)
        runtime = SimpleNamespace(call_management=AsyncMock())
        web = GamerHQWebPlatformService(bot=SimpleNamespace(get_guild=lambda _: guild), skill_runtime=runtime)
        for contract in DIRECT_INVITE_CONTRACTS | {"event-manager.voice-join.v1", "event-manager.event-voice-join.v1",
                "event-manager.lobby-list.v1",
                "event-manager.lobby-close-preview.v1", "event-manager.lobby-close-confirm.v1"}:
            with pytest.raises(WebPlatformAuthorizationError, match="managed in Discord"):
                await web.call_management(guild_id=1, skill_id="event-manager", contract_id=contract,
                    payload={}, authorized_guild_ids=[1], actor_id=10)
        runtime.call_management.assert_not_awaited()


class Phase5EventExperiencePortTests(unittest.IsolatedAsyncioTestCase):
    async def test_completion_remains_reachable_from_fresh_attendance_menu(self):
        actor = interaction()
        manager = EventManager(None)
        row = {"status": "completed", "startAt": 1000, "revision": 2,
               "participants": ["10"], "completionSnapshot": {
                   "completedAt": 1800, "hostId": "10", "official": False}}
        result = {"state": STATE, "history": {"occurrences": [row]}}
        with patch("services.progression_completion.supports_completion", return_value=True), \
                patch("services.progression_completion.cutover", return_value=1500), \
                patch("cogs.event_navigation.time.time", return_value=2000), \
                patch("cogs.event_manager.call", AsyncMock(return_value=result)), \
                patch("cogs.event_completion.open_completion", AsyncMock()) as completion:
            root = EventActions(manager, actor, STATE, [row], True, attendance=True)
            await button(root, "Attendance").callback(actor)
            sub = actor.edit_original_response.await_args.kwargs["view"]
            assert button(sub, "Confirm Attendance")
            outsider = interaction(actor=20)
            await button(sub, "Confirm Attendance").callback(outsider)
            completion.assert_not_awaited()
            await button(sub, "Confirm Attendance").callback(actor)
            completion.assert_awaited_once_with(manager, actor, STATE, [row])
            ordinary = EventActions(manager, outsider, STATE, [row], False, attendance=True, menu="attendance")
            assert not any(item.label == "Confirm Attendance" for item in ordinary.children)
        with patch("services.progression_completion.supports_completion", return_value=True), \
                patch("services.progression_completion.cutover", return_value=None):
            disabled = EventActions(manager, actor, STATE, [row], True, attendance=True, menu="attendance")
            assert not any(item.label == "Confirm Attendance" for item in disabled.children)

    async def test_browser_denies_completion_and_experience_transports_together(self):
        guild = SimpleNamespace(id=1)
        runtime = SimpleNamespace(call_management=AsyncMock())
        web = GamerHQWebPlatformService(bot=SimpleNamespace(get_guild=lambda _: guild), skill_runtime=runtime)
        for contract in ("event-manager.completion-preview.v1", "event-manager.completion-confirm.v1",
                         "event-manager.completion-pending.v1", "event-manager.completion-ack.v1",
                         "event-manager.voice-join.v1", "event-manager.invite-notification-claim.v1",
                         "event-manager.lobby-close-confirm.v1", "event-manager.reminder-claim.v1"):
            with pytest.raises(WebPlatformAuthorizationError):
                await web.call_management(guild_id=1, skill_id="event-manager", contract_id=contract,
                    payload={}, authorized_guild_ids=[1], actor_id=10)
        runtime.call_management.assert_not_awaited()
