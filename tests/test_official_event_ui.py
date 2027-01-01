"""Official event UI uses the existing editor and actor-scoped contract."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cogs import event_manager, event_official
from cogs.event_editor import SkillEventEditor, SettingsView, ParticipationView
from cogs.event_navigation import EventPicker


class OfficialEventUITests(unittest.IsolatedAsyncioTestCase):
    def no_rank(self):
        patcher = patch("services.rank_perks.event_limit", return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def interaction(self):
        return SimpleNamespace(user=SimpleNamespace(id=10, guild_permissions=discord.Permissions.none()),
            guild=SimpleNamespace(id=1), response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(),
                                                                  edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()))

    def test_official_management_hints_do_not_fall_back_to_owner_or_manage_guild(self):
        member = SimpleNamespace(id=10, guild_permissions=discord.Permissions(manage_guild=True))
        event = {"ownerId": "10", "official": True}
        self.assertFalse(event_manager.can_manage(member, event))
        self.assertTrue(event_manager.can_manage(member, {**event, "canManageOfficial": True}))
        self.assertTrue(event_manager.can_manage(member, {"ownerId": "10"}))

    async def test_old_runtime_without_official_contracts_preserves_ordinary_ui(self):
        interaction = self.interaction()
        self.assertFalse(event_manager.supports_official(interaction))
        self.assertIsNone(await event_manager.official_policy(interaction))
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace())
        self.assertFalse(event_manager.supports_official(interaction))

    async def test_settings_offer_official_only_for_authorized_new_drafts(self):
        draft = {"name": "Raid", "startDate": "2030-01-01", "localTime": "19:00",
                 "timezone": "UTC", "kind": "once", "maxPlayers": 5, "visibility": "private"}
        ordinary = SkillEventEditor(10, (), dict(draft), guild_id=1)
        self.assertFalse(any("Type:" in item.label for item in SettingsView(ordinary).children
                             if getattr(item, "label", None)))
        organizer = SkillEventEditor(10, (), dict(draft), guild_id=1,
                                     official_policy={"version": 1, "canCreate": True})
        page = SettingsView(organizer)
        toggle = next(item for item in page.children if getattr(item, "label", "") == "Type: Member Event")
        interaction = self.interaction()
        await toggle.callback(interaction)
        self.assertTrue(page.draft["official"])
        self.assertNotIn("official", organizer.draft)
        await page.finish(interaction, apply=True)
        self.assertTrue(organizer.payload()["official"])
        self.assertIn("Official GamerHQ Event", organizer.content())
        page = SettingsView(organizer)
        toggle = next(item for item in page.children if getattr(item, "label", "") == "Type: Official Event")
        await toggle.callback(interaction)
        await page.finish(interaction, apply=True)
        self.assertNotIn("official", organizer.payload())

    async def test_dashboard_only_uses_authoritative_official_ids_and_hints(self):
        interaction = self.interaction()
        entry = event_official.OfficialTeamEntry(SimpleNamespace(), interaction)
        def event(eid, managed):
            return {"id": eid, "official": True, "canManageOfficial": managed, "members": ["10"],
                    "status": "active", "config": {"name": eid, "timezone": "UTC", "maxPlayers": 5}}
        with patch.object(event_manager, "official_policy", new=AsyncMock(return_value={"canCreate": True})), \
             patch.object(event_manager, "call", new=AsyncMock(side_effect=[
                 {"events": [{"eventId": "mine"}, {"eventId": "revoked"}]},
                 {"events": [event("mine", True), event("other", True), event("revoked", False)], "occurrences": []}
             ])):
            await entry.children[0].callback(interaction)
        picker = interaction.followup.send.await_args.kwargs["view"]
        self.assertIsInstance(picker, EventPicker)
        self.assertEqual([row["id"] for row in picker.events], ["mine"])
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])


    async def test_refused_organizer_gets_a_plain_reason(self):
        from skill_runtime.runtime.management_router import SkillManagementConflictError, SkillManagementError
        self.no_rank()
        refused = SkillManagementError("Target Skill rejected the management request.")
        state = {"id": "raid", "official": True, "status": "active", "canReassignOfficial": True, "members": ["10", "20"]}

        def person(ident, *, admin=False, bot=False, roles=()):
            return SimpleNamespace(id=ident, bot=bot, roles=roles, guild=SimpleNamespace(id=1),
                                   guild_permissions=discord.Permissions(administrator=admin))
        cases = ((person(30), refused, state, "This player is not an event member."),
                 (person(20), refused, state, "needs the rank Silver, the Event Manager or Streamer role"),
                 (person(20, admin=True), refused, state, "could not be assigned"),
                 (person(20, roles=[SimpleNamespace(id=77)]), refused, state, "could not be assigned"),
                 (person(20), refused, {**state, "canReassignOfficial": False}, "Only an administrator or Event Manager"),
                 (person(20), SkillManagementConflictError("Target Skill configuration changed."), state, "The event changed."))
        for member, error, current, expected in cases:
            with patch.object(event_manager, "call", new=AsyncMock(return_value={"state": current})), \
                 patch("services.streamer_area.role_id", return_value=77), \
                 patch.object(event_manager, "is_event_manager", return_value=False):
                text = await event_official.assignment_problem(self.interaction(), "raid", member, error)
            self.assertIn(expected, text)
            self.assertNotIn("Target Skill", text)

    async def test_organizer_confirm_reports_a_lost_role_without_saving(self):
        from skill_runtime.runtime.management_router import SkillManagementError
        self.no_rank()
        actor = self.interaction()
        cog = SimpleNamespace(finish=AsyncMock())
        member = SimpleNamespace(id=20, bot=False, roles=[], guild=SimpleNamespace(id=1), guild_permissions=discord.Permissions.none())
        view = event_official.OrganizerConfirm(cog, actor, {"eventId": "raid", "revision": 1, "organizerId": "20"},
                                               {"currentOrganizerId": "10", "organizerId": "20"}, member)
        state = {"official": True, "status": "active", "canReassignOfficial": True, "members": ["20"]}
        with patch.object(event_manager, "call", new=AsyncMock(side_effect=[SkillManagementError("Target Skill failed."),
                                                                            {"state": state}])) as api, \
             patch("services.streamer_area.role_id", return_value=77), \
             patch.object(event_manager, "is_event_manager", return_value=False):
            await view.confirm.callback(actor)
        self.assertEqual([row.args[1] for row in api.await_args_list], ["official-reassign-preview", "get"])
        self.assertIn("Event Manager or Streamer role", actor.followup.send.await_args.args[0])
        cog.finish.assert_not_awaited()

    async def test_official_and_application_controls_coexist(self):
        draft = {"name": "Raid", "startDate": "2030-01-01", "localTime": "19:00",
                 "timezone": "UTC", "kind": "once", "maxPlayers": 5, "visibility": "public"}
        policy = {"default": "direct_join", "maxQuestions": 5, "maxQuestionLength": 45,
                  "maxAnswerLength": 500, "privateInvitationRequired": True,
                  "modes": [{"value": "direct_join", "label": "Direct Join"},
                            {"value": "application_required", "label": "Application Required",
                             "eventKinds": ["once"], "nativeOnly": True}]}
        editor = SkillEventEditor(10, (), dict(draft), guild_id=1,
                                  official_policy={"version": 1, "canCreate": True},
                                  participation_policy=policy)
        page = SettingsView(editor)
        toggle = next(item for item in page.children if getattr(item, "label", "") == "Type: Member Event")
        participation = next(item for item in page.children if getattr(item, "label", "") == "Participation")
        actor = self.interaction()
        await toggle.callback(actor)
        self.assertEqual(toggle.label, "Type: Official Event")
        self.assertEqual(participation.label, "Participation")
        await participation.callback(actor)
        self.assertIsInstance(actor.response.edit_message.await_args.kwargs["view"], ParticipationView)
        await page.finish(actor, apply=True)
        self.assertTrue(editor.payload()["official"])

    async def test_web_new_official_operations_require_discord_adapter(self):
        from hosts.gamerhq.web_platform import GamerHQWebPlatformService, WebPlatformAuthorizationError
        guild = SimpleNamespace(id=1)
        runtime = SimpleNamespace(call_management=AsyncMock())
        service = GamerHQWebPlatformService(bot=SimpleNamespace(get_guild=lambda _: guild), skill_runtime=runtime)
        for actor in (None, 10, 20):
            for name in ("official-mine", "official-reassign-preview", "official-reassign", "create", "validate", "update"):
                with self.assertRaises(WebPlatformAuthorizationError):
                    await service.call_management(guild_id=1, skill_id="event-manager",
                        contract_id=f"event-manager.{name}.v1",
                        payload={"official": True} if name in ("create", "validate", "update") else {},
                        authorized_guild_ids=[1], actor_id=actor)
        runtime.call_management.assert_not_awaited()
