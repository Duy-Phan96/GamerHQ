"""Events V2: the event team creates events; members and streamers suggest them."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from cogs import event_manager


def member(ident, *, guild, roles=(), admin=False, manage=False):
    return SimpleNamespace(id=ident, bot=False, guild=guild, roles=[SimpleNamespace(id=r) for r in roles],
                           guild_permissions=SimpleNamespace(administrator=admin, manage_guild=manage))


class EventCreationPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.guild = SimpleNamespace(id=4242, owner_id=1)
        for key in ('event_creation_policy:4242', 'team_recruitment_role:4242:EVENT_MANAGER_APPLICATION',
                    'managed_role:4242:streamer'):
            db.set_setting(key, '')
        db.set_setting('team_recruitment_role:4242:EVENT_MANAGER_APPLICATION', '{"role_id":700,"permissions":0}')
        db.set_setting('managed_role:4242:streamer', '800')

    def test_team_only_by_default(self):
        self.assertTrue(event_manager.can_create_events(member(1, guild=self.guild)))
        self.assertTrue(event_manager.can_create_events(member(2, guild=self.guild, admin=True)))
        self.assertTrue(event_manager.can_create_events(member(3, guild=self.guild, manage=True)))
        self.assertTrue(event_manager.can_create_events(member(4, guild=self.guild, roles=(700,))))
        self.assertFalse(event_manager.can_create_events(member(5, guild=self.guild)))
        # Streamers request their slot; the event team creates it.
        self.assertFalse(event_manager.can_create_events(member(6, guild=self.guild, roles=(800,))))

    def test_everyone_policy_restores_member_creation(self):
        db.set_setting('event_creation_policy:4242', 'everyone')
        self.assertTrue(event_manager.can_create_events(member(5, guild=self.guild)))
        db.set_setting('event_creation_policy:4242', 'bogus')
        self.assertFalse(event_manager.can_create_events(member(5, guild=self.guild)))

    def test_unmapped_event_manager_role_grants_nothing(self):
        db.set_setting('team_recruitment_role:4242:EVENT_MANAGER_APPLICATION', '')
        self.assertFalse(event_manager.can_create_events(member(4, guild=self.guild, roles=(700,))))

    def test_event_manager_manages_all_member_events(self):
        # Owner 2026-12-21: the event team manages other people's events too.
        event = {"ownerId": "9", "official": False}
        self.assertTrue(event_manager.can_manage(member(4, guild=self.guild, roles=(700,)), event))
        self.assertTrue(event_manager.can_manage(member(9, guild=self.guild), event))
        self.assertFalse(event_manager.can_manage(member(5, guild=self.guild), event))
        self.assertFalse(event_manager.can_manage(member(6, guild=self.guild, roles=(800,)), event))
        # Official events follow the skill's actor-scoped answer.
        official = {"ownerId": "9", "official": True}
        self.assertFalse(event_manager.can_manage(member(4, guild=self.guild, roles=(700,)), official))
        self.assertTrue(event_manager.can_manage(member(4, guild=self.guild, roles=(700,)),
                                                 {**official, "canManageOfficial": True}))
        db.set_setting('team_recruitment_role:4242:EVENT_MANAGER_APPLICATION', '')
        self.assertFalse(event_manager.can_manage(member(4, guild=self.guild, roles=(700,)), event))

    def interaction(self, user):
        interaction = MagicMock()
        interaction.guild, interaction.user = self.guild, user
        interaction.followup.send = AsyncMock()
        return interaction

    async def test_member_create_redirects_to_suggestion_without_skill_call(self):
        interaction = self.interaction(member(5, guild=self.guild))
        with patch.object(event_manager, 'call', AsyncMock()) as call:
            await event_manager.open_editor(interaction)
        call.assert_not_awaited()
        text = interaction.followup.send.call_args.args[0]
        self.assertIn('Suggest an Event', text)
        self.assertIsInstance(interaction.followup.send.call_args.kwargs['view'], event_manager.SuggestEventRedirect)

    async def test_streamer_create_redirects_to_slot_request(self):
        interaction = self.interaction(member(6, guild=self.guild, roles=(800,)))
        with patch.object(event_manager, 'call', AsyncMock()) as call:
            await event_manager.open_editor(interaction)
        call.assert_not_awaited()
        self.assertIn('Streamer Slot', interaction.followup.send.call_args.args[0])

    async def test_skill_create_is_refused_for_members(self):
        interaction = self.interaction(member(5, guild=self.guild))
        interaction.user = MagicMock(spec=discord.Member)
        interaction.user.id, interaction.user.guild, interaction.user.bot = 5, self.guild, False
        interaction.user.roles = []
        interaction.user.guild_permissions = SimpleNamespace(administrator=False, manage_guild=False)
        interaction.client.skill_runtime.registry.contains.return_value = True
        with self.assertRaises(PermissionError):
            await event_manager.call(interaction, 'create', {})

    async def test_redirect_button_is_actor_bound(self):
        view = event_manager.SuggestEventRedirect(5)
        other = MagicMock()
        other.user.id = 9
        other.response.send_message = AsyncMock()
        other.response.send_modal = AsyncMock()
        await view.suggest.callback(other)
        other.response.send_modal.assert_not_awaited()


def test_configure_dialog_separates_event_team_from_staff():
    from cogs.tickets import ROLE_SCOPE
    text = ROLE_SCOPE['EVENT_MANAGER_APPLICATION']
    assert 'manages all events' in text and 'Not Staff' in text
    assert 'counts as Staff' in ROLE_SCOPE['MODERATOR_APPLICATION']
