"""Rules gate and tutorial for new members (owner decision 2026-12-21)."""
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord
import test_onboarding as fixtures

from database import db
from services import newcomer_gate as gate


class NewcomerGateTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        db.set_setting(f'managed_category:{self.guild.id}:start-here', self.start.id)
        self.general = self.guild.add_channel('💬・general', self.community)
        self.hidden = self.guild.add_channel('mod-notes', self.staff)
        self.hidden.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)

    def member(self, mid, *, bot=False):
        member = MagicMock(spec=discord.Member)
        member.id, member.bot, member.guild, member.roles = mid, bot, self.guild, [self.guild.default_role]

        async def add_roles(*roles, **kwargs):
            for role in roles:
                member.roles.append(role); role.members.append(member)

        async def remove_roles(*roles, **kwargs):
            for role in roles:
                member.roles.remove(role); role.members.remove(member)
        member.add_roles = AsyncMock(side_effect=add_roles)
        member.remove_roles = AsyncMock(side_effect=remove_roles)
        return member

    def channel_named(self, name):
        return next(c for c in self.guild.text_channels if gate.alias(c.name) == name)

    async def test_disabled_gate_changes_nothing_on_join(self):
        member = self.member(50)
        self.assertFalse(await gate.on_join(member))
        member.add_roles.assert_not_awaited()

    async def test_enable_creates_roles_tutorial_and_hides_public_channels_only(self):
        self.assertIn('Preview', gate.preview_text(self.guild))
        result = await gate.enable(self.guild, 1)
        pending = gate.managed_role(self.guild, gate.PENDING_KEY)
        newcomer = gate.managed_role(self.guild, gate.NEWCOMER_KEY)
        tutorial = result['tutorial']
        self.assertTrue(gate.is_enabled(self.guild))
        self.assertEqual(pending.permissions, discord.Permissions.none())
        self.assertIs(tutorial.category, self.start)
        self.assertFalse(tutorial.overwrites_for(self.guild.default_role).view_channel)
        self.assertTrue(tutorial.overwrites_for(newcomer).view_channel)
        self.assertTrue(tutorial.overwrites_for(self.guild.mod).view_channel)
        self.assertFalse(self.general.overwrites_for(pending).view_channel)
        self.assertFalse(self.intro.overwrites_for(pending).view_channel)
        # Rules and welcome stay readable; already private channels are untouched.
        self.assertIsNone(self.channel_named('rules').overwrites_for(pending).view_channel)
        self.assertIsNone(self.old.overwrites_for(pending).view_channel)
        self.assertNotIn(pending, self.hidden.overwrites)
        panel = tutorial.messages[int(db.get_setting(gate.panel_key(self.guild)))]
        self.assertIn('Accept Rules', panel.content)
        self.assertTrue(panel.pinned)

        # Idempotent: a second run creates nothing new and changes no channel.
        roles, channels = len(self.guild.roles), len(self.guild.text_channels)
        again = await gate.enable(self.guild, 1)
        self.assertEqual(again['hidden'], 0)
        self.assertEqual((len(self.guild.roles), len(self.guild.text_channels)), (roles, channels))
        self.assertEqual(tutorial.sends, 1)

    async def test_join_accept_and_finish_journey(self):
        await gate.enable(self.guild, 1)
        pending = gate.managed_role(self.guild, gate.PENDING_KEY)
        newcomer = gate.managed_role(self.guild, gate.NEWCOMER_KEY)
        member, bot = self.member(51), self.member(52, bot=True)
        self.assertTrue(await gate.on_join(member))
        self.assertFalse(await gate.on_join(bot))
        self.assertIn(pending, member.roles)
        self.assertIn(newcomer, member.roles)
        self.assertTrue(await gate.accept(member))
        self.assertNotIn(pending, member.roles)
        self.assertIn(newcomer, member.roles)
        self.assertFalse(await gate.accept(member))
        self.assertTrue(await gate.finish(member))
        self.assertNotIn(newcomer, member.roles)
        self.assertFalse(await gate.finish(member))

    async def test_finish_without_accept_never_leaves_member_locked(self):
        await gate.enable(self.guild, 1)
        member = self.member(53)
        await gate.on_join(member)
        await gate.finish(member)
        self.assertEqual(member.roles, [self.guild.default_role])

    async def test_new_public_channel_is_hidden_while_gate_is_on(self):
        await gate.enable(self.guild, 1)
        pending = gate.managed_role(self.guild, gate.PENDING_KEY)
        new = self.guild.add_channel('new-chat', self.community)
        self.assertTrue(await gate.on_channel_create(new))
        self.assertFalse(new.overwrites_for(pending).view_channel)
        private = self.guild.add_channel('staff-only', self.staff)
        private.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        self.assertFalse(await gate.on_channel_create(private))

    async def test_disable_releases_everyone_and_stops_assigning(self):
        await gate.enable(self.guild, 1)
        member = self.member(54)
        await gate.on_join(member)
        self.assertEqual(await gate.disable(self.guild, 1), 2)
        self.assertEqual(member.roles, [self.guild.default_role])
        self.assertFalse(await gate.on_join(self.member(55)))
        self.assertIn('Off', gate.status_text(self.guild))

    async def test_existing_role_with_permissions_needs_manual_review(self):
        role = self.guild.role(700, manage_messages=True)
        role.name = gate.PENDING_NAME
        self.guild.roles.append(role)
        with self.assertRaises(gate.ServerMessageError):
            await gate.enable(self.guild, 1)
        self.assertFalse(gate.is_enabled(self.guild))


class NewcomerPanelTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp
    asyncSetUp = NewcomerGateTests.asyncSetUp
    member = NewcomerGateTests.member

    async def test_accept_button_opens_server_and_explains_next_steps(self):
        from types import SimpleNamespace
        from cogs.newcomer import NewcomerPanel
        await gate.enable(self.guild, 1)
        member = self.member(60)
        await gate.on_join(member)
        send = AsyncMock()
        interaction = SimpleNamespace(guild=self.guild, user=member, response=SimpleNamespace(send_message=send))
        panel = NewcomerPanel()
        accept = next(i for i in panel.children if getattr(i, 'custom_id', '') == gate.ACCEPT_ID)
        await accept.callback(interaction)
        self.assertNotIn(gate.managed_role(self.guild, gate.PENDING_KEY), member.roles)
        self.assertIn('Rules accepted', send.call_args.args[0])
        self.assertTrue(send.call_args.kwargs['ephemeral'])
