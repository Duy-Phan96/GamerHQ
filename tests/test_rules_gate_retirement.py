"""The dropped rules gate leaves nothing behind (owner 2026-12-23)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import test_onboarding as fixtures

from database import db
from services import rules_gate_retirement as retirement


class RulesGateRetirementTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    def leftovers(self):
        self.roles = {}
        for rid, (key, name) in enumerate(retirement.ROLES.items(), 700):
            role = self.guild.role(rid)
            role.name, role.permissions = name, discord.Permissions.none()
            role.delete = AsyncMock(side_effect=lambda role=role, **_: self.guild.roles.remove(role))
            self.guild.roles.append(role)
            self.roles[key] = role
            db.set_setting(f'managed_role:{self.guild.id}:{key}', role.id)
        self.channel = self.guild.add_channel('🎓・tutorial', self.start)
        db.set_setting(f'managed_channel:{self.guild.id}:tutorial', self.channel.id)
        db.set_setting(f'newcomer_gate:{self.guild.id}', '1')

    async def run_step(self):
        changed, failed = [], []
        await retirement.ensure(self.guild, changed, failed)
        return changed, failed

    async def test_nothing_to_do_without_leftovers(self):
        before = (list(self.guild.roles), list(self.guild.text_channels))
        self.assertEqual(retirement.pending(self.guild), [])
        self.assertEqual(await self.run_step(), ([], []))
        self.assertEqual((self.guild.roles, self.guild.text_channels), before)

    async def test_deletes_roles_and_tutorial_once(self):
        self.leftovers()
        await self.channel.send(content='panel')
        self.assertEqual(len(retirement.pending(self.guild)), 3)
        changed, failed = await self.run_step()
        self.assertEqual((len(changed), failed), (3, []))
        self.assertNotIn(self.channel, self.guild.text_channels)
        self.assertFalse(set(self.roles.values()) & set(self.guild.roles))
        self.assertEqual(db.get_setting(f'newcomer_gate:{self.guild.id}'), '')
        self.assertEqual(retirement.pending(self.guild), [])
        self.assertEqual(await self.run_step(), ([], []))

    async def test_role_with_permissions_and_channel_with_foreign_messages_stay(self):
        self.leftovers()
        self.roles['new-member'].permissions = discord.Permissions(manage_messages=True)
        message = await self.channel.send(content='hi')
        message.author = SimpleNamespace(id=4242)
        changed, failed = await self.run_step()
        self.assertEqual((len(changed), len(failed)), (1, 2))
        self.roles['new-member'].delete.assert_not_awaited()
        self.assertIn(self.channel, self.guild.text_channels)

    async def test_unstored_lookalikes_are_never_touched(self):
        self.leftovers()
        for key in retirement.ROLES:
            db.set_setting(f'managed_role:{self.guild.id}:{key}', '')
        db.set_setting(f'managed_channel:{self.guild.id}:tutorial', '')
        self.assertEqual(await self.run_step(), ([], []))

    async def test_discord_error_is_reported_and_retryable(self):
        self.leftovers()
        self.roles['rules-pending'].delete.side_effect = discord.Forbidden(
            SimpleNamespace(status=403, reason='no'), 'no')
        _, failed = await self.run_step()
        self.assertEqual(len(failed), 1)
        self.assertEqual(len(retirement.pending(self.guild)), 1)
