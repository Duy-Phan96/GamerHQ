import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import discord
import test_onboarding as fixtures
from database import db
from services import ticket_service as tickets
from services import community_structure_service as structure
from services.server_setup_service import repair_server
from cogs.tickets import (Tickets, TicketEntry, TicketActions, TicketModal, CloseConfirmation,
    TicketOverviewView, _overview_text, _ticket_detail)

class TicketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fixtures.OnboardingTests.setUp(self)
        self.guild.owner_id=99
        self.members={}
        self.guild.get_member=lambda uid:self.members.get(uid)
        self.a=self.member(10);self.b=self.member(11);self.mod=self.member(20,True);self.other_mod=self.member(21,True)
        async def fetch_members(*, limit):
            self.assertIsNone(limit)
            yield SimpleNamespace(id=self.guild.me.id, guild=self.guild, roles=[])
            for member in self.members.values():
                yield member
        self.guild.fetch_members = fetch_members
        await repair_server(self.guild,self.bot)

    def member(self,uid,staff=False):
        member=MagicMock(spec=discord.Member)
        member.id=uid;member.guild=self.guild;member.bot=False;member.display_name=f'User {uid}'
        member.roles=[self.guild.default_role]+([self.guild.mod] if staff else [])
        self.members[uid]=member
        return member

    async def create(self,member=None):
        return (await tickets.open_ticket(self.guild,member or self.a,'Voice issue','I cannot join my room.','Voice'))[0]

    def interaction(self,member,item):
        channel=self.guild.get_channel(item['channel_id'])
        result=SimpleNamespace(guild=self.guild,guild_id=self.guild.id,user=member,channel_id=channel.id,
            message=channel.messages[tickets.get(item['id'])['opening_message_id']],
            response=SimpleNamespace(defer=AsyncMock(),send_message=AsyncMock(),edit_message=AsyncMock(),is_done=lambda:True),
            followup=SimpleNamespace(send=AsyncMock()))
        return result

    async def test_setup_identity_read_only_and_private_category(self):
        before=[c.id for c in self.guild.channels]
        await repair_server(self.guild,self.bot)
        self.assertEqual(before,[c.id for c in self.guild.channels])
        entry=tickets.mapped(self.guild,'need-support')
        self.assertIs(entry.category,self.start)
        self.assertEqual(entry.sends,1)
        self.assertFalse(entry.overwrites_for(self.guild.default_role).send_messages)
        self.assertTrue(entry.overwrites_for(self.guild.default_role).view_channel)
        tickets.check_private(tickets.mapped(self.guild,'support-tickets',True))
        tickets.check_private(tickets.mapped(self.guild,'ticket-logs'))
        self.assertNotIn(self.a,tickets.mapped(self.guild,'ticket-logs').overwrites)

    async def test_two_users_isolated_staff_can_see_both(self):
        for owner,other in ((self.a,self.b),(self.b,self.a)):
            item=await self.create(owner);channel=self.guild.get_channel(item['channel_id'])
            tickets.check_private(channel,owner.id)
            self.assertIsNone(channel.overwrites_for(other).view_channel)
            self.assertFalse(channel.overwrites_for(self.guild.default_role).view_channel)
            self.assertTrue(channel.overwrites_for(self.guild.mod).view_channel)
            own=channel.overwrites_for(owner)
            self.assertTrue(own.view_channel and own.send_messages and own.attach_files and own.embed_links)
            self.assertFalse(own.manage_channels or own.manage_roles or own.manage_messages)
            self.assertFalse(own.create_public_threads or own.create_private_threads)
            self.assertEqual(channel.name,f'ticket-{item["id"]:04d}')
            self.assertTrue(channel.messages[item['opening_message_id']].pinned)

    async def test_missing_manage_messages_does_not_reserve_new_ticket(self):
        self.guild.me.guild_permissions = discord.Permissions.all()
        self.guild.me.guild_permissions.manage_messages = False
        with self.assertRaisesRegex(tickets.ServerMessageError, 'Manage Messages'):
            await self.create()
        self.assertEqual(tickets.list_tickets(self.guild.id), [])
        self.assertEqual(tickets.mapped(self.guild, 'support-tickets', True).text_channels, [])

    async def test_double_submit_and_configurable_limit(self):
        results=await asyncio.gather(*(tickets.open_ticket(self.guild,self.a,'Subject','Body') for _ in range(5)))
        self.assertEqual(sum(created for _,created in results),1)
        self.assertEqual(len(tickets.list_tickets(self.guild.id)),1)
        db.set_setting('ticket_open_limit:1',2)
        repeated=await tickets.open_ticket(self.guild,self.a,'Subject','Body')
        self.assertFalse(repeated[1])
        self.assertTrue((await tickets.open_ticket(self.guild,self.a,'Different','Body'))[1])
        self.assertFalse((await tickets.open_ticket(self.guild,self.a,'Third','Body'))[1])

    async def test_reciprocal_team_role_mapping_rejects_existing_holders_and_late_reward_intent(self):
        from services import team_recruitment_roles as roles, progression_team_role_guard as guard
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80034)
        self.guild.roles.append(role)
        self.a.roles.append(role)
        for kind in (roles.EVENT, roles.COMMENTATOR):
            with self.assertRaisesRegex(tickets.ServerMessageError, 'existing members'):
                await roles.preview_mapping(self.guild, self.mod, kind, role.id)
        self.a.roles.remove(role)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id)
        guard.reserve_reward_role(self.guild, role.id)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'Progression'):
            await roles.confirm_mapping(self.guild, self.mod, draft)
        self.assertIsNone(roles.mapping(self.guild, roles.EVENT))
        fresh = self.guild.role(80035)
        self.guild.roles.append(fresh)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, fresh.id)
        self.a.roles.append(fresh)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'existing members'):
            await roles.confirm_mapping(self.guild, self.mod, draft)
        self.a.roles.remove(fresh)
        await roles.confirm_mapping(self.guild, self.mod, draft)
        with self.assertRaisesRegex(ValueError, 'team roles'):
            guard.reserve_reward_role(self.guild, fresh.id)
        self.assertIsNone(db.get_setting(guard.history_key(self.guild.id, fresh.id)))

    async def test_reciprocal_config_checks_disabled_roles_and_unavailable_progression(self):
        from services import team_recruitment_roles as roles, progression_team_role_guard as guard
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80036)
        self.guild.roles.append(role)
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_guild_state(guild_id,skill_id,installed,configured,enabled,version,updated_at) VALUES(?,?,1,1,0,?,0)",
                         (self.guild.id, "progression", "0.2.0"))
        config = {"rewards":[{"enabled":False,"grants":[{"type":"channel_access","roleId":str(role.id)}]}]}
        runtime = SimpleNamespace(call_management=AsyncMock(return_value={"config":config}))
        with self.assertRaisesRegex(tickets.ServerMessageError, 'configured Progression'):
            await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id, runtime=runtime)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unavailable'):
            await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id)
        runtime.call_management.return_value = {"config":{"rewards":[]}}
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id, runtime=runtime)
        runtime.call_management.return_value = {"config":config}
        with self.assertRaisesRegex(tickets.ServerMessageError, 'configured Progression'):
            await roles.confirm_mapping(self.guild, self.mod, draft, runtime=runtime)
        runtime.call_management.return_value = {"config":{"rewards":[]}}
        await roles.confirm_mapping(self.guild, self.mod, draft, runtime=runtime)
        with self.assertRaisesRegex(ValueError, 'team roles'):
            guard.require_no_team_rewards(self.guild, config)
        self.assertEqual(roles.mapping(self.guild, roles.EVENT)["role_id"], role.id)
        from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
        from database import tenants
        host = SimpleNamespace(_require_scope=tenants.require_guild, _guild=lambda _: self.guild,
                               management=SimpleNamespace(call=AsyncMock()),
                               _configuration_mutation_contracts=lambda _: frozenset())
        with self.assertRaisesRegex(ValueError, 'team roles'):
            await GamerHQSkillRuntime.call_management(host, guild_id=self.guild.id,
                skill_id="progression", contract_id="progression.update-config.v1", payload={"config":config})
        host.management.call.assert_not_awaited()

    async def test_reciprocal_mapping_serializes_against_public_config_update(self):
        from services import team_recruitment_roles as roles
        from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
        from database import tenants
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80037)
        self.guild.roles.append(role)
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_guild_state(guild_id,skill_id,installed,configured,enabled,version,updated_at) VALUES(?,?,1,1,1,?,0)",
                         (self.guild.id, "progression", "0.2.0"))
        config = {"rewards":[]}
        entered, release = asyncio.Event(), asyncio.Event()

        async def route(*, guild_id, skill_id, contract_id, payload):
            if contract_id == "progression.update-config.v1":
                entered.set()
                await release.wait()
                config.update(payload["config"])
            return {"config":config}

        runtime = SimpleNamespace(_require_scope=tenants.require_guild, _guild=lambda _: self.guild,
                                  management=SimpleNamespace(call=route),
                                  _configuration_mutation_contracts=lambda _: frozenset())
        runtime.call_management = lambda **kwargs: GamerHQSkillRuntime.call_management(runtime, **kwargs)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id, runtime=runtime)
        reward = {"rewards":[{"enabled":True,"grants":[{"type":"role","roleId":role.id}]}]}
        write = asyncio.create_task(runtime.call_management(guild_id=self.guild.id,
            skill_id="progression", contract_id="progression.update-config.v1", payload={"config":reward}))
        await entered.wait()
        confirmation = asyncio.create_task(roles.confirm_mapping(self.guild, self.mod, draft, runtime=runtime))
        try:
            await asyncio.sleep(0)
            self.assertFalse(confirmation.done())
        finally:
            release.set()
        await write
        with self.assertRaisesRegex(tickets.ServerMessageError, 'configured Progression'):
            await confirmation
        self.assertIsNone(roles.mapping(self.guild, roles.EVENT))

    async def test_reciprocal_mapping_fails_closed_on_incomplete_member_inventory(self):
        from services import team_recruitment_roles as roles
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80038)
        self.guild.roles.append(role)

        async def incomplete(*, limit):
            yield self.a

        self.guild.fetch_members = incomplete
        with self.assertRaisesRegex(tickets.ServerMessageError, 'could not be verified'):
            await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id)
        self.assertIsNone(roles.mapping(self.guild, roles.EVENT))

    async def test_team_recruitment_opt_in_is_owner_only_and_role_specific(self):
        moderator = 'MODERATOR_APPLICATION'
        events = 'EVENT_MANAGER_APPLICATION'
        with self.assertRaisesRegex(ValueError, 'paused'):
            await tickets.open_team_application(self.guild, self.a, moderator, 'Help', 'Listen')
        with self.assertRaisesRegex(ValueError, 'owner'):
            tickets.set_recruitment(self.guild, self.mod, moderator, True, expected=False, confirmed=True)
        self.guild.owner_id = self.mod.id
        with self.assertRaisesRegex(ValueError, 'confirm'):
            tickets.set_recruitment(self.guild, self.mod, moderator, True, expected=False)
        tickets.set_recruitment(self.guild, self.mod, moderator, True, expected=False, confirmed=True)
        self.assertTrue(tickets.recruitment_enabled(self.guild, moderator))
        self.assertFalse(tickets.recruitment_enabled(self.guild, events))
        with self.assertRaisesRegex(ValueError, 'changed'):
            tickets.set_recruitment(self.guild, self.mod, moderator, False, expected=False, confirmed=True)
        with self.assertRaisesRegex(ValueError, 'paused'):
            await tickets.open_team_application(self.guild, self.a, events, 'Host', 'Co-op')
        with self.assertRaisesRegex(ValueError, 'both questions'):
            await tickets.open_team_application(self.guild, self.a, moderator, ' ', 'Help')
        self.assertEqual(tickets.list_tickets(self.guild.id), [])

    async def test_team_application_private_deduplication_and_independent_support(self):
        moderator = 'MODERATOR_APPLICATION'
        events = 'EVENT_MANAGER_APPLICATION'
        self.guild.owner_id = self.mod.id
        for kind in (moderator, events):
            tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        db.set_setting('ticket_open_limit:1', 5)
        results = await asyncio.gather(*(tickets.open_team_application(
            self.guild, self.a, moderator, f'Help {i}', 'Welcome and guide') for i in range(3)))
        self.assertEqual(sum(created for _, created in results), 1)
        item = results[0][0]
        self.assertTrue(all(row['id'] == item['id'] for row, _ in results))
        self.assertEqual(item['ticket_type'], moderator)
        channel = self.guild.get_channel(item['channel_id'])
        tickets.check_private(channel, self.a.id)
        self.assertIsNone(channel.overwrites_for(self.b).view_channel)
        self.assertFalse(channel.overwrites_for(self.guild.default_role).view_channel)
        opening = channel.messages[item['opening_message_id']]
        self.assertIn('Moderator Application', opening.content)
        self.assertIn('Welcome and guide', opening.content)
        self.assertIn('No role is granted', opening.content)
        event_item, created = await tickets.open_team_application(self.guild, self.a, events, 'Host', 'Co-op')
        self.assertTrue(created)
        self.assertNotEqual(item['id'], event_item['id'])
        support = await self.create(self.a)
        self.assertNotEqual(item['id'], support['id'])
        self.assertEqual(len(tickets.list_tickets(self.guild.id)), 3)
        tickets.set_recruitment(self.guild, self.mod, moderator, False, expected=True, confirmed=True)
        with self.assertRaisesRegex(ValueError, 'paused'):
            await tickets.open_team_application(self.guild, self.a, moderator, 'Again', 'Help')
        self.assertEqual(tickets.get(item['id'])['status'], 'OPEN')
        self.assertEqual(len(tickets.list_tickets(self.guild.id)), 3)

    async def test_new_application_pings_the_owner_once_without_answers(self):
        kind = 'STREAMER_APPLICATION'
        db.set_setting(tickets.recruitment_key(self.guild, kind), '1')
        logs = tickets.mapped(self.guild, 'ticket-logs')

        def pings(send):
            return [call.kwargs for call in send.await_args_list if '<@99>' in call.kwargs['content']]
        with patch.object(logs, 'send', AsyncMock(wraps=logs.send)) as send:
            await self.create(self.a)
            self.assertEqual(pings(send), [])
            for _ in range(2):  # The second one is refused as a duplicate and stays silent.
                item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Fun', 'twitch.tv/example')
            message, = pings(send)
            self.assertEqual([user.id for user in message['allowed_mentions'].users], [99])
            self.assertFalse(message['allowed_mentions'].everyone or message['allowed_mentions'].roles)
            self.assertIn(f"<#{item['channel_id']}>", message['content'])
            self.assertNotIn('twitch.tv', message['content'])
            self.guild.owner_id = self.mod.id
            await tickets.change(self.guild, self.mod, item['id'], 'close')
            self.assertEqual(len(pings(send)), 1)

    async def test_unfinished_application_chat_still_pings_the_owner(self):
        kind = 'STREAMER_APPLICATION'
        db.set_setting(tickets.recruitment_key(self.guild, kind), '1')
        logs = tickets.mapped(self.guild, 'ticket-logs')
        category = tickets.mapped(self.guild, 'support-tickets', True)
        with (patch.object(logs, 'send', AsyncMock()) as send,
              patch.object(category, 'create_text_channel', AsyncMock(side_effect=TimeoutError))):
            with self.assertRaises(TimeoutError):
                await tickets.open_team_application(self.guild, self.a, kind, 'Fun', 'twitch.tv/example')
        content = send.await_args.kwargs['content']
        self.assertIn('<@99>', content)
        self.assertIn('no chat', content)

    async def test_commentator_recruitment_and_dedicated_role(self):
        from services import team_recruitment_roles as roles, team_recruitment_decisions as decisions
        from services import team_recruitment_board as board
        from cogs.tickets import TeamRecruitmentBoard, TeamApplicationModal
        kind = roles.COMMENTATOR
        self.guild.owner_id = self.mod.id
        self.assertFalse(tickets.recruitment_enabled(self.guild, kind))
        with self.assertRaisesRegex(ValueError, 'paused'):
            await tickets.open_team_application(self.guild, self.a, kind, 'Cast events', 'Overwatch')
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        self.assertTrue(board.requested(self.guild))
        self.assertFalse(tickets.recruitment_enabled(self.guild, roles.EVENT))
        modal = TeamApplicationModal(self.guild.id, self.a.id, kind)
        self.assertEqual(modal.title, 'Commentator Application')
        self.assertEqual(modal.contribution.label, 'Which games would you like to cast?')
        self.assertIn('gamerhq:recruitment:commentator',
                      [item.custom_id for item in TeamRecruitmentBoard().children])
        results = await asyncio.gather(*(tickets.open_team_application(
            self.guild, self.a, kind, 'Cast events', 'Overwatch') for _ in range(3)))
        self.assertEqual(sum(created for _, created in results), 1)
        item = results[0][0]
        self.assertEqual(item['ticket_type'], kind)
        self.assertEqual(tickets.application_answers(item), ['Cast events', 'Overwatch'])
        channel = self.guild.get_channel(item['channel_id'])
        tickets.check_private(channel, self.a.id)
        self.assertIsNone(channel.overwrites_for(self.b).view_channel)

        unsafe = self.guild.role(80011, manage_messages=True)
        event_role = self.guild.role(80012)
        caster_role = self.guild.role(80013)
        self.guild.roles.extend([unsafe, event_role, caster_role])
        with self.assertRaises(tickets.ServerMessageError):
            await roles.preview_mapping(self.guild, self.mod, kind, unsafe.id)
        event_mapping = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, event_role.id)
        await roles.confirm_mapping(self.guild, self.mod, event_mapping)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'separate'):
            await roles.preview_mapping(self.guild, self.mod, kind, event_role.id)
        caster_mapping = await roles.preview_mapping(self.guild, self.mod, kind, caster_role.id)
        await roles.confirm_mapping(self.guild, self.mod, caster_mapping)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'separate'):
            await roles.preview_mapping(self.guild, self.mod, roles.EVENT, caster_role.id)

        async def grant(granted, **kwargs):
            self.a.roles.append(granted)
        self.a.add_roles.side_effect = grant
        draft = await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        result = await decisions.confirm(self.guild, self.mod, draft, confirmed=True)
        self.assertEqual(result, {'outcome': 'ACCEPTED', 'synced': True})
        self.assertIn(caster_role, self.a.roles)
        self.assertNotIn(event_role, self.a.roles)
        self.assertFalse(tickets.staff(self.a))
        self.assertEqual(roles.allowed_mask(kind), 0)
        self.a.add_roles.assert_awaited_once()

    async def test_team_application_rejects_stale_membership_and_other_guild_scope(self):
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        self.members.pop(self.a.id)
        with self.assertRaisesRegex(ValueError, 'current server members'):
            await tickets.open_team_application(self.guild, self.a, kind, 'Help', 'Welcome')
        from database import tenants
        with tenants._bind(tenants.GuildTenant(71, db.current_path())):
            with self.assertRaises(PermissionError):
                tickets.recruitment_enabled(self.guild, kind)
        self.assertEqual(tickets.list_tickets(self.guild.id), [])

    async def test_team_recruitment_controls_reject_foreign_actor_and_paused_position(self):
        from cogs.tickets import TeamRecruitmentBoard, TeamApplicationModal, RecruitmentConfirm
        from services import team_recruitment_board as board
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        interaction = SimpleNamespace(guild=self.guild, guild_id=self.guild.id, user=self.b,
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), send_modal=AsyncMock(),
                                     edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()))
        modal = TeamApplicationModal(self.guild.id, self.a.id, kind)
        self.assertTrue(modal.motivation.required and modal.contribution.required)
        # Discord rejects the whole form over these limits (Join as a Streamer, 2026-12-28).
        for position in tickets.TEAM_APPLICATIONS:
            form = TeamApplicationModal(self.guild.id, self.a.id, position)
            self.assertLessEqual(len(form.title), 45)
            for field in form.children:
                self.assertLessEqual(len(field.label), 45, position)
                self.assertLessEqual(len(field.placeholder or ''), 100, position)
        await modal.on_submit(interaction)
        interaction.followup.send.assert_awaited_once()
        self.assertIn('another member or server', interaction.followup.send.await_args.args[0])
        confirm = RecruitmentConfirm(self.guild.id, self.mod.id, kind, True, False)
        interaction.edit_original_response = AsyncMock()
        await confirm.confirm.callback(interaction)
        self.assertFalse(tickets.recruitment_enabled(self.guild, kind))
        interaction.response.edit_message.assert_not_awaited()
        interaction.user = self.mod
        await confirm.confirm.callback(interaction)
        self.assertTrue(tickets.recruitment_enabled(self.guild, kind))
        # Owner 2026-12-21: the click shows progress at once, then the result.
        self.assertIn('Saving', interaction.response.edit_message.await_args.kwargs['content'])
        self.assertIn('✅', interaction.edit_original_response.await_args.kwargs['content'])
        await confirm.confirm.callback(interaction)
        self.assertEqual(interaction.response.edit_message.await_count, 1)
        interaction.user = self.a
        interaction.message = None
        interaction.channel_id = 123
        with patch.object(board, 'source_binding', return_value={'version': 1}):
            await TeamRecruitmentBoard().open(interaction, kind)
            interaction.response.send_modal.assert_awaited_once()
            interaction.response.send_modal.reset_mock()
            tickets.set_recruitment(self.guild, self.mod, kind, False, expected=True, confirmed=True)
            await TeamRecruitmentBoard().open(interaction, kind)
            interaction.response.send_modal.assert_not_awaited()
        self.assertEqual(tickets.list_tickets(self.guild.id), [])

    async def test_optional_applications_board_uses_existing_registry_and_controls(self):
        from services import team_recruitment_board as board, managed_message_service as managed
        from services import server_operations as ops, server_templates as templates
        from cogs.tickets import TeamRecruitmentBoard
        self.assertFalse(board.requested(self.guild))
        self.assertNotIn(board.key(self.guild), managed.specs(self.guild))
        self.assertNotIn(board.mapping(self.guild), {r['key'] for r in ops.definitions(self.guild)})
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, 'MODERATOR_APPLICATION', True,
                                expected=False, confirmed=True)
        self.assertIn(board.mapping(self.guild), {r['key'] for r in ops.definitions(self.guild)})
        self.assertIn('applications', templates.GAMERHQ.entry_points)
        channel = self.guild.add_channel('applications', self.start)
        channel.overwrites[self.guild.default_role] = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False)
        db.set_setting(board.mapping(self.guild), channel.id)
        db.set_setting(f'managed_category:{self.guild.id}:start-here', self.start.id)
        self.assertEqual(board.destination(self.guild), channel)
        buttons = managed.serialize_view(TeamRecruitmentBoard())
        self.assertEqual({b['target'] for b in buttons}, set(board.ACTIONS))
        managed.validate(self.guild, board.key(self.guild), board.COPY, buttons)
        self.assertEqual(managed.render(buttons).to_components(), TeamRecruitmentBoard().to_components())
        # A board registered before Join as a Streamer gets the new defaults for Reset to Default.
        legacy = [b for b in buttons if b['target'] != 'APPLY_STREAMER']
        managed.store(dict(key=board.key(self.guild), guild_id=self.guild.id, channel_id=channel.id,
                           message_id=1, label='Applications', content='old', buttons=legacy,
                           default_content='old', default_buttons=legacy, customized=False, version=1,
                           content_hash=managed.digest('old'), pending=False))
        self.assertTrue(board.upgrade_defaults(self.guild))
        upgraded = managed.load(board.key(self.guild))
        self.assertEqual(upgraded['default_buttons'], buttons)
        self.assertEqual((upgraded['default_content'], upgraded['content'], upgraded['version']), (board.COPY, 'old', 2))
        self.assertFalse(board.upgrade_defaults(self.guild))
        with db.connect() as conn:
            conn.execute('DELETE FROM managed_message_content WHERE setting_key=?', (board.key(self.guild),))
        self.assertIsNone(await board.history_problem(self.guild, channel))
        original = await channel.send(content='Existing manual copy')
        original.author.id = self.a.id
        self.assertIn('unverified', await board.history_problem(self.guild, channel))
        self.assertFalse(original.deleted)
        with self.assertRaises(tickets.ServerMessageError):
            await board.binding(self.guild, original, channel.id, 'MODERATOR_APPLICATION')
        self.assertEqual(tickets.list_tickets(self.guild.id), [])
        tickets.set_recruitment(self.guild, self.mod, 'MODERATOR_APPLICATION', False,
                                expected=True, confirmed=True)
        self.assertTrue(board.requested(self.guild))  # Pausing does not retire the board.

    async def test_mapped_moderator_remains_assignable_after_board_setup_and_repair(self):
        from services import team_recruitment_roles as roles, team_recruitment_decisions as decisions
        from services import team_recruitment_board as board, server_operations as ops
        kind = roles.MOD
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80001, manage_messages=True)
        self.guild.roles.append(role)
        draft = await roles.preview_mapping(self.guild, self.mod, kind, role.id)
        await roles.confirm_mapping(self.guild, self.mod, draft, enabled=True, expected=False)
        row = next(r for r in ops.definitions(self.guild) if r['key'] == board.mapping(self.guild))
        channel = self.guild.add_channel('applications', self.start)
        db.set_setting(board.mapping(self.guild), channel.id)
        db.set_setting(f'managed_category:{self.guild.id}:start-here', self.start.id)
        channel.overwrites = ops.setup_policy(self.guild, row, self.start)
        initial = channel.overwrites_for(role)
        self.assertIsNone(initial.create_public_threads)
        self.assertIsNone(initial.create_private_threads)
        self.assertTrue(initial.send_messages)
        self.assertTrue(channel.overwrites_for(self.guild.mod).create_public_threads)
        self.assertTrue(channel.overwrites_for(self.guild.mod).create_private_threads)
        self.assertFalse(channel.overwrites_for(self.guild.default_role).create_public_threads)
        self.assertFalse(channel.overwrites_for(self.guild.default_role).create_private_threads)
        await roles.inspect_role(self.guild, kind, role.id)

        # Reproduce the legacy setup grants from the live RC21 failure.
        initial.create_public_threads = True
        initial.create_private_threads = True
        initial.attach_files = False
        channel.overwrites[role] = initial
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unexpected channel'):
            await roles.inspect_role(self.guild, kind, role.id)
        channel.overwrites = ops.rights(self.guild, row, channel)
        repaired = channel.overwrites_for(role)
        self.assertIsNone(repaired.create_public_threads)
        self.assertIsNone(repaired.create_private_threads)
        self.assertFalse(repaired.attach_files)
        self.assertTrue(repaired.manage_messages)
        self.assertTrue(channel.overwrites_for(self.guild.mod).create_private_threads)
        self.assertEqual(ops.rights(self.guild, row, channel), channel.overwrites)
        await roles.inspect_role(self.guild, kind, role.id)

        # Preserve a deliberate deny and reject unrelated grants, rather than
        # broadening the validator or accepting similarly named manual channels.
        repaired.create_private_threads = False
        channel.overwrites[role] = repaired
        channel.overwrites = ops.rights(self.guild, row, channel)
        self.assertFalse(channel.overwrites_for(role).create_private_threads)
        unrelated = self.guild.add_channel('manual-discussion', self.community)
        unrelated.overwrites[role] = discord.PermissionOverwrite(create_public_threads=True)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unexpected channel'):
            await roles.inspect_role(self.guild, kind, role.id)
        unrelated.overwrites.clear()
        unexpected = channel.overwrites_for(role)
        unexpected.manage_channels = True
        channel.overwrites[role] = unexpected
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unexpected channel'):
            await roles.inspect_role(self.guild, kind, role.id)
        unexpected.manage_channels = None
        channel.overwrites[role] = unexpected

        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Help', 'Welcome')
        async def grant(granted, **kwargs):
            self.a.roles.append(granted)
        self.a.add_roles.side_effect = grant
        decision = await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        result = await decisions.confirm(self.guild, self.mod, decision, confirmed=True)
        self.assertEqual(result, {'outcome': 'ACCEPTED', 'synced': True})
        self.assertIn(role, self.a.roles)
        self.a.add_roles.assert_awaited_once()

    async def test_team_application_decision_owner_confirmation_and_audit(self):
        from services import team_recruitment_decisions as decisions
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Help', 'Welcome')
        tid = item['id']
        self.other_mod.guild_permissions = discord.Permissions(manage_messages=True)
        with self.assertRaisesRegex(ValueError, 'administrator'):
            await decisions.review(self.guild, self.other_mod, tid, 'ACCEPTED')
        with self.assertRaisesRegex(ValueError, 'applicant'):
            await decisions.review(self.guild, self.b, tid, 'WITHDRAWN')
        from services import team_recruitment_roles as roles
        role = self.guild.role(80001, manage_messages=True)
        self.guild.roles.append(role)
        mapping = await roles.preview_mapping(self.guild, self.mod, kind, role.id)
        await roles.confirm_mapping(self.guild, self.mod, mapping)
        async def grant(granted, **kwargs):
            self.a.roles.append(granted)
        self.a.add_roles.side_effect = grant
        draft = await decisions.review(self.guild, self.mod, tid, 'ACCEPTED')
        self.assertIsNone(decisions.decision(self.guild.id, tid))
        with self.assertRaisesRegex(ValueError, 'confirm'):
            await decisions.confirm(self.guild, self.mod, draft)
        result = await decisions.confirm(self.guild, self.mod, draft, confirmed=True)
        self.assertEqual(result, {'outcome': 'ACCEPTED', 'synced': True})
        self.assertEqual(tickets.get(tid)['status'], 'OPEN')
        self.assertEqual(decisions.decision(self.guild.id, tid)['actor_id'], self.mod.id)
        self.a.add_roles.assert_awaited_once()
        self.assertIn(role, self.a.roles)
        channel = self.guild.get_channel(item['channel_id'])
        self.assertIn('Accepted — team role assigned.', channel.messages[item['opening_message_id']].content)
        with self.assertRaisesRegex(ValueError, 'already'):
            await decisions.confirm(self.guild, self.mod, draft, confirmed=True)
        with db.connect() as conn:
            count = conn.execute('SELECT count(*) FROM ticket_audit WHERE ticket_id=? AND action=?',
                                 (tid, decisions.ACTIONS['ACCEPTED'])).fetchone()[0]
        self.assertEqual(count, 1)
        await tickets.change(self.guild, self.a, tid, 'close')
        with self.assertRaisesRegex(ValueError, 'retention'):
            await tickets.review_delete(self.guild, self.mod, tid)
        self.assertEqual(decisions.decision(self.guild.id, tid)['outcome'], 'ACCEPTED')

    async def test_team_application_withdrawal_survives_private_delivery_failure(self):
        from services import team_recruitment_decisions as decisions
        kind = 'EVENT_MANAGER_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Host', 'Co-op')
        draft = await decisions.review(self.guild, self.a, item['id'], 'WITHDRAWN')
        with patch.object(tickets, 'publish', side_effect=TimeoutError):
            result = await decisions.confirm(self.guild, self.a, draft, confirmed=True)
        self.assertFalse(result['synced'])
        self.assertEqual(decisions.decision(self.guild.id, item['id'])['outcome'], 'WITHDRAWN')
        with self.assertRaisesRegex(ValueError, 'already'):
            await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        await tickets.recover(self.guild)
        channel = self.guild.get_channel(item['channel_id'])
        self.assertIn('Withdrawn by applicant.', channel.messages[item['opening_message_id']].content)

    async def test_team_application_decision_rejects_stale_preview_and_closed_ticket(self):
        from services import team_recruitment_decisions as decisions
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Help', 'Welcome')
        draft = await decisions.review(self.guild, self.mod, item['id'], 'DECLINED')
        await tickets.change(self.guild, self.mod, item['id'], 'take')
        with self.assertRaisesRegex(ValueError, 'changed'):
            await decisions.confirm(self.guild, self.mod, draft, confirmed=True)
        await tickets.change(self.guild, self.a, item['id'], 'close')
        with self.assertRaisesRegex(ValueError, 'closed'):
            await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        self.assertIsNone(decisions.decision(self.guild.id, item['id']))

    async def test_team_application_render_bounds_discord_message_length(self):
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, '*' * 250, '🎮' * 125)
        self.assertLessEqual(len(tickets.opening_text(item).encode('utf-16-le')) // 2, 2000)
        self.assertIn('Decision: Awaiting a decision.', tickets.opening_text(item))

    async def test_application_edit_and_decline_closure_after_delivery(self):
        from services import team_recruitment_decisions as decisions
        kind = 'MODERATOR_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Help', 'Welcome')
        tid = item['id']
        draft = await decisions.review_edit(self.guild, self.a, tid)
        with self.assertRaisesRegex(ValueError, 'applicant'):
            await decisions.review_edit(self.guild, self.b, tid)
        self.assertTrue(await decisions.edit(self.guild, self.a, draft, 'Help more', 'Guide members'))
        self.assertEqual(tickets.application_answers(tickets.get(tid)), ['Help more', 'Guide members'])
        self.assertEqual(tickets.get(tid)['opening_message_id'], item['opening_message_id'])
        with self.assertRaisesRegex(ValueError, 'changed'):
            await decisions.edit(self.guild, self.a, draft, 'Replay', 'Replay')
        self.other_mod.guild_permissions = discord.Permissions(administrator=True)
        decline = await decisions.review(self.guild, self.other_mod, tid, 'DECLINED')
        result = await decisions.confirm(self.guild, self.other_mod, decline,
                                         confirmed=True, note='Thanks for applying!')
        self.assertTrue(result['synced'])
        due = decisions.decline_record(tickets.get(tid))['due']
        self.assertIsNotNone(due)
        with self.assertRaisesRegex(ValueError, 'automatically'):
            await tickets.change(self.guild, self.a, tid, 'close')
        await decisions.close_due(self.guild, now=due-1)
        self.assertEqual(tickets.get(tid)['status'], 'OPEN')
        await decisions.close_due(self.guild, now=due)
        await decisions.close_due(self.guild, now=due+1)
        self.assertEqual(tickets.get(tid)['status'], 'CLOSED')
        channel = self.guild.get_channel(item['channel_id'])
        self.assertIn('Thanks for applying!', channel.messages[item['opening_message_id']].content)
        self.assertFalse(channel.overwrites_for(self.a).send_messages)

    async def test_team_acceptance_unknown_role_effect_never_replays(self):
        from services import team_recruitment_decisions as decisions, team_recruitment_roles as roles
        kind = 'EVENT_MANAGER_APPLICATION'
        self.guild.owner_id = self.mod.id
        tickets.set_recruitment(self.guild, self.mod, kind, True, expected=False, confirmed=True)
        item, _ = await tickets.open_team_application(self.guild, self.a, kind, 'Host', 'Co-op')
        unsafe = self.guild.role(80002, administrator=True)
        self.guild.roles.append(unsafe)
        with self.assertRaises(tickets.ServerMessageError):
            await roles.preview_mapping(self.guild, self.mod, kind, unsafe.id)
        role = self.guild.role(80003)
        self.guild.roles.append(role)
        mapping = await roles.preview_mapping(self.guild, self.mod, kind, role.id)
        await roles.confirm_mapping(self.guild, self.mod, mapping)
        self.a.add_roles.side_effect = TimeoutError
        draft = await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        with self.assertRaisesRegex(tickets.ServerMessageError, 'not verified'):
            await decisions.confirm(self.guild, self.mod, draft, confirmed=True)
        self.assertIsNone(decisions.decision(self.guild.id, item['id']))
        self.assertEqual(roles.effect(item)['state'], 'PENDING')
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unresolved'):
            await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        with self.assertRaisesRegex(ValueError, 'no longer'):
            await decisions.review_edit(self.guild, self.a, item['id'])
        self.a.roles.append(role)  # Later observed success, not a second API call.
        recovery = await decisions.review(self.guild, self.mod, item['id'], 'ACCEPTED')
        await decisions.confirm(self.guild, self.mod, recovery, confirmed=True)
        self.a.add_roles.assert_awaited_once()
        self.assertEqual(roles.effect(item)['state'], 'VERIFIED')
        self.assertEqual(decisions.decision(self.guild.id, item['id'])['outcome'], 'ACCEPTED')

    async def configure_event_request_role(self):
        from services import team_recruitment_roles as roles
        self.guild.owner_id = self.mod.id
        role = self.guild.role(80088)
        self.guild.roles.append(role)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, role.id)
        await roles.confirm_mapping(self.guild, self.mod, draft)
        manager = self.member(42)
        manager.roles.append(role)
        return role, manager

    async def request_event(self, member=None, **changes):
        request = dict(title='Friday ranked', game='Overwatch', schedule='Friday 19:00 Europe/Berlin',
                       rhythm='Weekly', description='Five-player ranked night', level=5)
        request.update(changes)
        return await tickets.open_event_request(self.guild, member or self.a, **request)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_is_typed_private_and_not_staff_access(self):
        from services import team_recruitment_roles as roles
        role, manager = await self.configure_event_request_role()
        self.assertFalse(tickets.staff(manager))
        db.set_setting(f'ticket_open_limit:{self.guild.id}', 5)
        results = await asyncio.gather(*(self.request_event(title=f'Event {i}') for i in range(4)))
        self.assertEqual(sum(created for _, created in results), 1)
        item = results[0][0]
        self.assertTrue(all(row['id'] == item['id'] for row, _ in results))
        self.assertEqual(item['ticket_type'], tickets.EVENT_REQUEST)
        channel = self.guild.get_channel(item['channel_id'])
        support = await self.create(self.a)
        support_channel = self.guild.get_channel(support['channel_id'])
        for private_channel in (support_channel, tickets.mapped(self.guild, 'support-tickets', True),
                                tickets.mapped(self.guild, 'ticket-logs')):
            self.assertIsNot(private_channel.overwrites_for(role).view_channel, True)
        tickets.check_private(channel, self.a.id)
        self.assertEqual(channel.overwrites_for(role), tickets.event_request_overwrite(item))
        self.assertFalse(channel.overwrites_for(self.guild.default_role).view_channel)
        self.assertIsNone(channel.overwrites_for(self.b).view_channel)
        message = channel.messages[item['opening_message_id']]
        self.assertIn('Member level: 5', message.content)
        self.assertIn('not an event yet', message.content)
        self.assertEqual([b.label for b in message.view.children],
                         ['Claim Request', 'Request Changes', 'Close Request', 'Create Event'])
        # The role inventory check still accepts the reviewed mapping after the
        # exact request grant, so accepting future applications is not broken.
        await roles.inspect_role(self.guild, roles.EVENT, role.id)
        for action in ('take', 'wait', 'close'):
            with self.assertRaises(ValueError):
                await tickets.change(self.guild, manager, support['id'], action)
        with self.assertRaises(ValueError):
            await tickets.change(self.guild, self.b, item['id'], 'take')
        taken = await tickets.change(self.guild, manager, item['id'], 'take')
        self.assertEqual(taken['assigned_staff_id'], manager.id)
        self.assertEqual((await tickets.change(self.guild, manager, item['id'], 'wait'))['status'],
                         'WAITING_FOR_USER')
        with self.assertRaises(ValueError):
            await tickets.review_staff_close(self.guild, manager, item['id'])
        manager.roles.remove(role)
        with self.assertRaises(ValueError):
            await tickets.change(self.guild, manager, item['id'], 'close')
        await tickets.recover(self.guild, manager.id)
        self.assertIsNone(tickets.get(item['id'])['assigned_staff_id'])
        self.assertEqual(channel.sends, 1)
        manager.roles.append(role)
        await tickets.change(self.guild, manager, item['id'], 'close')
        self.assertFalse(channel.overwrites_for(role).send_messages)
        self.assertTrue(channel.overwrites_for(role).view_channel)
        self.assertFalse(channel.overwrites_for(self.a).send_messages)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_rank_sets_how_many_events_a_member_may_host(self):
        from services import rank_perks
        await self.configure_event_request_role()
        with patch.object(rank_perks, 'event_limit', return_value=2):
            first, created = await self.request_event(kind='Tournament')
            self.assertTrue(created)
            data = tickets.event_request_data(first['description'])
            self.assertEqual((data['kind'], data['host']), ('Tournament', True))
            message = self.guild.get_channel(first['channel_id']).messages[first['opening_message_id']]
            self.assertIn('Tournament', message.content)
            with self.assertRaisesRegex(ValueError, 'at the same time'):
                await self.request_event(title='Second', hosted=1)
            second, created = await self.request_event(title='Second')
            self.assertTrue(created)
            self.assertNotEqual(first['id'], second['id'])
            with self.assertRaisesRegex(ValueError, 'at the same time'):
                await self.request_event(title='Third')
            # A confirmed request counts as the hosted event, not twice.
            db.set_setting(tickets.request_event_key(self.guild.id, first['id']), 'event-1')
            with self.assertRaisesRegex(ValueError, 'Running: 1, waiting for the event team: 1'):
                await self.request_event(title='Third', hosted=1)
        with self.assertRaisesRegex(ValueError, 'kind of event'):
            await self.request_event(self.b, kind='Riot')

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_get_featured_opens_a_private_chat_with_the_event_team(self):
        role, _ = await self.configure_event_request_role()
        ask = lambda choices=('clips', 'twitch'), note='Not on **Fridays** @everyone': tickets.open_feature_request(
            self.guild, self.a, choices, 'https://twitch.tv/x', note)
        with self.assertRaisesRegex(ValueError, 'Streamer role'):
            await ask()
        with patch.object(tickets, 'streamer_member', return_value=True):
            for broken in ((), ('clips', 'other')):
                with self.assertRaises(ValueError):
                    await ask(broken)
            event, _ = await self.request_event()  # Does not use up the featured request.
            item, created = await ask()
            self.assertTrue(created)
            self.assertNotEqual(item['id'], event['id'])
            self.assertEqual((await ask())[1], False)
        channel = self.guild.get_channel(item['channel_id'])
        self.assertEqual(channel.overwrites_for(role), tickets.event_request_overwrite(item))
        self.assertFalse(channel.overwrites_for(self.guild.default_role).view_channel)
        message = channel.messages[item['opening_message_id']]
        self.assertTrue(message.content.startswith('# Get Featured · #'))
        self.assertIn('show my stream on the GamerHQ Twitch', message.content)
        self.assertIn('post clips', message.content)
        self.assertNotIn('@everyone', message.content)
        self.assertEqual([b.label for b in message.view.children],
                         ['Claim Request', 'Request Changes', 'Close Request'])

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_grant_rejects_other_channels_and_remaps_safely(self):
        from services import team_recruitment_roles as roles
        role, manager = await self.configure_event_request_role()
        item, _ = await self.request_event()
        channel = self.guild.get_channel(item['channel_id'])
        support = await self.create(self.a)
        unrelated = self.guild.get_channel(support['channel_id'])
        unrelated.overwrites[role] = channel.overwrites_for(role)
        unrelated.topic = channel.topic  # A forged marker does not bind the ID/type.
        with self.assertRaises(tickets.ServerMessageError):
            tickets.check_private(unrelated, self.a.id)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'unrelated private area'):
            await roles.inspect_role(self.guild, roles.EVENT, role.id)
        unrelated.overwrites.pop(role)
        unrelated.topic = tickets.marker(self.guild.id, support['id'])
        wrong = channel.overwrites_for(role)
        wrong.manage_channels = True
        channel.overwrites[role] = wrong
        with self.assertRaises(tickets.ServerMessageError):
            tickets.check_private(channel, self.a.id)
        await tickets.publish(self.guild, item)
        replacement = self.guild.role(80089)
        self.guild.roles.append(replacement)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, replacement.id)
        await tickets.change(self.guild, manager, item['id'], 'take')
        closed, _ = await self.request_event(self.b)
        closed_channel = self.guild.get_channel(closed['channel_id'])
        await tickets.change(self.guild, self.b, closed['id'], 'close')
        before_support = dict(unrelated.overwrites)
        await roles.confirm_mapping(self.guild, self.mod, draft)
        self.assertEqual(roles.mapping(self.guild, roles.EVENT)['role_id'], replacement.id)
        self.assertIsNone(tickets.get(item['id'])['assigned_staff_id'])
        self.assertEqual(unrelated.overwrites, before_support)
        for saved, chat in ((item, channel), (closed, closed_channel)):
            self.assertIsNot(chat.overwrites_for(role).view_channel, True)
            self.assertEqual(chat.overwrites_for(replacement), tickets.event_request_overwrite(tickets.get(saved['id'])))
            self.assertEqual(tickets.get(saved['id'])['channel_id'], saved['channel_id'])
            self.assertEqual(tickets.get(saved['id'])['opening_message_id'], saved['opening_message_id'])
        self.assertFalse(closed_channel.overwrites_for(replacement).send_messages)
        with self.assertRaises(ValueError):
            await tickets.change(self.guild, manager, item['id'], 'take')
        manager.roles.append(replacement)
        self.assertEqual((await tickets.change(self.guild, manager, item['id'], 'take'))['assigned_staff_id'], manager.id)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_remap_fails_closed_when_revocation_not_observed(self):
        from services import team_recruitment_roles as roles
        role, _ = await self.configure_event_request_role()
        item, _ = await self.request_event()
        channel = self.guild.get_channel(item['channel_id'])
        replacement = self.guild.role(80089)
        self.guild.roles.append(replacement)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, replacement.id)
        with patch.object(channel, 'set_permissions', AsyncMock()) as revoke:
            with self.assertRaisesRegex(tickets.ServerMessageError, 'could not be revoked'):
                await roles.confirm_mapping(self.guild, self.mod, draft)
            revoke.assert_awaited_once()
        self.assertEqual(roles.mapping(self.guild, roles.EVENT)['role_id'], role.id)
        self.assertTrue(channel.overwrites_for(role).view_channel)
        self.assertIsNot(channel.overwrites_for(replacement).view_channel, True)
        await roles.confirm_mapping(self.guild, self.mod, draft)
        self.assertIsNot(channel.overwrites_for(role).view_channel, True)
        self.assertTrue(channel.overwrites_for(replacement).view_channel)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_remap_rejects_unresolved_reservation(self):
        from services import team_recruitment_roles as roles
        role, _ = await self.configure_event_request_role()
        item, _ = await self.request_event()
        channel = self.guild.get_channel(item['channel_id'])
        with db.connect() as conn:
            conn.execute('UPDATE support_tickets SET channel_id=NULL WHERE id=?', (item['id'],))
        replacement = self.guild.role(80089)
        self.guild.roles.append(replacement)
        draft = await roles.preview_mapping(self.guild, self.mod, roles.EVENT, replacement.id)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'Recover unresolved'):
            await roles.confirm_mapping(self.guild, self.mod, draft)
        self.assertEqual(roles.mapping(self.guild, roles.EVENT)['role_id'], role.id)
        self.assertIsNot(channel.overwrites_for(replacement).view_channel, True)

    async def test_role_position_change_reconciles_ticket_access(self):
        cog = Tickets(self.bot)
        before = SimpleNamespace(permissions=discord.Permissions.none(), position=1, guild=self.guild)
        after = SimpleNamespace(permissions=before.permissions, position=2, guild=self.guild)
        with patch.object(cog, 'reconcile', AsyncMock()) as reconcile:
            await cog.on_guild_role_update(before, after)
            reconcile.assert_awaited_once_with(self.guild)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_validation_limit_and_cross_guild(self):
        with self.assertRaisesRegex(tickets.ServerMessageError, 'configures'):
            await self.request_event()
        self.assertEqual(tickets.list_tickets(self.guild.id), [])
        role, manager = await self.configure_event_request_role()
        for values in (dict(title=' '), dict(game=''), dict(schedule=''), dict(rhythm=''), dict(description='')):
            with self.assertRaises(ValueError):
                await self.request_event(**values)
        other_guild = fixtures.FakeGuild()
        other_guild.id = 2
        with self.assertRaises(ValueError):
            await tickets.open_event_request(other_guild, self.a, 'Title', 'Game', 'Friday', 'Weekly', 'Fun')
        self.assertIsNone(tickets.event_request_role(other_guild))
        item, _ = await self.request_event(level=None, description='@everyone **fun**')
        channel = self.guild.get_channel(item['channel_id'])
        self.assertIn('Member level: unavailable', channel.messages[item['opening_message_id']].content)
        self.assertNotIn('@everyone', channel.messages[item['opening_message_id']].content)
        with self.assertRaises(ValueError):
            await tickets.change(other_guild, manager, item['id'], 'take')
        await tickets.change(self.guild, self.a, item['id'], 'close')
        with self.assertRaisesRegex(ValueError, 'one per day'):
            await self.request_event()

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_event_request_uncertain_create_recovery_keeps_single_channel(self):
        role, manager = await self.configure_event_request_role()
        category = tickets.mapped(self.guild, 'support-tickets', True)
        create = category.create_text_channel
        async def lost_response(*args, **kwargs):
            await create(*args, **kwargs)
            raise TimeoutError('synthetic lost create response')
        with patch.object(category, 'create_text_channel', side_effect=lost_response):
            with self.assertRaises(TimeoutError):
                await self.request_event()
        item, created = await self.request_event()
        self.assertFalse(created)
        self.assertIsNone(item['channel_id'])
        self.assertEqual(len(category.text_channels), 1)
        await tickets.recover(self.guild)
        recovered = tickets.get(item['id'])
        self.assertEqual(recovered['channel_id'], category.text_channels[0].id)
        self.assertEqual(len(category.text_channels), 1)
        tickets.check_private(category.text_channels[0], self.a.id)
        self.assertTrue(category.text_channels[0].overwrites_for(role).view_channel)

    async def test_validation_required_fields_and_feature(self):
        for subject,description,feature in [('', 'body','Bot'),('subject',' ','Bot'),('x'*101,'body','Bot'),('subject','x'*901,'Bot'),('subject','body','bad')]:
            with self.assertRaises(ValueError): await tickets.open_ticket(self.guild,self.a,subject,description,feature)
        self.assertEqual(tickets.list_tickets(self.guild.id),[])
        modal=TicketModal()
        self.assertTrue(modal.subject.required and modal.description.required)
        self.assertFalse(modal.feature.required)

    async def test_staff_assignment_status_and_authorization(self):
        item=await self.create()
        for actor,action in [(self.a,'take'),(self.b,'close'),(self.a,'wait')]:
            with self.assertRaises(ValueError): await tickets.change(self.guild,actor,item['id'],action)
        with self.assertRaises(ValueError): await tickets.change(self.guild,self.mod,item['id'],'wait')
        taken=await tickets.change(self.guild,self.mod,item['id'],'take')
        self.assertEqual((taken['status'],taken['assigned_staff_id']),('IN_PROGRESS',self.mod.id))
        await tickets.change(self.guild,self.mod,item['id'],'take')
        with self.assertRaises(ValueError): await tickets.change(self.guild,self.other_mod,item['id'],'take')
        self.assertEqual((await tickets.change(self.guild,self.mod,item['id'],'wait'))['status'],'WAITING_FOR_USER')
        self.assertEqual((await tickets.change(self.guild,self.mod,item['id'],'take'))['status'],'IN_PROGRESS')

    async def test_close_requires_confirmation_keeps_history_and_durable_lock(self):
        item=await self.create();interaction=self.interaction(self.a,item)
        await TicketActions().act(interaction,'close')
        self.assertEqual(tickets.get(item['id'])['status'],'OPEN')
        confirmation=interaction.followup.send.call_args.kwargs['view']
        self.assertIsInstance(confirmation,CloseConfirmation)
        await confirmation.confirm.callback(interaction)
        closed=tickets.get(item['id']);self.assertEqual(closed['status'],'CLOSED')
        self.assertIsNotNone(closed['closed_at'])
        channel=self.guild.get_channel(closed['channel_id'])
        self.assertTrue(channel.overwrites_for(self.a).view_channel)
        self.assertFalse(channel.overwrites_for(self.a).send_messages)
        self.assertEqual(channel.sends,1)
        await tickets.recover(self.guild)
        self.assertEqual(tickets.get(item['id'])['status'],'CLOSED')
        await tickets.change(self.guild,self.a,item['id'],'close')
        with self.assertRaises(ValueError): await tickets.change(self.guild,self.mod,item['id'],'take')
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ticket_audit WHERE action='close'").fetchone()[0],1)
        self.assertGreaterEqual(tickets.mapped(self.guild,'ticket-logs').sends,2)

    async def test_staff_can_close_and_cancel_does_not_close(self):
        item=await self.create();interaction=self.interaction(self.mod,item)
        confirmation=CloseConfirmation(self.mod.id,item['id'])
        await confirmation.cancel.callback(interaction)
        self.assertEqual(tickets.get(item['id'])['status'],'OPEN')
        await tickets.change(self.guild,self.mod,item['id'],'close')
        self.assertEqual(tickets.get(item['id'])['status'],'CLOSED')

    async def test_restart_registers_controls_and_recovers_same_message(self):
        item=await self.create();await tickets.change(self.guild,self.mod,item['id'],'take')
        bot=SimpleNamespace(add_view=MagicMock())
        await Tickets(bot).cog_load()
        views=[c.args[0] for c in bot.add_view.call_args_list]
        self.assertTrue(all(v.is_persistent() for v in views))
        self.assertEqual(len(views),5)
        db.set_setting(f'ticket_opening:1:{item["id"]}','')
        await tickets.recover(self.guild)
        restored=tickets.get(item['id'])
        self.assertEqual(restored['opening_message_id'],item['opening_message_id'])
        self.assertEqual(restored['assigned_staff_id'],self.mod.id)
        self.assertEqual(self.guild.get_channel(item['channel_id']).sends,1)

    async def test_creator_leaves_and_staff_role_revoked(self):
        item=await self.create();await tickets.change(self.guild,self.mod,item['id'],'take')
        self.members.pop(self.a.id);self.mod.roles=[self.guild.default_role]
        await tickets.recover(self.guild)
        updated=tickets.get(item['id'])
        self.assertEqual(updated['creator_left'],1);self.assertIsNone(updated['assigned_staff_id'])
        await tickets.change(self.guild,self.other_mod,item['id'],'take')
        await tickets.change(self.guild,self.other_mod,item['id'],'close')

    async def reserve_without_channel(self):
        category = tickets.mapped(self.guild, 'support-tickets', True)
        with patch.object(category, 'create_text_channel', side_effect=RuntimeError('Creation unavailable')):
            with self.assertRaises(RuntimeError):
                await self.create()
        return tickets.list_tickets(self.guild.id)[0], category

    async def test_reviewed_recovery_preserves_reservation_and_rejects_replay(self):
        item, category = await self.reserve_without_channel()
        self.guild.owner_id = self.mod.id
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            with self.assertRaisesRegex(ValueError, 'server owner'):
                await tickets.review_recovery(self.guild, self.other_mod, item['id'])
            review = await tickets.review_recovery(self.guild, self.mod, item['id'])
            self.assertEqual(review['mode'], 'create')
            self.assertEqual(category.text_channels, [])
            self.assertEqual(tickets.get(item['id']), item)
            restored = await tickets.confirm_recovery(self.guild, self.mod, review)
            self.assertEqual(restored['id'], item['id'])
            self.assertEqual(restored['description'], item['description'])
            self.assertEqual(restored['created_at'], item['created_at'])
            self.assertTrue(restored['opening_message_id'])
            self.assertEqual(len(category.text_channels), 1)
            tickets.check_private(category.text_channels[0], self.a.id)
            with self.assertRaises(ValueError):
                await tickets.confirm_recovery(self.guild, self.mod, review)
            self.assertEqual(len(category.text_channels), 1)

    async def test_recovery_uncertain_response_blocks_second_create_but_allows_marker_adoption(self):
        item, category = await self.reserve_without_channel()
        self.guild.owner_id = self.mod.id
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            review = await tickets.review_recovery(self.guild, self.mod, item['id'])
            with patch.object(category, 'create_text_channel', side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    await tickets.confirm_recovery(self.guild, self.mod, review)
            with self.assertRaisesRegex(ValueError, 'uncertain'):
                await tickets.review_recovery(self.guild, self.mod, item['id'])
            channel = await category.create_text_channel(f"ticket-{item['id']:04d}",
                topic=tickets.marker(self.guild.id, item['id']),
                overwrites=tickets.private(self.guild, creator=self.a, parent=category))
            review = await tickets.review_recovery(self.guild, self.mod, item['id'])
            self.assertEqual(review['mode'], 'reuse')
            restored = await tickets.confirm_recovery(self.guild, self.mod, review)
            self.assertEqual(restored['channel_id'], channel.id)
            self.assertEqual(len(category.text_channels), 1)

    async def test_recovery_rejects_unmarked_name_and_ambiguous_markers(self):
        item, category = await self.reserve_without_channel()
        self.guild.owner_id = self.mod.id
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            other = await category.create_text_channel(f"ticket-{item['id']:04d}")
            with self.assertRaisesRegex(ValueError, 'without a verified marker'):
                await tickets.review_recovery(self.guild, self.mod, item['id'])
            other.topic = tickets.marker(self.guild.id, item['id'])
            await category.create_text_channel('duplicate', topic=other.topic)
            with self.assertRaisesRegex(ValueError, 'Multiple ticket'):
                await tickets.review_recovery(self.guild, self.mod, item['id'])
            self.assertIsNone(tickets.get(item['id'])['channel_id'])

    async def test_staff_close_obsolete_reservation_preserves_checkpoint_and_releases_limit(self):
        item, category = await self.reserve_without_channel()
        key = tickets.recovery_checkpoint(self.guild.id, item['id'])
        db.set_setting(key, 'pending')
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            with self.assertRaises(ValueError):
                await tickets.review_staff_close(self.guild, self.a, item['id'])
            review = await tickets.review_staff_close(self.guild, self.mod, item['id'])
            self.assertEqual(review['mode'], 'close-record')
            self.assertEqual(tickets.get(item['id']), item)
            closed, synced = await tickets.confirm_staff_close(self.guild, self.mod, review)
            self.assertTrue(synced)
            self.assertEqual(closed['status'], 'CLOSED')
            self.assertEqual(closed['description'], item['description'])
            self.assertEqual(db.get_setting(key), 'pending')
            self.assertEqual(category.text_channels, [])
            self.assertEqual(tickets.active_overview(self.guild), [])
            with self.assertRaises(ValueError):
                await tickets.confirm_staff_close(self.guild, self.mod, review)
            new, created = await tickets.open_support_chat(self.guild, self.a)
            self.assertTrue(created)
            self.assertNotEqual(new['id'], item['id'])

    async def test_staff_close_revalidates_inventory_and_authorization(self):
        item, category = await self.reserve_without_channel()
        review = await tickets.review_staff_close(self.guild, self.mod, item['id'])
        self.mod.roles = [self.guild.default_role]
        with self.assertRaises(ValueError):
            await tickets.confirm_staff_close(self.guild, self.mod, review)
        self.mod.roles.append(self.guild.mod)
        await category.create_text_channel(f"ticket-{item['id']:04d}")
        with self.assertRaisesRegex(ValueError, 'ownership'):
            await tickets.confirm_staff_close(self.guild, self.mod, review)
        self.assertEqual(tickets.get(item['id'])['status'], 'OPEN')

    async def test_staff_close_bound_chat_preserves_history_and_locks_chat(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            review = await tickets.review_staff_close(self.guild, self.mod, item['id'])
            self.assertEqual(review['mode'], 'close-chat')
            closed, synced = await tickets.confirm_staff_close(self.guild, self.mod, review)
        self.assertTrue(synced)
        self.assertEqual(closed['status'], 'CLOSED')
        self.assertEqual(closed['channel_id'], item['channel_id'])
        self.assertFalse(channel.overwrites_for(self.a).send_messages)

    async def test_uncertain_create_recovers_topic_without_duplicate(self):
        category=tickets.mapped(self.guild,'support-tickets',True)
        real=category.create_text_channel
        async def uncertain(*args,**kwargs):
            await real(*args,**kwargs)
            raise RuntimeError('Response lost')
        with patch.object(category,'create_text_channel',side_effect=uncertain):
            with self.assertRaises(RuntimeError): await self.create()
        self.assertEqual(len(category.text_channels),1)
        self.assertFalse((await tickets.open_ticket(self.guild,self.a,'Retry','Retry'))[1])
        await tickets.recover(self.guild)
        item=tickets.list_tickets(self.guild.id)[0]
        self.assertIsNotNone(item['channel_id']);self.assertIsNotNone(item['opening_message_id'])
        self.assertEqual(len(category.text_channels),1)

    async def test_failed_close_publish_remains_closed_and_recovery_locks(self):
        item=await self.create()
        with patch.object(tickets,'publish',side_effect=tickets.ServerMessageError('Failed')):
            with self.assertRaises(tickets.ServerMessageError): await tickets.change(self.guild,self.a,item['id'],'close')
        self.assertEqual(tickets.get(item['id'])['status'],'CLOSED')
        await tickets.recover(self.guild)
        self.assertFalse(self.guild.get_channel(item['channel_id']).overwrites_for(self.a).send_messages)

    async def test_forged_message_does_not_control_ticket(self):
        item=await self.create();interaction=self.interaction(self.mod,item)
        interaction.message=SimpleNamespace(id=123)
        await TicketActions().act(interaction,'take')
        self.assertEqual(tickets.get(item['id'])['status'],'OPEN')

    async def test_staff_overview_tracks_open_assignment_waiting_and_close_read_only(self):
        third=self.member(12)
        open_item=await self.create(self.a)
        active_item=await self.create(self.b)
        waiting_item=await self.create(third)
        await tickets.change(self.guild,self.mod,active_item['id'],'take')
        await tickets.change(self.guild,self.other_mod,waiting_item['id'],'take')
        await tickets.change(self.guild,self.other_mod,waiting_item['id'],'wait')

        before=[dict(row) for row in tickets.list_tickets(self.guild.id)]
        rows=tickets.active_overview(self.guild)
        after=[dict(row) for row in tickets.list_tickets(self.guild.id)]
        self.assertEqual(before,after)

        by_id={row['id']:row for row in rows}
        self.assertEqual(by_id[open_item['id']]['status'],'OPEN')
        self.assertIsNone(by_id[open_item['id']]['assigned_staff_id'])
        self.assertEqual(by_id[active_item['id']]['status'],'IN_PROGRESS')
        self.assertEqual(by_id[active_item['id']]['assigned_staff_id'],self.mod.id)
        self.assertEqual(by_id[waiting_item['id']]['status'],'WAITING_FOR_USER')
        self.assertEqual(by_id[waiting_item['id']]['assigned_staff_id'],self.other_mod.id)

        overview=_overview_text(self.guild,rows)
        self.assertIn('Open / unassigned: **1**',overview)
        self.assertIn('In progress: **1**',overview)
        self.assertIn('Waiting: **1**',overview)
        self.assertNotIn('Voice issue',overview)
        self.assertNotIn('I cannot join my room.',overview)

        await tickets.change(self.guild,self.mod,active_item['id'],'close')
        refreshed=tickets.active_overview(self.guild)
        self.assertNotIn(active_item['id'],{row['id'] for row in refreshed})

    async def test_staff_overview_missing_channel_reports_unavailable_without_recreate(self):
        item=await self.create(self.a)
        channel=self.guild.get_channel(item['channel_id'])
        self.guild.channels.remove(channel)
        self.guild.text_channels.remove(channel)
        before=[c.id for c in self.guild.channels]

        rows=tickets.active_overview(self.guild)

        self.assertEqual(before,[c.id for c in self.guild.channels])
        row=next(row for row in rows if row['id']==item['id'])
        self.assertFalse(row['channel_ready'])
        self.assertIsNone(row['channel_id'])
        self.assertIn('Channel unavailable',_ticket_detail(self.guild,row))

    async def test_staff_overview_rechecks_current_staff_access(self):
        await self.create(self.a)
        view=TicketOverviewView(self.guild,self.mod.id)
        interaction=SimpleNamespace(
            guild=self.guild,
            user=self.mod,
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        self.mod.roles=[self.guild.default_role]
        self.assertFalse(await view.authorized(interaction))
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs['ephemeral'])

        normal=TicketOverviewView(self.guild,self.a.id)
        normal_interaction=SimpleNamespace(
            guild=self.guild,
            user=self.a,
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        self.assertFalse(await normal.authorized(normal_interaction))
        normal_interaction.response.send_message.assert_awaited_once()

    async def test_staff_overview_view_contains_selector_but_no_mutation_controls(self):
        await self.create(self.a)
        view=TicketOverviewView(self.guild,self.mod.id)
        labels=[getattr(child,'label',None) for child in view.children]
        custom_ids=[getattr(child,'custom_id',None) for child in view.children]
        self.assertIn('Refresh',labels)
        self.assertIn('Close',labels)
        self.assertTrue(any(isinstance(child,discord.ui.Select) for child in view.children))
        self.assertNotIn('Take Ticket',labels)
        self.assertNotIn('Close Ticket',labels)
        self.assertFalse(any(value in {'gamerhq:tickets:take','gamerhq:tickets:close'} for value in custom_ids))

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_closed_overview_preserves_chat_and_paginates(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        await tickets.change(self.guild, self.a, item['id'], 'close')
        self.assertEqual(tickets.active_overview(self.guild), [])
        await tickets.recover(self.guild)
        rows = tickets.closed_overview(self.guild)
        self.assertEqual([row['id'] for row in rows], [item['id']])
        self.assertEqual(rows[0]['channel_id'], channel.id)
        self.assertIsNotNone(rows[0]['closed_at'])
        self.assertFalse(channel.overwrites_for(self.a).send_messages)
        self.assertIn('View History', _ticket_detail(self.guild, rows[0]))
        expanded = [dict(rows[0], id=i) for i in range(1, 57)]
        with patch.object(tickets, 'closed_overview', return_value=expanded):
            view = TicketOverviewView(self.guild, self.mod.id, closed=True, page=2)
            self.assertIn('Page 3 of 3', view.content(self.guild))
            selector = next(c for c in view.children if isinstance(c, discord.ui.Select))
            self.assertEqual(len(selector.options), 6)
            self.assertTrue(view.next_page.disabled)
            self.assertFalse(view.previous.disabled)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_delete_closed_ticket_staff_only_and_rechecks_confirmation(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        channel.delete = AsyncMock()
        with self.assertRaises(ValueError):
            await tickets.review_delete(self.guild, self.mod, item['id'])
        await tickets.change(self.guild, self.a, item['id'], 'close')
        with self.assertRaises(ValueError):
            await tickets.review_delete(self.guild, self.a, item['id'])
        reviewed = await tickets.review_delete(self.guild, self.mod, item['id'])
        self.assertIsNotNone(tickets.get(item['id']))
        channel.delete.assert_not_awaited()
        with self.assertRaises(ValueError):
            await tickets.confirm_delete(self.guild, self.other_mod, reviewed)
        self.mod.roles = [self.guild.default_role]
        with self.assertRaises(ValueError):
            await tickets.confirm_delete(self.guild, self.mod, reviewed)
        channel.delete.assert_not_awaited()
        self.mod.roles = [self.guild.default_role, self.guild.mod]
        original_topic = channel.topic
        channel.topic = 'unrelated channel'
        with self.assertRaises(ValueError):
            await tickets.confirm_delete(self.guild, self.mod, reviewed)
        channel.delete.assert_not_awaited()
        channel.topic = original_topic
        # Fake both Discord inventory collections to model actual deletion.
        async def delete(**kwargs):
            self.guild.text_channels.remove(channel)
            if channel in self.guild.channels:
                self.guild.channels.remove(channel)
        channel.delete.side_effect = delete
        await tickets.confirm_delete(self.guild, self.mod, reviewed)
        channel.delete.assert_awaited_once()
        self.assertIsNone(tickets.get(item['id']))
        self.assertEqual(tickets.closed_overview(self.guild), [])
        await tickets.recover(self.guild)
        self.assertIsNone(tickets.get(item['id']))
        with self.assertRaises(ValueError):
            await tickets.confirm_delete(self.guild, self.mod, reviewed)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ticket_audit WHERE ticket_id=? AND action='permanently deleted'", (item['id'],)).fetchone()[0], 1)

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_uncertain_ticket_deletion_is_reviewable_and_never_recreates_chat(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        await tickets.change(self.guild, self.a, item['id'], 'close')
        reviewed = await tickets.review_delete(self.guild, self.mod, item['id'])
        async def uncertain(**kwargs):
            self.guild.text_channels.remove(channel)
            if channel in self.guild.channels:
                self.guild.channels.remove(channel)
            raise TimeoutError('synthetic lost response')
        channel.delete = AsyncMock(side_effect=uncertain)
        with self.assertRaises(TimeoutError):
            await tickets.confirm_delete(self.guild, self.mod, reviewed)
        self.assertIsNotNone(tickets.get(item['id']))
        await tickets.recover(self.guild)
        self.assertIsNone(self.guild.get_channel(channel.id))
        retry = await tickets.review_delete(self.guild, self.mod, item['id'])
        self.assertEqual(retry['mode'], 'finish-record')
        await tickets.confirm_delete(self.guild, self.mod, retry)
        self.assertIsNone(tickets.get(item['id']))
        channel.delete.assert_awaited_once()

    @patch.object(discord, 'TextChannel', fixtures.FakeChannel)
    async def test_pending_delete_keeps_access_reconciliation_for_surviving_chat(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        await tickets.change(self.guild, self.mod, item['id'], 'take')
        await tickets.change(self.guild, self.a, item['id'], 'close')
        reviewed = await tickets.review_delete(self.guild, self.mod, item['id'])
        channel.delete = AsyncMock(side_effect=TimeoutError('synthetic failed response'))
        with self.assertRaises(TimeoutError):
            await tickets.confirm_delete(self.guild, self.mod, reviewed)
        self.guild.mod.permissions = discord.Permissions.none()
        await tickets.recover(self.guild)
        self.assertIs(self.guild.get_channel(channel.id), channel)
        self.assertFalse(channel.overwrites_for(self.guild.mod).view_channel)
        self.assertFalse(channel.overwrites_for(self.a).send_messages)
        self.assertIsNone(tickets.get(item['id'])['assigned_staff_id'])
        self.assertEqual(db.get_setting(tickets.deletion_checkpoint(self.guild.id, item['id'])), str(channel.id))
        channel.delete.assert_awaited_once()

    async def test_guide_health_and_worst_case_message_size(self):
        from services.health_service import scan
        text=structure.guide_text(self.guild)
        self.assertIn('## 🆘 Need Support?',text);self.assertIn('## 🛍️ Deals & Shopping',text)
        self.assertLess(len(text)+200,2000)
        item=await self.create()
        item['subject']='@'*100;item['description']='*'*900
        self.assertLess(len(tickets.opening_text(item)),2000)
        findings=await scan(self.guild,messages=False)
        self.assertTrue(any(f.name=='Ticket System' and f.state=='PASS' for f in findings))
        channel=self.guild.get_channel(item['channel_id'])
        channel.overwrites[self.b]=discord.PermissionOverwrite(view_channel=True)
        findings=await scan(self.guild,messages=False)
        self.assertTrue(any(f.name=='Ticket System' and f.state=='MANUAL_REVIEW' for f in findings))

    async def test_staff_role_permission_revocation_locks_existing_history(self):
        item=await self.create()
        await tickets.change(self.guild,self.mod,item['id'],'take')
        self.guild.mod.permissions=discord.Permissions.none()
        await tickets.recover(self.guild)
        for channel in (tickets.mapped(self.guild,'support-tickets',True),tickets.mapped(self.guild,'ticket-logs'),self.guild.get_channel(item['channel_id'])):
            self.assertFalse(channel.overwrites_for(self.guild.mod).view_channel)
        self.assertIsNone(tickets.get(item['id'])['assigned_staff_id'])

    async def test_full_category_rejects_without_reserving_or_deleting(self):
        category=tickets.mapped(self.guild,'support-tickets',True)
        for number in range(50): self.guild.add_channel(f'retained-{number}',category)
        with self.assertRaises(tickets.ServerMessageError): await self.create()
        self.assertEqual(len(category.text_channels),50)
        self.assertEqual(tickets.list_tickets(self.guild.id),[])

    async def test_ticket_message_suppresses_mentions(self):
        item=await self.create()
        channel=self.guild.get_channel(item['channel_id'])
        message=channel.messages[item['opening_message_id']]
        with patch.object(message,'edit',wraps=message.edit) as edit:
            await tickets.publish(self.guild,item)
        mentions=edit.call_args.kwargs['allowed_mentions']
        self.assertFalse(mentions.everyone or mentions.roles or mentions.users)

    async def test_wrong_user_confirmation_and_wrong_guild_rejected(self):
        item=await self.create()
        interaction=self.interaction(self.b,item)
        confirm=CloseConfirmation(self.a.id,item['id'])
        await confirm.confirm.callback(interaction)
        self.assertEqual(tickets.get(item['id'])['status'],'OPEN')
        self.b.guild=SimpleNamespace(id=999)
        with self.assertRaises(ValueError): await tickets.change(self.guild,self.b,item['id'],'close')

    async def test_missing_channel_is_not_recreated_and_closed_stays_closed(self):
        item=await self.create()
        await tickets.change(self.guild,self.a,item['id'],'close')
        self.guild.text_channels.remove(self.guild.get_channel(item['channel_id']))
        before=[c.id for c in self.guild.channels]
        await tickets.recover(self.guild)
        self.assertEqual(before,[c.id for c in self.guild.channels])
        self.assertEqual(tickets.get(item['id'])['status'],'CLOSED')

    async def test_creation_response_used_before_gateway_cache_converges(self):
        category = tickets.mapped(self.guild, 'support-tickets', True)
        create = category.create_text_channel
        returned = []
        async def detached(*args, **kwargs):
            channel = await create(*args, **kwargs)
            returned.append(channel)
            self.guild.text_channels.remove(channel)
            return channel
        with patch.object(category, 'create_text_channel', side_effect=detached):
            item = await self.create()
        self.assertEqual(item['channel_id'], returned[0].id)
        self.assertIsNone(self.guild.get_channel(item['channel_id']))
        self.assertTrue(item['opening_message_id'])
        self.assertTrue(returned[0].messages[item['opening_message_id']].pinned)
        self.assertEqual(len(tickets.list_tickets(self.guild.id)), 1)

    async def test_stale_category_mapping_does_not_create_under_name_match(self):
        category = tickets.mapped(self.guild, 'support-tickets', True)
        db.set_setting(f'managed_category:{self.guild.id}:support-tickets', 999999)
        self.assertIn('binding', tickets.creation_problem(self.guild, category))
        with self.assertRaisesRegex(tickets.ServerMessageError, 'binding'):
            await self.create()
        self.assertEqual(tickets.list_tickets(self.guild.id), [])
        self.assertEqual(category.text_channels, [])

    async def test_cached_channel_with_wrong_marker_never_receives_ticket_publication(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        channel.topic = 'unrelated'
        before = channel.sends
        with self.assertRaisesRegex(tickets.ServerMessageError, 'ownership'):
            await tickets.publish(self.guild, item)
        self.assertEqual(channel.sends, before)

if __name__=='__main__': unittest.main()


class NonAdministratorTicketTests(unittest.IsolatedAsyncioTestCase):
    member = TicketTests.member
    create = TicketTests.create
    reserve_without_channel = TicketTests.reserve_without_channel

    async def asyncSetUp(self):
        await TicketTests.asyncSetUp(self)
        self.guild.me.guild_permissions.administrator = False

    async def test_non_admin_create_never_submits_manage_roles_overwrite(self):
        category = tickets.mapped(self.guild, 'support-tickets', True)
        original = category.create_text_channel

        async def create(name, **kwargs):
            self.assertTrue(all(value.manage_roles is None for value in kwargs['overwrites'].values()))
            return await original(name, **kwargs)

        with patch.object(category, 'create_text_channel', side_effect=create):
            item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        self.assertIsNone(channel.overwrites_for(self.a).manage_roles)
        self.assertFalse(channel.overwrites_for(self.guild.default_role).view_channel)
        self.assertTrue(channel.overwrites_for(self.a).view_channel)
        tickets.check_private(channel, self.a.id)
        self.assertTrue(item['opening_message_id'])

    async def test_elevated_non_admin_creator_blocked_before_reservation(self):
        self.guild.custom.permissions.manage_roles = True
        self.a.roles.append(self.guild.custom)
        with self.assertRaisesRegex(tickets.ServerMessageError, 'creator has Manage Roles'):
            await self.create()
        self.assertEqual(tickets.list_tickets(self.guild.id), [])

    async def test_new_manage_roles_grant_revokes_unprotected_creator_access(self):
        item = await self.create()
        channel = self.guild.get_channel(item['channel_id'])
        self.guild.custom.permissions.manage_roles = True
        self.a.roles.append(self.guild.custom)
        await tickets.publish(self.guild, item, channel=channel)
        self.assertFalse(channel.overwrites_for(self.a).view_channel)
        self.assertFalse(channel.overwrites_for(self.a).send_messages)

    async def test_definitive_recovery_rejection_allows_fresh_review(self):
        item, category = await self.reserve_without_channel()
        self.guild.owner_id = self.mod.id
        denied = discord.Forbidden(SimpleNamespace(status=403, reason='Forbidden'),
                                   {'code': 50013, 'message': 'Missing Permissions'})
        with patch.object(discord, 'TextChannel', fixtures.FakeChannel):
            review = await tickets.review_recovery(self.guild, self.mod, item['id'])
            with patch.object(category, 'create_text_channel', side_effect=denied):
                with self.assertRaises(discord.Forbidden):
                    await tickets.confirm_recovery(self.guild, self.mod, review)
            self.assertFalse(db.get_setting(tickets.recovery_checkpoint(self.guild.id, item['id'])))
            self.assertEqual((await tickets.review_recovery(self.guild, self.mod, item['id']))['mode'], 'create')
            self.assertEqual(category.text_channels, [])
