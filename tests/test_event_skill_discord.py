import asyncio
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.event_manager import EventManager, SkillEventEditor, call, can_manage, can_view, notify_invited, open_editor
from cogs.event_attendance import AttendanceView, LeaveMembershipView
from cogs.event_navigation import EventActions
from cogs.event_editor import (DateSelect, TimeSelect, PlayersSelect, RecurrenceSelect, WeekdayView,
    EventPreviewView, SettingsView, ParticipantsView, DetailsModal)
from cogs.event_editor import SettingModal
from cogs.lfg import WeekdayToggle, BuilderDateSelect, BuilderTimeSelect, BuilderPlayersSelect
from skill_runtime import ManagementField, ManagementFieldOption

FIELDS = (ManagementField(key="name", label="Name", type="string", config_path="name"),
    ManagementField(key="weekdays", label="Weekdays", type="multi_select", config_path="weekdays",
        options=tuple(ManagementFieldOption(str(day), name) for day, name in enumerate(
            ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))))
FIELDS += tuple(ManagementField(key=key, label=label, type=kind, config_path=key) for key, label, kind in (
    ("game", "Game", "string"), ("description", "Description", "long_text"), ("timezone", "Timezone", "timezone"),
    ("durationMinutes", "Duration in minutes", "integer"), ("autoEnroll", "Automatically enroll event members", "boolean"),
    ("voiceEnabled", "Temporary voice channel", "boolean"), ("voiceLeadMinutes", "Voice lead time (minutes)", "integer"),
    ("chatEnabled", "Persistent event chat", "boolean"), ("members", "Member IDs", "long_text"),
    ("invited", "Invited IDs", "long_text"), ("convertLegacySchedule", "Replace imported schedule", "boolean")))


class EventSkillDiscordTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Editor tests exercise the builder itself; the Events V2 creation
        # gate (team only) is covered in tests/test_event_creation_policy.py.
        gate = patch("cogs.event_manager.can_create_events", return_value=True)
        gate.start()
        self.addCleanup(gate.stop)

    def member(self, ident=10, admin=False):
        member = MagicMock(spec=discord.Member)
        member.id = ident
        member.guild_permissions = SimpleNamespace(administrator=admin, manage_guild=False)
        return member

    def test_private_visibility_and_owner_authorization(self):
        event = {"ownerId": "10", "members": ["20"], "invited": ["30"], "config": {"visibility": "private"}}
        self.assertTrue(can_manage(self.member(10), event))
        self.assertFalse(can_manage(self.member(20), event))
        self.assertFalse(can_view(self.member(30), event))
        self.assertFalse(can_view(self.member(40), event))
        self.assertTrue(can_view(self.member(40, True), event))

    async def test_schema_weekday_buttons_are_independent_and_invalidate_review(self):
        draft = {"name": "Raid", "kind": "recurring", "weekdays": ["0"]}
        editor = SkillEventEditor(10, FIELDS, draft)
        page = WeekdayView(editor)
        controls = [item for item in page.children if isinstance(item, WeekdayToggle)]
        self.assertEqual(len(controls), 7)
        editor.reviewed = "old"
        interaction = SimpleNamespace(user=self.member(), response=SimpleNamespace(edit_message=AsyncMock()))
        await controls[2].callback(interaction)
        self.assertEqual(draft["weekdays"], ["0"])
        self.assertEqual(page.selected, {0, 2})
        self.assertEqual(next(item for item in page.children if getattr(item, "day", None) == 2).style, discord.ButtonStyle.primary)
        await page.apply_days.callback(interaction)
        self.assertEqual(draft["weekdays"], [0, 2])
        self.assertIsNone(editor.reviewed)

    async def test_owner_editor_requires_current_preview_before_persistent_call(self):
        editor = SkillEventEditor(10, FIELDS, {"name": "Raid"})
        interaction = SimpleNamespace(user=self.member(), response=SimpleNamespace(send_message=AsyncMock()))
        with patch("cogs.event_manager.call", new_callable=AsyncMock) as api:
            await editor.save(interaction)
        api.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()

    async def test_creation_passes_stable_request_id_and_actor_to_public_skill_api(self):
        editor = SkillEventEditor(10, FIELDS, {"name": "Raid"})
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        interaction = SimpleNamespace(user=self.member(), response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(), followup=SimpleNamespace(send=AsyncMock()))
        with patch("cogs.event_manager.call", new_callable=AsyncMock, return_value={"event": {"id": "one"}}) as api:
            await editor.save(interaction)
        first = api.await_args_list[0].args
        self.assertEqual(first[1], "create")
        self.assertEqual(first[2]["ownerId"], "10")
        self.assertEqual(first[2]["requestId"], editor.request_id)
        self.assertEqual(api.await_args_list[1].args[1], "reconcile")

    def interaction(self, ident=10, guild=1):
        return SimpleNamespace(user=self.member(ident), guild=SimpleNamespace(id=guild),
            response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock(), send_modal=AsyncMock()),
            edit_original_response=AsyncMock(), followup=SimpleNamespace(send=AsyncMock()))

    def builder(self, **changes):
        draft = dict(name="Raid", kind="once", startDate="2030-01-07", localTime="19:00", timezone="Europe/Berlin",
            weekdays=[], maxPlayers=5, visibility="private", voiceEnabled=False, voiceLeadMinutes=15,
            members="10", invited="", description="", game="", durationMinutes=120, autoEnroll=False, chatEnabled=True,
            convertLegacySchedule=False)
        draft.update(changes)
        return SkillEventEditor(10, FIELDS, draft, guild_id=1)

    async def test_creation_title_uses_per_guild_host_configuration(self):
        interaction = self.interaction(guild=12)
        schema = SimpleNamespace(sections=[SimpleNamespace(fields=[SimpleNamespace(collection=SimpleNamespace(item_fields=FIELDS))])])
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(management_ui_schema=lambda skill: schema))
        with patch("cogs.event_manager.call", AsyncMock(return_value={"defaultDraft": self.builder().draft})), \
                patch("cogs.event_manager.db.get_setting", side_effect=[None, "  Co-op Night  "]) as setting:
            await open_editor(interaction)
            self.assertEqual(interaction.followup.send.await_args.kwargs["view"].draft["name"], "GamerHQ Event")
            await open_editor(interaction)
            self.assertEqual(interaction.followup.send.await_args.kwargs["view"].draft["name"], "Co-op Night")
            setting.assert_called_with("event_manager_default_title:12")

    async def test_request_prefill_opens_public_weekly_event_on_the_requested_day(self):
        interaction = self.interaction()
        schema = SimpleNamespace(sections=[SimpleNamespace(fields=[SimpleNamespace(collection=SimpleNamespace(item_fields=FIELDS))])])
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(management_ui_schema=lambda _: schema))
        draft = self.builder(visibility="private").draft  # 2030-01-07 is a Monday
        with patch("cogs.event_manager.call", AsyncMock(return_value={"defaultDraft": draft})), \
                patch("cogs.event_manager.db.get_setting", return_value=None):
            await open_editor(interaction, prefill={"name": "Live", "visibility": "public", "weekdays": [2]})
        opened = interaction.followup.send.await_args.kwargs["view"].draft
        self.assertEqual((opened["visibility"], opened["kind"], opened["weekdays"], opened["startDate"]),
                         ("public", "recurring", [2], "2030-01-09"))

    async def test_new_reminder_defaults_to_15_and_can_be_configured_off(self):
        interaction = self.interaction()
        schema = SimpleNamespace(sections=[SimpleNamespace(fields=[SimpleNamespace(collection=SimpleNamespace(item_fields=FIELDS))])])
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(management_ui_schema=lambda _: schema))
        with patch("cogs.event_manager.call", AsyncMock(return_value={"defaultDraft": self.builder(remindersEnabled=False).draft})), \
                patch("cogs.event_manager.db.get_setting", side_effect=[None, None, None, "off"]):
            await open_editor(interaction)
            view = interaction.followup.send.await_args.kwargs["view"]
            self.assertTrue(view.draft["remindersEnabled"])
            self.assertEqual(view.draft["voiceLeadMinutes"], 15)
            self.assertFalse(view.draft["voiceEnabled"])
            await open_editor(interaction)
            self.assertFalse(interaction.followup.send.await_args.kwargs["view"].draft["remindersEnabled"])

    async def test_attendance_window_draft_cancel_and_guild_guard(self):
        interaction = self.interaction()
        plan = {"name": "Raid", "timezone": "UTC", "windowStartAt": 1900000000, "revision": 2,
                "status": "active", "canEdit": True,
                "sessions": [{"startAt": 1900000000 + day * 86400, "revision": 3, "status": "scheduled",
                              "attending": True, "capacity": 5, "participants": ["10", "20"]} for day in (1, 15)]}
        view = AttendanceView(None, interaction, "internal-event", plan)
        self.assertEqual(len(view.sessions()), 1)
        self.assertFalse(await view.interaction_check(self.interaction(guild=2)))
        await next(item for item in view.children if getattr(item, "label", None) == "Show 4 Weeks").callback(interaction)
        self.assertEqual(len(view.sessions()), 2)
        select = next(item for item in view.children if isinstance(item, discord.ui.Select))
        select._values = ["1"]
        await select.callback(interaction)
        self.assertIn("<@20>", view.content())
        await next(item for item in view.children if getattr(item, "label", None) == "Leave This Session").callback(interaction)
        self.assertEqual(view.draft, {plan["sessions"][1]["startAt"]: False})
        with patch("cogs.event_manager.call", AsyncMock()) as api:
            await view.cancel(interaction)
            api.assert_not_called()
        permanent = LeaveMembershipView(None, interaction, "internal-event", {"config": {"visibility": "private"}})
        self.assertIn("lose access", permanent.content())

    async def test_quick_leave_is_bound_to_the_rendered_session(self):
        interaction = self.interaction()
        cog = SimpleNamespace(member_action=AsyncMock())
        event = {"id": "internal", "ownerId": "20", "members": ["10"], "status": "active",
                 "config": self.builder().draft}
        stamp = 1900000000
        view = EventActions(cog, interaction, event, [{"startAt": stamp, "status": "scheduled",
                                                       "participants": ["10"]}], False)
        button = next(item for item in view.children if item.label in ("Leave Event", "Skip Session"))
        await button.callback(interaction)
        cog.member_action.assert_awaited_once_with(interaction, "internal", "leave", start_at=stamp)

    async def test_invitation_dm_failure_never_falls_back_to_public_disclosure(self):
        response = SimpleNamespace(status=403, reason="Forbidden")
        denied = SimpleNamespace(send=AsyncMock(side_effect=discord.Forbidden(response, "DMs disabled")))
        permitted = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(id=1, name="Fixture", get_member={10: denied, 20: permitted}.get)
        denied.id, denied.guild, denied.bot = 10, guild, False
        permitted.id, permitted.guild, permitted.bot = 20, guild, False
        delivery = await notify_invited(guild, {"10", "20"})
        self.assertEqual(delivery, {"delivered": 1, "blocked": 0, "rejected": 1, "skipped": 0, "unconfirmed": 0})
        denied.send.assert_awaited_once()
        permitted.send.assert_awaited_once()
        self.assertIn("/lfg invitations", permitted.send.await_args.args[0])

    async def test_disabled_runtime_blocks_validation_and_create_but_not_existing_reads(self):
        interaction = self.interaction()
        api = AsyncMock(return_value={"events": []})
        status = SimpleNamespace(installed=True, configured=True, enabled=False, running=False, health="DISABLED")
        runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _: True), call_management=api,
                                  status=AsyncMock(return_value=status))
        interaction.client = SimpleNamespace(skill_runtime=runtime)
        for operation in ("validate", "create"):
            with self.assertRaisesRegex(ValueError, "not running"):
                await call(interaction, operation, self.builder().draft)
        api.assert_not_awaited()
        await call(interaction, "list", {})
        api.assert_awaited_once()
        status.enabled = status.running = True
        status.configured = False  # First event may establish domain configuration.
        status.health = "PASS"
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": false}'):
            with self.assertRaisesRegex(ValueError, "Public events are not authorized"):
                await call(interaction, "create", self.builder(visibility="public").draft)
        self.assertEqual(api.await_count, 1)
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": true}'):
            await call(interaction, "create", self.builder(visibility="public").draft)
        self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.create.v1")

    async def test_reconcile_requires_manager_and_saved_visibility_policy(self):
        interaction = self.interaction(ident=20)
        state = {"ownerId": "10", "config": {"visibility": "public"}}
        api = AsyncMock(return_value={"state": state})
        runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _: True), call_management=api,
            status=AsyncMock(return_value=SimpleNamespace(installed=True, configured=True,
                enabled=True, running=True, health="PASS")))
        interaction.client = SimpleNamespace(skill_runtime=runtime)
        with self.assertRaises(PermissionError):
            await call(interaction, "reconcile", {"eventId": "one"})
        self.assertEqual(api.await_count, 1)
        interaction.user = self.member(10)
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": false}'):
            with self.assertRaisesRegex(ValueError, "not authorized"):
                await call(interaction, "reconcile", {"eventId": "one"})
        self.assertEqual(api.await_count, 2)
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": true}'), \
                patch("services.public_event_cards.sync", AsyncMock(return_value="PUBLISHED")):
            await call(interaction, "reconcile", {"eventId": "one"})
        self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.reconcile.v1")
        self.assertEqual(api.await_args.kwargs["payload"], {"eventId": "one"})
        interaction.user = self.member(20)
        with patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": true}'), \
                patch("services.public_event_cards.sync", AsyncMock(return_value="PUBLISHED")):
            await call(interaction, "reconcile", {"eventId": "one"}, after_member_change=True)
        self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.reconcile.v1")

    async def test_mutation_rechecks_owner_and_guild_before_dispatch(self):
        interaction = self.interaction(ident=20, guild=2)
        current = {"state": {"ownerId": "10"}}
        api = AsyncMock(return_value=current)
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(
            registry=SimpleNamespace(contains=lambda _: True), call_management=api))
        with self.assertRaises(PermissionError):
            await call(interaction, "delete", {"eventId": "guessed", "revision": 1})
        api.assert_awaited_once()
        self.assertEqual(api.await_args.kwargs["guild_id"], 2)
        interaction.user = self.member(20, admin=True)
        await call(interaction, "delete", {"eventId": "guessed", "revision": 1})
        self.assertEqual(api.await_args.kwargs["contract_id"], "event-manager.delete.v1")

    async def test_deleted_event_cleanup_requires_admin_and_compatible_contract(self):
        interaction = self.interaction(ident=20, guild=2)
        api = AsyncMock(return_value={"events": []})
        exposed = [SimpleNamespace(id=f"event-manager.{operation}.v1")
                   for operation in ("cleanup-list", "cleanup-preview", "cleanup")]
        registry = SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(
            manifest=SimpleNamespace(management_apis=SimpleNamespace(exposes=exposed))))
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(registry=registry, call_management=api))
        for operation in ("cleanup-list", "cleanup-preview", "cleanup"):
            with self.assertRaises(PermissionError):
                await call(interaction, operation, {})
        api.assert_not_awaited()
        interaction.user = self.member(20, admin=True)
        for operation in ("cleanup-list", "cleanup-preview", "cleanup"):
            await call(interaction, operation, {"eventId": "retained", "revision": 3})
            self.assertEqual(api.await_args.kwargs["contract_id"], f"event-manager.{operation}.v1")
            self.assertEqual(api.await_args.kwargs["guild_id"], 2)
            self.assertEqual(api.await_args.kwargs["actor_id"], 20)
        exposed.clear()
        with self.assertRaisesRegex(ValueError, "compatible"):
            await call(interaction, "cleanup-list", {})
        self.assertEqual(api.await_count, 3)

    async def test_runtime_cleanup_authorization_is_fresh_and_tenant_bound(self):
        from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
        member = SimpleNamespace(id=20, guild=SimpleNamespace(id=2),
                                 guild_permissions=SimpleNamespace(administrator=False, manage_guild=False))
        fetch = AsyncMock(return_value=member)
        dispatch = AsyncMock(return_value={"events": []})
        runtime = SimpleNamespace(_require_scope=MagicMock(), _guild=lambda _: SimpleNamespace(fetch_member=fetch),
                                  _require_event_authority=MagicMock(), management=SimpleNamespace(call=dispatch),
                                  _configuration_mutation_contracts=lambda _: set())
        async def invoke(actor):
            return await GamerHQSkillRuntime.call_management(runtime, guild_id=2, skill_id="event-manager",
                contract_id="event-manager.cleanup.v1", payload={"eventId": "retained", "revision": 3},
                actor_id=actor)
        with self.assertRaises(PermissionError):
            await invoke(None)
        fetch.assert_not_awaited()
        with self.assertRaises(PermissionError):
            await invoke(20)
        member.guild_permissions.administrator = True
        member.guild.id = 3
        with self.assertRaises(PermissionError):
            await invoke(20)
        dispatch.assert_not_awaited()
        runtime._require_event_authority.assert_not_called()
        member.guild.id = 2
        await invoke(20)
        dispatch.assert_awaited_once()
        self.assertEqual(fetch.await_count, 3)
        self.assertEqual(dispatch.await_args.kwargs["guild_id"], 2)

    async def test_delete_uses_retirement_contract_only_when_both_operations_exist(self):
        interaction = self.interaction()
        event = {"id": "native", "ownerId": "10", "status": "active",
                 "config": self.builder().draft, "members": ["10"]}
        exposed = []
        interaction.client = SimpleNamespace(skill_runtime=SimpleNamespace(registry=SimpleNamespace(
            get=lambda _: SimpleNamespace(manifest=SimpleNamespace(management_apis=SimpleNamespace(exposes=exposed))))))
        manager = EventManager(None)
        for names, expected in (([], "delete"), (["delete-retire"], "delete"),
                                 (["delete-retire", "delete-retire-preview"], "delete-retire")):
            exposed[:] = [SimpleNamespace(id=f"event-manager.{name}.v1") for name in names]
            with patch("cogs.event_manager.call", AsyncMock(side_effect=[
                    {"state": event}, {"revision": 4, "retention": "Reviewed policy."}])) as api:
                await manager.action(interaction, "native", "delete")
            self.assertEqual(api.await_args.args[1], expected + "-preview")
            view = interaction.followup.send.await_args.kwargs["view"]
            self.assertEqual(view.operation, expected)
            self.assertEqual(view.confirm.label, "Delete Event")

    async def test_cleanup_preview_has_explicit_destructive_confirmation(self):
        interaction = self.interaction()
        manager = EventManager(None)
        with patch("cogs.event_manager.call", AsyncMock(return_value={
                "revision": 4, "retention": "The text channel and its messages will be deleted."})) as api:
            await manager.action(interaction, "retained", "cleanup")
        api.assert_awaited_once_with(interaction, "cleanup-preview", {"eventId": "retained"})
        response = interaction.followup.send.await_args
        self.assertIn("messages will be deleted", response.args[0])
        view = response.kwargs["view"]
        self.assertEqual(view.operation, "cleanup")
        self.assertEqual(view.revision, 4)
        self.assertEqual(view.confirm.label, "Clean Up Event")

    async def test_public_discovery_excludes_private_even_for_admin_and_rechecks_visibility(self):
        interaction = self.interaction()
        interaction.user = self.member(admin=True)
        first = {"id": "public", "ownerId": "10", "status": "active", "members": ["10"],
                 "config": self.builder(name="Public Raid", visibility="public").draft}
        private = {**first, "id": "secret", "config": self.builder(name="Private Raid", visibility="private").draft}
        paused = {**first, "id": "paused", "status": "paused"}
        manager = EventManager(None)
        rows = [{"eventId": ident, "status": "scheduled", "startAt": 4102444800, "participants": ["10"]}
                for ident in ("public", "secret", "paused")]
        with patch("cogs.event_manager.call", AsyncMock(return_value={"events": [first, private, paused], "occurrences": rows})):
            await manager.navigate(interaction, "browse-public", ignore_channel=True)
        view = interaction.followup.send.await_args.kwargs["view"]
        self.assertEqual([option.label for option in view.children[0].options], ["Public Raid"])
        with patch("cogs.event_manager.call", AsyncMock(return_value={"state": private})):
            with self.assertRaisesRegex(ValueError, "no longer publicly available"):
                await manager.action(interaction, "public", "browse-public")

    async def test_event_picker_uses_titles_and_distinguishes_owner_from_admin(self):
        interaction = self.interaction()
        interaction.channel = None
        first = {"id": "internal-a", "ownerId": "10", "status": "active", "members": ["10"],
                 "config": self.builder(name="Raid One").draft}
        other = {**first, "id": "internal-b", "ownerId": "20", "config": self.builder(name="Raid Two").draft}
        manager = EventManager(None)
        with patch("cogs.event_manager.call", AsyncMock(return_value={"events": [first, other]})):
            await manager.navigate(interaction, "edit")
            picker = interaction.followup.send.await_args.kwargs["view"]
            self.assertIn("My Events", picker.content())
            self.assertEqual([option.label for option in picker.children[0].options], ["Raid One"])
            interaction.user = self.member(admin=True)
            await manager.navigate(interaction, "manage")
            picker = interaction.followup.send.await_args.kwargs["view"]
            self.assertIn("All Events", picker.content())
            self.assertEqual([option.label for option in picker.children[0].options], ["Raid One", "Raid Two"])

    async def test_compact_component_and_copy_snapshot(self):
        editor = self.builder()
        snapshot = {"content": editor.content(), "rows": [[{
            "type": "select" if isinstance(item, discord.ui.Select) else "button",
            "label": getattr(item, "label", None), "placeholder": getattr(item, "placeholder", None),
            "choices": [o.label for o in item.options] if isinstance(item, RecurrenceSelect) else None,
        } for item in editor.children if item.row == row] for row in range(5)]}
        expected = json.loads((Path(__file__).parent / "fixtures" / "skill-event-compact-ui.json").read_text(encoding="utf-8"))
        self.assertEqual(snapshot, expected)
        self.assertIsInstance(editor.children[0], BuilderDateSelect)
        self.assertIsInstance(editor.children[1], BuilderTimeSelect)
        self.assertIsInstance(editor.children[2], BuilderPlayersSelect)
        for technical in ("2030405060708090", "False", "True", "convertLegacySchedule", "comma-separated", "weekdays:"):
            self.assertNotIn(technical, editor.content())
        for view in (editor, WeekdayView(editor), EventPreviewView(editor), SettingsView(editor), ParticipantsView(editor)):
            for item in view.to_components():
                self.assertLessEqual(len(item["components"]), 5)
            self.assertLessEqual(len(view.to_components()), 5)

    async def test_nonstandard_existing_schedule_and_capacity_are_not_lost(self):
        editor = self.builder(localTime="00:17", maxPlayers=150, timezone="America/New_York", members="123456789012345678")
        self.assertIn("12:17 AM", editor.content())
        self.assertIn(discord.utils.escape_markdown("America/New_York"), editor.content())
        self.assertNotIn("123456789012345678", editor.content())
        for child in editor.children[:3]:
            self.assertEqual(sum(option.default for option in child.options), 1)
            self.assertLessEqual(len(child.options), 25)
        self.assertEqual(next(o.value for o in editor.children[1].options if o.default), "12:17")
        self.assertEqual(editor.draft["localTime"], "00:17")
        self.assertEqual(editor.draft["maxPlayers"], 150)

    async def test_existing_controls_update_only_draft_and_require_preview_again(self):
        editor = self.builder()
        with patch("cogs.event_manager.call", new_callable=AsyncMock) as api:
            for cls, value, key, expected in ((DateSelect, "2030-01-09", "startDate", "2030-01-09"),
                    (TimeSelect, "12:00", "localTime", "12:00"), (PlayersSelect, "8", "maxPlayers", 8)):
                editor.reviewed = "old"
                select = next(item for item in editor.children if isinstance(item, cls))
                select._values = [value]
                await select.callback(self.interaction())
                self.assertEqual(editor.draft[key], expected)
                self.assertIsNone(editor.reviewed)
            await editor.ampm_button.callback(self.interaction())
            self.assertEqual(editor.draft["localTime"], "00:00")
            await editor.voice_lead.callback(self.interaction())
            self.assertTrue(editor.draft["voiceEnabled"])
            self.assertEqual(editor.draft["voiceLeadMinutes"], 5)
            await editor.visibility_button.callback(self.interaction())
            self.assertEqual(editor.draft["visibility"], "public")
        api.assert_not_awaited()

    async def test_weekday_page_stays_usable_when_discord_rejects_the_answer(self):
        editor = self.builder()
        before = dict(editor.draft)
        page = WeekdayView(editor)
        page.selected = {2}
        late = self.interaction()
        late.response.edit_message = AsyncMock(side_effect=discord.NotFound(
            SimpleNamespace(status=404, reason="Not Found"), {"code": 10062, "message": "Unknown interaction"}))
        with self.assertRaises(discord.NotFound):
            await page.apply_days.callback(late)
        self.assertEqual(editor.draft, before)
        self.assertFalse(page.is_finished())
        again = self.interaction()
        await page.apply_days.callback(again)
        again.response.edit_message.assert_awaited_once()
        self.assertEqual((editor.draft["kind"], editor.draft["weekdays"]), ("recurring", [2]))
        # The draft changed elsewhere: Apply is refused, Cancel still leads back.
        stale = WeekdayView(editor)
        editor.draft["maxPlayers"] = 7
        self.assertFalse(await stale.interaction_check(self.interaction()))
        leave = self.interaction()
        leave.data = {"custom_id": stale.back.custom_id}
        self.assertTrue(await stale.interaction_check(leave))

    async def test_recurring_event_can_have_a_last_date(self):
        from cogs.event_editor import LastDateModal
        self.assertNotIn("Last Date", [c.label for c in WeekdayView(self.builder()).children])  # older Event Manager
        extra = (ManagementField(key="lastDate", label="Last date", type="string", config_path="lastDate"),)
        with patch(f"{__name__}.FIELDS", FIELDS + extra):
            editor = self.builder(startDate="2030-01-02", kind="recurring", weekdays=[2])
        self.assertIn(extra[0], editor.fields)
        page = WeekdayView(editor)
        self.assertIn("Last Date", [c.label for c in page.children])
        self.assertIn("Repeats until", page.content())
        for value, message in (("31.01.2030", "YYYY-MM-DD"), ("2030-01-01", "before the first date (2 January 2030)")):
            modal, refused = LastDateModal(page), self.interaction()
            modal.value._value = value
            await modal.on_submit(refused)
            self.assertIn(message, refused.response.send_message.await_args.args[0])
            self.assertEqual(page.last_date, "")
        modal = LastDateModal(page)
        modal.value._value = "2030-01-31"
        await modal.on_submit(self.interaction())
        self.assertIn("Ends after 31 January 2030.", page.content())
        self.assertNotIn("lastDate", editor.draft)
        await page.apply_days.callback(self.interaction())
        self.assertEqual(editor.draft["lastDate"], "2030-01-31")
        self.assertIn("Every Wednesday until 31 January 2030", editor.content())
        select = next(c for c in editor.children if isinstance(c, RecurrenceSelect))
        select._values = ["once"]
        await select.callback(self.interaction())
        self.assertEqual((editor.draft["kind"], editor.draft["lastDate"]), ("once", ""))

    async def test_weekday_back_empty_and_one_time_keep_review_safe(self):
        editor = self.builder(kind="recurring", weekdays=[0, 2])
        page = WeekdayView(editor)
        page.selected = {4}
        await page.back.callback(self.interaction())
        self.assertEqual(editor.draft["weekdays"], [0, 2])
        page = WeekdayView(editor)
        page.selected.clear()
        denied = self.interaction()
        await page.apply_days.callback(denied)
        denied.response.send_message.assert_awaited_once()
        select = next(c for c in editor.children if isinstance(c, RecurrenceSelect))
        self.assertEqual([option.value for option in select.options], ["once", "recurring"])
        select._values = ["once"]
        await select.callback(self.interaction())
        self.assertEqual(editor.draft["weekdays"], [])
        self.assertEqual(editor.draft["kind"], "once")
        select = next(c for c in editor.children if isinstance(c, RecurrenceSelect))
        select._values = ["recurring"]
        interaction = self.interaction()
        await select.callback(interaction)
        self.assertEqual(interaction.response.edit_message.await_args.kwargs["view"].selected, {0, 2})

    async def test_preview_opens_familiar_confirmation_and_edit_invalidates_it(self):
        editor = self.builder(kind="recurring", weekdays=[0, 2, 4])
        interaction = self.interaction()
        with patch("cogs.event_manager.call", new_callable=AsyncMock, return_value={"nextOccurrence": 1894042800}) as api:
            await editor.preview.callback(interaction)
        self.assertEqual(api.await_args.args[1], "validate")
        shown = interaction.edit_original_response.await_args.kwargs
        self.assertIn("# 📅 Event Preview", shown["content"])
        self.assertIn("Every Monday, Wednesday, Friday", shown["content"])
        self.assertIsInstance(shown["view"], EventPreviewView)
        self.assertEqual(shown["view"].confirm.label, "Create Event")
        self.assertIsNotNone(editor.reviewed)
        await shown["view"].edit.callback(self.interaction())
        self.assertIsNone(editor.reviewed)

    async def test_preview_failure_and_concurrent_draft_change_cannot_confirm(self):
        editor = self.builder()
        async def change(*args):
            editor.draft["name"] = "Changed while validation was pending"
            return {}
        for behavior in (ValueError("Invalid schedule"), change):
            with patch("cogs.event_manager.call", new_callable=AsyncMock, side_effect=behavior):
                await editor.preview.callback(self.interaction())
            self.assertIsNone(editor.reviewed)

    async def test_all_pages_and_callbacks_reject_wrong_actor_or_guild(self):
        editor = self.builder()
        original = dict(editor.draft)
        for interaction in (self.interaction(20), self.interaction(guild=2)):
            with patch("cogs.event_manager.call", new_callable=AsyncMock) as api:
                for item in editor.children:
                    if isinstance(item, discord.ui.Select):
                        item._values = [item.options[0].value]
                    await item.callback(interaction)
                for page in (WeekdayView(editor), SettingsView(editor), ParticipantsView(editor), EventPreviewView(editor)):
                    self.assertFalse(await page.interaction_check(interaction))
            api.assert_not_awaited()
        self.assertEqual(editor.draft, original)

    async def test_player_picker_preserves_existing_members_and_uses_names(self):
        editor = self.builder(members=",".join(str(i) for i in range(1, 45)), maxPlayers=50)
        page = ParticipantsView(editor)
        self.assertEqual([item.label for item in page.children], ["Apply", "Cancel", "Add Player", "Remove Player"])
        await page.add.callback(self.interaction())
        add = next(c for c in page.children if c.row == 0)
        add._values = [SimpleNamespace(id=60, bot=False), SimpleNamespace(id=61, bot=True)]
        await add.callback(self.interaction())
        self.assertEqual(len(page.draft["members"].split(",")), 44)
        self.assertEqual(len(editor.draft["members"].split(",")), 44)
        self.assertNotIn("61", page.draft["members"].split(","))
        await page.apply.callback(self.interaction())
        self.assertEqual(editor.draft["invited"], "60")
        self.assertEqual(len(editor.draft["members"].split(",")), 44)
        page = ParticipantsView(editor)
        await page.remove.callback(self.interaction())
        remove = next(c for c in page.children if c.row == 0)
        remove._values = [SimpleNamespace(id=60, bot=False)]
        await remove.callback(self.interaction())
        await page.cancel.callback(self.interaction())
        self.assertIn("60", editor.draft["invited"].split(","))
        self.assertIsNone(editor.reviewed)

    async def test_direct_add_makes_members_and_keeps_application_approval(self):
        editor = self.builder(members="10", invited="60", maxPlayers=50)
        editor.direct_members = True
        page = ParticipantsView(editor)
        self.assertIn("right away", page.content())
        await page.add.callback(self.interaction())
        add = next(c for c in page.children if c.row == 0)
        self.assertEqual(add.placeholder, "Choose players to add")
        add._values = [SimpleNamespace(id=60, bot=False), SimpleNamespace(id=70, bot=False), SimpleNamespace(id=61, bot=True)]
        await add.callback(self.interaction())
        await page.apply.callback(self.interaction())
        self.assertEqual((editor.draft["members"], editor.draft["invited"]), ("10,60,70", ""))
        self.assertIs(editor.payload()["directMembers"], True)
        self.assertNotIn("directMembers", editor.draft)
        editor.draft["participationMode"] = "application_required"
        page = ParticipantsView(editor)
        self.assertFalse(page.direct())
        self.assertIn("host approval is required", page.content())
        self.assertNotIn("directMembers", self.builder().payload())

    async def test_saved_direct_members_get_one_private_notice_without_the_host(self):
        editor = self.builder(members="10,20")
        editor.direct_members = True
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        interaction = self.interaction()
        event = {"id": "one", "members": ["10", "20", "30"], "invited": [], "config": {"name": "Raid"}}
        counts = {"delivered": 1, "blocked": 0, "rejected": 0, "skipped": 0, "unconfirmed": 0}
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[{"event": event}, {}])) as api, \
             patch("cogs.event_manager.notify_added_members", AsyncMock(return_value=counts)) as notify:
            await editor.save(interaction)
        self.assertIs(api.await_args_list[0].args[2]["directMembers"], True)
        notify.assert_awaited_once_with(interaction.guild, event, {"30"})
        notice = interaction.followup.send.await_args
        self.assertTrue(notice.kwargs["ephemeral"])
        self.assertIn("Added 1 player to the event", notice.args[0])

    async def test_added_member_notice_names_the_way_out_and_never_pings(self):
        from cogs import event_manager
        with patch.object(event_manager, "_private_event_notice_outcome", AsyncMock(side_effect=["delivered", "blocked"])) as send:
            counts = await event_manager.notify_added_members(
                SimpleNamespace(id=1, name="GamerHQ"), {"config": {"name": "Raid"}}, {"20", "30", "bad"})
        self.assertEqual((counts["delivered"], counts["blocked"], counts["skipped"]), (1, 1, 1))
        self.assertIn("Leave Event", send.await_args_list[0].args[2])

    def test_direct_add_needs_event_manager_0_1_16(self):
        from cogs.event_manager import supports_direct_members
        def client(version):
            return SimpleNamespace(skill_runtime=SimpleNamespace(registry=SimpleNamespace(
                get=lambda _skill: SimpleNamespace(manifest=SimpleNamespace(version=version)))))
        self.assertFalse(supports_direct_members(client("0.1.15")))
        self.assertTrue(supports_direct_members(client("0.1.16")))
        self.assertFalse(supports_direct_members(client("dev")))
        self.assertFalse(supports_direct_members(SimpleNamespace()))

    async def test_title_game_description_and_advanced_settings_remain_accessible(self):
        editor = self.builder(name="X" * 90)
        modal = DetailsModal(editor)
        self.assertEqual(modal.title_input.default, "X" * 90)
        modal.title_input._value, modal.game._value, modal.description._value = "Ranked Night", "Arena", "Team practice"
        await modal.on_submit(self.interaction())
        self.assertEqual([editor.draft[k] for k in ("name", "game", "description")], ["Ranked Night", "Arena", "Team practice"])
        page = SettingsView(editor)
        options = next(c for c in page.children if isinstance(c, discord.ui.Select)).options
        self.assertIn("Temporary voice channel", [option.label for option in options])
        self.assertNotIn("Replace imported schedule and end condition", [option.label for option in options])
        self.assertNotIn("Member IDs", [option.label for option in options])

    async def test_advanced_toggle_and_invalid_schedule_input_never_persist(self):
        editor = self.builder()
        page = SettingsView(editor)
        select = next(c for c in page.children if isinstance(c, discord.ui.Select))
        select._values = [next(option.value for option in select.options if option.label == "Temporary voice channel")]
        editor.reviewed = "old"
        with patch("cogs.event_manager.call", new_callable=AsyncMock) as api:
            await select.callback(self.interaction())
            self.assertFalse(editor.draft["voiceEnabled"])
            self.assertTrue(page.draft["voiceEnabled"])
            self.assertEqual(editor.reviewed, "old")
            field = ManagementField(key="localTime", label="Time", type="string", config_path="localTime")
            modal = SettingModal(page, field)
            modal.value._value = "tomorrow evening"
            interaction = self.interaction()
            await modal.on_submit(interaction)
            interaction.response.send_message.assert_awaited_once()
            self.assertEqual(editor.draft["localTime"], "19:00")
            await page.apply.callback(self.interaction())
            self.assertTrue(editor.draft["voiceEnabled"])
            self.assertIsNone(editor.reviewed)
        api.assert_not_awaited()

    async def test_duplicate_and_concurrent_confirmation_persists_and_reconciles_once(self):
        editor = self.builder()
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        with patch("cogs.event_manager.call", new_callable=AsyncMock, return_value={"event": {"id": "one"}}) as api:
            await asyncio.gather(editor.save(self.interaction()), editor.save(self.interaction()))
            await editor.save(self.interaction())
        self.assertEqual([args.args[1] for args in api.await_args_list], ["create", "reconcile"])

    async def test_saved_event_is_not_recreated_after_reconcile_failure(self):
        editor = self.builder()
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        interaction = self.interaction()
        with patch("cogs.event_manager.call", new_callable=AsyncMock, side_effect=[{"event": {"id": "one"}}, RuntimeError("transient")]) as api:
            await editor.save(interaction)
            await editor.save(self.interaction())
        self.assertTrue(editor.submitted)
        self.assertIn("synchronization is pending", interaction.edit_original_response.await_args.kwargs["content"])
        self.assertEqual(api.await_count, 2)

    async def test_saved_invitation_delivery_feedback_is_private_and_does_not_repeat_save(self):
        editor = self.builder()
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        interaction = self.interaction()
        event = {"id": "one", "invited": ["20", "30"]}
        counts = {"delivered": 1, "blocked": 1, "rejected": 0, "skipped": 0, "unconfirmed": 0}
        with patch("cogs.event_manager.call", AsyncMock(side_effect=[{"event": event}, {}])) as api, \
             patch("cogs.event_manager.notify_saved_invites", AsyncMock(return_value=counts)) as notify:
            await editor.save(interaction)
            await editor.save(self.interaction())
            self.assertEqual([args.args[1] for args in api.await_args_list], ["create", "reconcile"])
            notify.assert_awaited_once_with(interaction, event, {"20", "30"}, synchronized=True)
        self.assertTrue(editor.submitted)
        self.assertIn("Event saved", interaction.edit_original_response.await_args.kwargs["content"])
        notice = interaction.followup.send.await_args
        self.assertTrue(notice.kwargs["ephemeral"])
        self.assertIn("1 confirmed", notice.args[0])
        self.assertIn("1 blocked by Discord (50007)", notice.args[0])
        self.assertIn("0 not attempted", notice.args[0])
        self.assertIn("/lfg invitations", notice.args[0])
        self.assertNotIn("<@20>", notice.args[0])
        self.assertNotIn("<@30>", notice.args[0])

    async def test_edit_rechecks_authorization_and_uses_original_revision(self):
        editor = self.builder()
        editor.event_id, editor.revision = "one", 7
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        state = {"ownerId": "10"}
        with patch("cogs.event_manager.call", new_callable=AsyncMock, side_effect=[{"state": state}, {"event": {"id": "one"}}, {}]) as api:
            await editor.save(self.interaction())
        self.assertEqual(api.await_args_list[1].args[1], "update")
        self.assertEqual(api.await_args_list[1].args[2]["revision"], 7)
        self.assertNotIn("requestId", api.await_args_list[1].args[2])
        editor.submitted = False
        with patch("cogs.event_manager.call", new_callable=AsyncMock, return_value={"state": {"ownerId": "20"}}) as api:
            await editor.save(self.interaction())
        self.assertEqual(api.await_count, 1)

    async def test_imported_finite_schedule_preview_uses_skill_state_and_requires_explicit_conversion(self):
        editor = self.builder(kind="recurring", weekdays=[0])
        editor.event_id, editor.revision, editor.legacy_schedule = "imported", 5, True
        interaction = self.interaction()
        with patch("cogs.event_manager.call", new_callable=AsyncMock, side_effect=[
                {"state": {"ownerId": "10"}}, {"nextOccurrence": 1900000000},
                {"state": {"nextOccurrence": None}}]) as api:
            await editor.preview.callback(interaction)
        self.assertEqual([call.args[1] for call in api.await_args_list], ["get", "validate", "get"])
        content = interaction.edit_original_response.await_args.kwargs["content"]
        self.assertIn("No future occurrence", content)
        self.assertIn("existing end condition retained", content)
        self.assertFalse(editor.payload()["convertLegacySchedule"])
        self.assertIn("imported schedule", WeekdayView(editor).content())


class PublicCardLockRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_join_and_leave_release_card_lock_before_reconcile(self):
        from services import public_event_cards as cards
        for action in ("join", "leave"):
            with self.subTest(action=action):
                guild = SimpleNamespace(id=900)
                lock = asyncio.Lock()
                interaction = SimpleNamespace(
                    data={"custom_id": f"gamerhq:lfg-card:{action}:" + "a" * 32 + ":123"},
                    guild=guild, channel=object(), message=object(),
                    response=SimpleNamespace(is_done=lambda: False, defer=AsyncMock()),
                    followup=SimpleNamespace(send=AsyncMock()),
                )
                cog = MagicMock(spec=EventManager)

                async def member_action(interaction, event_id, requested, *, start_at, defer_finish):
                    self.assertTrue(lock.locked())
                    self.assertTrue(defer_finish)
                    self.assertEqual((event_id, requested, start_at), ("one", action, 123))
                    return "Attendance saved."

                async def finish(interaction, event_id, message, *, after_member_change):
                    self.assertFalse(lock.locked())
                    async with lock:
                        self.assertTrue(after_member_change)
                        self.assertEqual((event_id, message), ("one", "Attendance saved."))

                cog.member_action = AsyncMock(side_effect=member_action)
                cog.finish = AsyncMock(side_effect=finish)
                with patch.object(cards, "guild_lock", return_value=lock), \
                        patch.object(cards, "resolve_control", return_value=("one", 123)), \
                        patch.object(cards, "project", return_value={"one": SimpleNamespace(start_at=123)}), \
                        patch("cogs.event_manager.require_event_ready", AsyncMock()), \
                        patch("cogs.event_manager.call", AsyncMock(return_value={})):
                    await asyncio.wait_for(EventManager.on_interaction(cog, interaction), timeout=1)
                cog.member_action.assert_awaited_once()
                cog.finish.assert_awaited_once()
                self.assertFalse(lock.locked())


class PublicEventShareRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_share_returns_copyable_public_card_url_without_mutating_event(self):
        from services import public_event_cards as cards
        guild = SimpleNamespace(id=900)
        channel = SimpleNamespace(id=901)
        message = SimpleNamespace(id=902, guild=guild, channel=channel,
                                  jump_url="https://invalid.example/not-the-card")
        interaction = SimpleNamespace(
            data={"custom_id": "gamerhq:lfg-card:share:" + "a" * 32 + ":123"},
            guild=guild, channel=channel, message=message,
            response=SimpleNamespace(is_done=lambda: False, defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()))
        cog = MagicMock(spec=EventManager)
        with patch.object(cards, "guild_lock", return_value=asyncio.Lock()), \
             patch.object(cards, "resolve_control", return_value=("one", 123)), \
             patch.object(cards, "project", return_value={"one": SimpleNamespace(start_at=123)}), \
             patch("cogs.event_manager.require_event_ready", AsyncMock()), \
             patch("cogs.event_manager.call", AsyncMock(return_value={})) as api:
            await EventManager.on_interaction(cog, interaction)
        url = "https://discord.com/channels/900/901/902"
        sent = interaction.followup.send.await_args
        self.assertIn(url, sent.args[0])
        self.assertNotIn(message.jump_url, sent.args[0])
        self.assertTrue(sent.kwargs["ephemeral"])
        self.assertEqual(sent.kwargs["view"].children[0].label, "Open Event")
        self.assertEqual(sent.kwargs["view"].children[0].url, url)
        self.assertEqual([item.args[1] for item in api.await_args_list], ["list"])
        cog.member_action.assert_not_called()
        cog.finish.assert_not_called()

    async def test_share_denies_stale_private_or_foreign_card(self):
        from services import public_event_cards as cards
        guild = SimpleNamespace(id=900)
        channel = SimpleNamespace(id=901)
        for identity, projected, message_guild in (
            (None, {}, guild),
            (("one", 123), {}, guild),
            (("one", 123), {"one": SimpleNamespace(start_at=124)}, guild),
            (("one", 123), {"one": SimpleNamespace(start_at=123)}, SimpleNamespace(id=999)),
        ):
            with self.subTest(identity=identity, projected=projected, guild=message_guild.id):
                interaction = SimpleNamespace(
                    data={"custom_id": "gamerhq:lfg-card:share:" + "a" * 32 + ":123"},
                    guild=guild, channel=channel,
                    message=SimpleNamespace(id=902, guild=message_guild, channel=channel),
                    response=SimpleNamespace(is_done=lambda: False, defer=AsyncMock()),
                    followup=SimpleNamespace(send=AsyncMock()))
                cog = MagicMock(spec=EventManager)
                with patch.object(cards, "guild_lock", return_value=asyncio.Lock()), \
                     patch.object(cards, "resolve_control", return_value=identity), \
                     patch.object(cards, "project", return_value=projected), \
                     patch("cogs.event_manager.require_event_ready", AsyncMock()), \
                     patch("cogs.event_manager.call", AsyncMock(return_value={})):
                    await EventManager.on_interaction(cog, interaction)
                sent = interaction.followup.send.await_args
                # The member sees the specific reason (2026-12-22), never a link.
                self.assertRegex(sent.args[0], "no longer available|session has changed|link is unavailable")
                self.assertNotIn("https://", sent.args[0])
                self.assertNotIn("view", sent.kwargs)
                cog.member_action.assert_not_called()
                cog.finish.assert_not_called()

    def test_share_link_rejects_mismatched_message_channel(self):
        from cogs.event_manager import public_share_link
        guild = SimpleNamespace(id=1)
        channel = SimpleNamespace(id=2)
        with self.assertRaises(ValueError):
            public_share_link(guild, channel,
                SimpleNamespace(id=3, guild=guild, channel=SimpleNamespace(id=4)))


class OrganizerDiscoverabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_classification_explains_organizer_authority_without_granting_it(self):
        actor = SimpleNamespace(id=10, guild_permissions=discord.Permissions.none())
        interaction = SimpleNamespace(user=actor, guild=SimpleNamespace(id=1))
        event = {"id": "one", "ownerId": "10", "members": ["10"], "status": "active",
                 "config": {"name": "Raid", "visibility": "public", "kind": "once"}}
        member_view = EventActions(None, interaction, event, [], True)
        self.assertIn("Member Event", member_view.content())
        self.assertIn("only available for official events", member_view.content())
        self.assertNotIn("Organizer & Team", [item.label for item in member_view.children])
        official = {**event, "official": True, "canManageOfficial": True, "canReassignOfficial": False}
        organizer_view = EventActions(None, interaction, official, [], True)
        self.assertIn("Only an administrator or Event Manager", organizer_view.content())
        self.assertNotIn("Organizer & Team", [item.label for item in organizer_view.children])
        administrator = EventActions(None, interaction, {**official, "canReassignOfficial": True}, [], True)
        self.assertIn("Organizer & Team", [item.label for item in administrator.children])
        self.assertNotIn("Only a server administrator", administrator.content())
        ordinary = EventActions(None, interaction, official, [], False)
        self.assertNotIn("Only a server administrator", ordinary.content())
        self.assertNotIn("Organizer & Team", [item.label for item in ordinary.children])


