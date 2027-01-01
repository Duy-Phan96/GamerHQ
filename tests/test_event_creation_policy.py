"""Events V2: the event team creates events; members and streamers send a request."""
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
        patcher = patch('services.ticket_service.event_request_role', return_value=SimpleNamespace(id=700))
        patcher.start()
        self.addCleanup(patcher.stop)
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

    async def test_member_create_asks_for_the_kind_without_skill_call(self):
        interaction = self.interaction(member(5, guild=self.guild))
        with patch.object(event_manager, 'call', AsyncMock()) as call:
            await event_manager.open_editor(interaction)
        call.assert_not_awaited()
        text = interaction.followup.send.call_args.args[0]
        from cogs.tickets import EventKindView
        self.assertIn('Create an Event', text)
        self.assertIsInstance(interaction.followup.send.call_args.kwargs['view'], EventKindView)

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
        view = event_manager.StreamerSlotRedirect(5)
        other = MagicMock()
        other.user.id = 9
        other.response.send_message = AsyncMock()
        other.response.send_modal = AsyncMock()
        await view.request.callback(other)
        other.response.send_modal.assert_not_awaited()

    async def handoff(self, **changes):
        """Press Create Event in a request; returns the builder prefill and the private note."""
        from cogs import tickets as cog
        from services import ticket_service as tickets
        request = dict(game='Overwatch', schedule='Fridays 19:00 Europe/Berlin', rhythm='Weekly',
                       description='Ranked with viewers', level=5, streamer=True)
        request.update(changes)
        item = dict(id=31, ticket_type=tickets.EVENT_REQUEST, status='IN_PROGRESS', subject='Friday ranked',
                    creator_discord_id=5, description=tickets.event_request_payload(**request))
        interaction = self.interaction(member(4, guild=self.guild, roles=(700,)))
        interaction.response.defer = AsyncMock()
        with patch.object(cog, 'bound_ticket', return_value=item), patch.object(tickets, 'authorize'), \
                patch.object(event_manager, 'open_editor', AsyncMock()) as editor:
            await cog.TicketActions().create_event.callback(interaction)
        return editor.await_args.kwargs['prefill'], interaction.followup.send.await_args.args[0]

    async def test_streamer_slot_opens_public_weekly_and_keeps_the_time_private(self):
        prefill, note = await self.handoff()
        self.assertEqual((prefill['visibility'], prefill['weekdays']), ('public', [4]))
        self.assertEqual(prefill['description'], 'Ranked with viewers')
        self.assertIn('Fridays 19:00 Europe/Berlin', note)
        self.assertEqual((prefill['request_id'], prefill['host']), (31, 5))
        self.assertIn('<@5> becomes the host', note)

    async def test_member_request_keeps_the_builder_defaults(self):
        prefill, note = await self.handoff(streamer=False, rhythm='One-time')
        self.assertNotIn('visibility', prefill)
        self.assertNotIn('weekdays', prefill)
        self.assertNotIn('host', prefill)
        self.assertNotIn('becomes the host', note)

    async def test_a_host_by_rank_gets_a_public_event(self):
        prefill, _ = await self.handoff(streamer=False, rhythm='One-time', host=True)
        self.assertEqual((prefill['visibility'], prefill['host'], prefill['request_id']), ('public', 5, 31))

    def test_requested_weekdays_reads_english_and_german(self):
        from services.ticket_service import requested_weekdays
        self.assertEqual(requested_weekdays('Mon + Thursdays 20:00 CET'), [0, 3])
        self.assertEqual(requested_weekdays('samstags oder Sonntag, 18 Uhr'), [5, 6])
        self.assertEqual(requested_weekdays('monthly at sunset, any day'), [])


def test_configure_dialog_separates_event_team_from_staff():
    from cogs.tickets import ROLE_SCOPE
    text = ROLE_SCOPE['EVENT_MANAGER_APPLICATION']
    assert 'manages all events' in text and 'Not Staff' in text
    assert 'counts as Staff' in ROLE_SCOPE['MODERATOR_APPLICATION']
