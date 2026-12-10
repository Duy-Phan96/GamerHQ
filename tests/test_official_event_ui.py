"""Official event UI uses the existing editor and actor-scoped contract."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cogs import event_manager, event_official
from cogs.event_editor import SkillEventEditor, SettingsView
from cogs.event_navigation import EventPicker


class OfficialEventUITests(unittest.IsolatedAsyncioTestCase):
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