class EventVoiceButtonTests(unittest.IsolatedAsyncioTestCase):
    async def test_persistent_voice_card_requires_identity_then_dispatches(self):
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))
        interaction = SimpleNamespace(guild=guild, channel=SimpleNamespace(id=100),
            message=SimpleNamespace(id=200, author=guild.me),
            data={"custom_id": "gamerhq:event:voice:" + "a" * 32},
            response=SimpleNamespace(is_done=lambda: False, defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()))
        cog = MagicMock(spec=EventManager)
        with patch("cogs.event_manager.event_channel_identity", return_value=None), \
             patch("cogs.event_manager.join_event_voice", AsyncMock()) as join:
            await EventManager.on_interaction(cog, interaction)
            join.assert_not_awaited()
        with patch("cogs.event_manager.event_channel_identity", return_value="raid") as identity, \
             patch("cogs.event_manager.join_event_voice", AsyncMock()) as join:
            await EventManager.on_interaction(cog, interaction)
            identity.assert_called_once_with(interaction.channel, guild_id=1, message_id=200,
                                             control_id=interaction.data["custom_id"])
            join.assert_awaited_once_with(interaction, "raid")
            cog.action.assert_not_awaited()

    async def test_voice_join_contract_and_link_only_after_verified_resource(self):
        from cogs.event_manager import join_event_voice
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.voice = 10, guild, False, None
        guild.fetch_member = AsyncMock(return_value=member)
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.guild = 300, guild
        guild.fetch_channel = AsyncMock(return_value=channel)
        interaction = SimpleNamespace(guild=guild, user=member, followup=SimpleNamespace(send=AsyncMock()))
        start = 2000000000
        detail = {"state": {"id": "raid", "status": "active", "revision": 2,
                    "config": {"voiceEnabled": True, "visibility": "private", "durationMinutes": 120},
                    "nextSession": {"startAt": start}},
                  "history": {"occurrences": [{"startAt": start, "status": "scheduled", "revision": 4}]}}
        joined = {"eventId": "raid", "startAt": start, "resourceKey": f"voice:raid:{start}",
                  "channelId": "300", "joinGraceUntil": start + 120}
        for verified in (False, True):
            with patch("cogs.event_manager.supports_event_voice", return_value=True), \
                 patch("cogs.event_manager.time.time", return_value=start - 60), \
                 patch("cogs.event_manager.require_event_ready", AsyncMock()), \
                 patch("cogs.event_manager.call", AsyncMock(side_effect=[detail, joined])) as api, \
                 patch("cogs.event_manager.event_voice_identity", return_value=verified):
                if not verified:
                    with self.assertRaises(PermissionError):
                        await join_event_voice(interaction, "raid")
                    interaction.followup.send.assert_not_awaited()
                else:
                    await join_event_voice(interaction, "raid")
                    sent = interaction.followup.send.await_args
                    self.assertTrue(sent.kwargs["ephemeral"])
                    self.assertEqual(sent.kwargs["view"].children[0].url, "https://discord.com/channels/1/300")
                api.assert_awaited_with(interaction, "voice-join", {"eventId": "raid", "startAt": start,
                    "eventRevision": 2, "occurrenceRevision": 4})
        member.move_to.assert_not_awaited()


class EventScopedVoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_voice_no_occurrence_and_verified_link(self):
        from cogs.event_manager import join_event_voice
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.voice = 10, guild, False, None
        guild.fetch_member = AsyncMock(return_value=member)
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.guild = 300, guild
        guild.fetch_channel = AsyncMock(return_value=channel)
        interaction = SimpleNamespace(guild=guild, user=member, followup=SimpleNamespace(send=AsyncMock()))
        detail = {"state": {"id": "raid", "status": "active", "revision": 2,
                    "config": {"voiceEnabled": True, "visibility": "private"},
                    "nextSession": None}, "history": {"occurrences": []}}
        joined = {"eventId": "raid", "resourceKey": "voice:raid", "channelId": "300",
                  "joinGraceUntil": 1120}
        for verified in (False, True):
            with patch("cogs.event_manager.supports_event_voice", return_value=True), \
                 patch("cogs.event_manager.supports_event_scoped_voice", return_value=True), \
                 patch("cogs.event_manager.time.time", return_value=1000), \
                 patch("cogs.event_manager.require_event_ready", AsyncMock()), \
                 patch("cogs.event_manager.call", AsyncMock(side_effect=[detail, joined])) as api, \
                 patch("cogs.event_manager.event_voice_identity", return_value=verified) as identity:
                if not verified:
                    with self.assertRaises(PermissionError):
                        await join_event_voice(interaction, "raid")
                    interaction.followup.send.assert_not_awaited()
                else:
                    await join_event_voice(interaction, "raid")
                    sent = interaction.followup.send.await_args
                    self.assertTrue(sent.kwargs["ephemeral"])
                    self.assertEqual(sent.kwargs["view"].children[0].url, "https://discord.com/channels/1/300")
                api.assert_awaited_with(interaction, "event-voice-join", {"eventId": "raid", "eventRevision": 2})
                identity.assert_called_once_with(channel, member, guild_id=1, key="voice:raid")

    async def test_event_voice_actual_health_gate_and_native_move(self):
        from cogs.event_manager import join_event_voice
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot = 10, guild, False
        member.move_to = AsyncMock()
        guild.fetch_member = AsyncMock(return_value=member)
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.guild = 300, guild
        source = MagicMock(spec=discord.VoiceChannel)
        source.id, source.guild = 301, guild
        rights = SimpleNamespace(move_members=True, connect=True)
        source.permissions_for.return_value = rights
        channel.permissions_for.return_value = rights
        guild.fetch_channel = AsyncMock(return_value=channel)
        detail = {"state": {"id": "raid", "status": "active", "revision": 2,
                    "config": {"voiceEnabled": True, "visibility": "private"}},
                  "history": {"occurrences": []}}
        joined = {"eventId": "raid", "resourceKey": "voice:raid", "channelId": "300",
                  "joinGraceUntil": 1120}

        def status(health, detail="", *, enabled=True, missing=()):
            return SimpleNamespace(installed=True, enabled=enabled, running=enabled,
                health=health, health_detail=detail, missing_capabilities=missing)

        degraded = status("degraded", "Host managed-resource synchronization requires attention.")
        ready = status("PASS")
        for label, reports, voice, move_error, admitted, moved, link in (
            ("transient recovered", [degraded, ready], source, None, True, True, False),
            ("still degraded", [degraded, degraded], source, None, False, False, False),
            ("disabled during retry", [degraded, status("DISABLED", enabled=False)], source, None, False, False, False),
            ("configuration", [status("degraded", "Host resource policy requires configuration.")], source, None, False, False, False),
            ("missing capability", [status("UNAVAILABLE", missing=("discord.resources.manage",))], source, None, False, False, False),
            ("already connected", [ready], channel, None, True, False, False),
            ("not connected", [ready], None, None, True, False, True),
            ("move failed", [ready], source, TimeoutError(), True, True, True),
        ):
            with self.subTest(case=label):
                member.voice = SimpleNamespace(channel=voice) if voice else None
                member.move_to.reset_mock()
                member.move_to.side_effect = move_error
                health = AsyncMock(side_effect=reports)
                interaction = SimpleNamespace(guild=guild, user=member,
                    client=SimpleNamespace(skill_runtime=SimpleNamespace(status=health)),
                    followup=SimpleNamespace(send=AsyncMock()))
                with patch("cogs.event_manager.supports_event_voice", return_value=True), \
                     patch("cogs.event_manager.supports_event_scoped_voice", return_value=True), \
                     patch("cogs.event_manager.time.time", return_value=1000), \
                     patch("cogs.event_manager.asyncio.sleep", AsyncMock()) as sleep, \
                     patch("cogs.event_manager.call", AsyncMock(side_effect=[detail, joined])) as api, \
                     patch("cogs.event_manager.event_voice_identity", return_value=True) as identity:
                    if not admitted:
                        message = {"still degraded": "synchronization is pending",
                                   "disabled during retry": "not running",
                                   "configuration": "Event voice is unavailable",
                                   "missing capability": "Event voice is unavailable"}[label]
                        with self.assertRaisesRegex(ValueError, message):
                            await join_event_voice(interaction, "raid")
                        self.assertEqual(api.await_count, 1)
                        identity.assert_not_called()
                        interaction.followup.send.assert_not_awaited()
                    else:
                        await join_event_voice(interaction, "raid")
                        api.assert_awaited_with(interaction, "event-voice-join",
                                               {"eventId": "raid", "eventRevision": 2})
                        identity.assert_called_once_with(channel, member, guild_id=1, key="voice:raid")
                        sent = interaction.followup.send.await_args
                        self.assertTrue(sent.kwargs["ephemeral"])
                        self.assertIn("<#300>", sent.args[0])
                        if link:
                            self.assertEqual(sent.kwargs["view"].children[0].label, "Join Voice")
                            self.assertEqual(sent.kwargs["view"].children[0].url, "https://discord.com/channels/1/300")
                        else:
                            self.assertNotIn("view", sent.kwargs)
                    self.assertEqual(member.move_to.await_count, int(moved))
                    self.assertEqual(health.await_count, len(reports))
                    self.assertEqual(sleep.await_count, len(reports) - 1)

    async def test_voice_join_health_retry_does_not_bypass_public_policy(self):
        from cogs.event_manager import require_event_ready
        degraded = SimpleNamespace(installed=True, enabled=True, running=True,
            health="DEGRADED", health_detail="Interrupted resource synchronization requires Host recovery verification.",
            missing_capabilities=())
        ready = SimpleNamespace(installed=True, enabled=True, running=True, health="PASS", missing_capabilities=())
        interaction = SimpleNamespace(guild=SimpleNamespace(id=1),
            client=SimpleNamespace(skill_runtime=SimpleNamespace(status=AsyncMock(side_effect=[degraded, ready]))))
        with patch("cogs.event_manager.asyncio.sleep", AsyncMock()), \
             patch("cogs.event_manager.db.get_setting", return_value='{"allowPublic": false}'):
            with self.assertRaisesRegex(ValueError, "Public events are not authorized"):
                await require_event_ready(interaction, public=True, voice_join=True)

    async def test_reminder_cycle_does_not_disable_voice(self):
        member = MagicMock(spec=discord.Member)
        member.id = 10
        fields = FIELDS + (ManagementField(key="remindersEnabled", label="Session reminders",
                                           type="boolean", config_path="remindersEnabled"),)
        interaction = SimpleNamespace(user=member, response=SimpleNamespace(edit_message=AsyncMock()))
        for initial in (False, True):
            editor = SkillEventEditor(10, fields, {"name": "Raid", "voiceEnabled": initial,
                "remindersEnabled": False, "voiceLeadMinutes": 15})
            self.assertEqual(editor.voice_lead.label, "Reminder off")
            for value in (5, 15, 30, 45, None):
                await editor.voice_lead.callback(interaction)
                self.assertIs(editor.draft["voiceEnabled"], initial)
                self.assertIs(editor.draft["remindersEnabled"], value is not None)
                if value is not None:
                    self.assertEqual(editor.draft["voiceLeadMinutes"], value)
            self.assertIn("Event voice:", editor.content())
