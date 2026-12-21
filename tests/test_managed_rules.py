"""Offline Rules lifecycle tests using the existing stateful Discord fakes."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db, tenants
from services import managed_message_service as managed, managed_content_batch as batch
from services import managed_rules as rules, server_operations as ops, server_templates as templates
from services import message_reconciliation as messages
from services.server_service import ServerMessageError
from tests import test_onboarding as fixtures


class ManagedRulesTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp
    add_message = fixtures.OnboardingTests.add_message

    async def asyncSetUp(self):
        managed._locks.clear()
        self.owner = SimpleNamespace(id=42, guild_permissions=discord.Permissions(administrator=True))
        self.admin = SimpleNamespace(id=43, guild_permissions=discord.Permissions(administrator=True))
        self.mod = SimpleNamespace(id=44, guild_permissions=discord.Permissions(manage_messages=True))
        self.guild.owner_id = self.owner.id
        self.guild.members = [self.owner, self.admin, self.mod]
        self.channel = next(c for c in self.guild.text_channels if c.name == 'rules')
        self.channel.overwrites[self.guild.default_role] = discord.PermissionOverwrite(send_messages=False)
        self.support = self.guild.add_channel('need-support', self.start)
        db.set_setting(rules.mapping(self.guild), self.channel.id)
        db.set_setting(f'managed_channel:{self.guild.id}:need-support', self.support.id)
        self.key = rules.key(self.guild)
        self.permissions = AsyncMock(return_value=None)
        permission_patch = patch.object(ops, 'public_message_issue', self.permissions)
        permission_patch.start()
        self.addCleanup(permission_patch.stop)

    async def preview(self):
        return await rules.preview(self.guild, self.owner, self.bot)

    async def confirm(self, draft):
        return await rules.confirm(self.guild, self.owner, draft, self.bot, confirmed=True)

    async def create(self):
        draft = await self.preview()
        self.assertEqual(draft['action'], 'CREATE', draft['row']['reason'])
        return await self.confirm(draft)

    async def test_creation_preview_registration_and_repeat_without_native_screening(self):
        self.guild.rules_channel_id = self.channel.id
        self.guild.fetch_onboarding = AsyncMock()
        self.guild.edit = AsyncMock()
        self.guild.edit_onboarding = AsyncMock()
        before = tuple(c.id for c in self.guild.channels)
        self.assertIn('rules', templates.GAMERHQ.entry_points)
        self.assertEqual(templates.entry_message_keys(self.guild, {'rules': self.channel.id})[self.key], 'rules')
        self.assertEqual(managed.specs(self.guild)[self.key], ('Rules', rules.mapping(self.guild), []))
        draft = await self.preview()
        self.assertEqual(draft['action'], 'CREATE', draft['row']['reason'])
        self.assertIn(self.support.mention, draft['row']['content'])
        self.assertEqual(self.channel.sends, 0)
        self.assertIsNone(managed.load(self.key))
        with self.assertRaises(ServerMessageError):
            await rules.confirm(self.guild, self.owner, draft, self.bot)
        message = await self.confirm(draft)
        state = managed.load(self.key)
        self.assertTrue(message.pinned)
        self.assertEqual(state['message_id'], message.id)
        self.assertEqual(db.get_setting(self.key), str(message.id))
        self.assertEqual(state['buttons'], [])
        self.assertFalse(state['pending'])
        self.assertEqual((await self.preview())['action'], 'REGISTERED')
        with self.assertRaises(ServerMessageError):
            await self.confirm(draft)
        self.assertEqual(self.channel.sends, 1)
        self.assertEqual(tuple(c.id for c in self.guild.channels), before)
        self.assertEqual(self.guild.rules_channel_id, self.channel.id)
        self.guild.fetch_onboarding.assert_not_awaited()
        self.guild.edit.assert_not_awaited()
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_admin_text_editor_and_guild_bound_json_round_trip(self):
        message = await self.create()
        draft = managed.load(self.key)
        draft['content'] = 'Owner-reviewed text'
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.mod, draft, confirmed=True)
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.admin, draft)
        button = dict(label='No', emoji='', type='LINK', target='https://example.com', enabled=True)
        with self.assertRaises(ServerMessageError):
            managed.validate(self.guild, self.key, draft['content'], [button])
        await managed.save(self.guild, self.admin, draft, confirmed=True)
        self.assertEqual(message.content, 'Owner-reviewed text')
        exported = await batch.export(self.guild, self.admin)
        exported['updates'] = [row for row in exported['updates'] if row['key'] == self.key]
        self.assertEqual(len(exported['updates']), 1)
        exported['updates'][0]['content'] = 'Reviewed imported text'
        drafts, report = await batch.preview_upload(self.guild, self.admin, batch.encode(exported))
        self.assertEqual(report[0]['status'], 'READY')
        self.assertEqual(message.content, 'Owner-reviewed text')
        with self.assertRaises(ServerMessageError):
            await batch.apply(self.guild, self.admin, drafts)
        self.assertEqual((await batch.apply(self.guild, self.admin, drafts, confirmed=True))[0]['status'], 'SAVED')
        self.assertEqual(message.content, 'Reviewed imported text')
        self.assertEqual(managed.load(self.key)['message_id'], message.id)
        self.assertTrue(message.pinned)
        self.assertEqual(self.channel.sends, 1)
        exported['guild'] = '999'
        with self.assertRaises(ServerMessageError):
            await batch.preview_upload(self.guild, self.admin, batch.encode(exported))

    async def test_existing_host_pin_registration_preserves_live_identity_and_custom_copy(self):
        custom = '# 📜 GamerHQ Rules\n\nOur existing custom policy.'
        original = self.add_message(self.channel, custom, pinned=True)
        draft = await self.preview()
        self.assertEqual(draft['action'], 'ADOPT', draft['row']['reason'])
        self.assertIsNone(managed.load(self.key))
        self.assertEqual((await self.confirm(draft)).id, original.id)
        state = managed.load(self.key)
        self.assertEqual(state['content'], custom)
        self.assertEqual(state['default_content'], custom)
        self.assertTrue(state['customized'])
        self.assertEqual(original.edits, 0)
        self.assertEqual(self.channel.sends, 0)
        self.assertEqual((await self.preview())['action'], 'REGISTERED')

    async def test_reset_to_default_offers_current_rules_for_adopted_board(self):
        # RC44 Production: the adopted 11.12. rules stored their own text as default,
        # so Reset to Default brought back the old seven rules.
        original = self.add_message(self.channel, '# 📜 GamerHQ Rules\n\nOld seven rules.', pinned=True)
        await self.confirm(await self.preview())
        self.assertTrue(rules.upgrade_defaults(self.guild))
        self.assertFalse(rules.upgrade_defaults(self.guild))
        state = managed.load(self.key)
        self.assertEqual(state['default_content'], rules.default_copy(self.guild))
        self.assertEqual(original.content, '# 📜 GamerHQ Rules\n\nOld seven rules.')
        await managed.save(self.guild, self.owner, state, reset=True, confirmed=True)
        self.assertEqual(original.content, rules.default_copy(self.guild))

    async def test_generic_reconcile_cannot_bypass_owner_review(self):
        pin = self.add_message(self.channel, rules.DEFAULT_COPY, pinned=True)
        for actor in (self.admin, self.owner):
            draft = await ops.preview(self.guild, actor, 'reconcile', self.bot, scope='messages')
            row = next(r for r in draft['rows'] if r['key'] == self.key)
            self.assertEqual(row['status'], 'SAFE_ADOPTION')
            done, skipped = await ops.apply(self.guild, actor, dict(draft, rows=[row]), self.bot,
                                            confirmed=True, choices={self.key: pin.id})
            if actor is self.admin:
                self.assertEqual(done, [])
                self.assertIsNone(managed.load(self.key))
                self.assertIsNone(db.get_setting(self.key))
            else:
                self.assertEqual(len(done), 1)
                self.assertEqual(managed.load(self.key)['message_id'], pin.id)
        self.assertEqual(pin.edits, 0)
        self.assertEqual(self.channel.sends, 0)

    async def test_concurrent_confirmations_publish_at_most_once(self):
        draft = await self.preview()
        results = await asyncio.gather(self.confirm(draft), self.confirm(draft), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, ServerMessageError) for r in results), 1)
        self.assertEqual(self.channel.sends, 1)
        self.assertEqual((await self.preview())['action'], 'REGISTERED')

    async def test_manual_migration_only_owner_can_confirm_and_old_pin_is_retained(self):
        original = self.add_message(self.channel, '# 📜 GamerHQ Rules\n\nManual policy', author=42, pinned=True)
        draft = await self.preview()
        self.assertEqual(draft['action'], 'MIGRATE', draft['row']['reason'])
        self.assertEqual(draft['row']['selected'].id, original.id)
        with self.assertRaises(ServerMessageError):
            await rules.preview(self.guild, self.admin, self.bot)
        with self.assertRaises(ServerMessageError):
            await rules.confirm(self.guild, self.admin, draft, self.bot, confirmed=True)
        message = await self.confirm(draft)
        self.assertNotEqual(message.id, original.id)
        self.assertEqual(message.content, original.content)
        self.assertTrue(message.pinned and original.pinned)
        self.assertFalse(original.deleted)
        self.assertEqual(original.edits, 0)
        self.assertEqual((await self.preview())['row']['other_ids'], [original.id])
        self.assertEqual(self.channel.sends, 1)
        with self.assertRaises(ServerMessageError):
            await messages.preview(self.guild, self.owner, self.key, bot=self.bot)
        self.assertFalse(original.deleted)

    async def test_ambiguity_permission_failure_and_incomplete_history_fail_closed(self):
        self.add_message(self.channel, rules.DEFAULT_COPY, author=42)
        self.add_message(self.channel, rules.DEFAULT_COPY, author=43)
        draft = await self.preview()
        self.assertEqual(draft['action'], 'REVIEW_REQUIRED')
        with self.assertRaises(ServerMessageError):
            await self.confirm(draft)
        self.channel.messages.clear()
        self.permissions.side_effect = lambda guild, channel, publish=False: 'Missing Pin Messages' if publish else None
        self.assertEqual((await self.preview())['action'], 'REVIEW_REQUIRED')
        self.permissions.side_effect = None
        for index in range(messages.SCAN_LIMIT + 1):
            self.add_message(self.channel, f'manual {index}', author=42)
        self.assertEqual((await self.preview())['action'], 'REVIEW_REQUIRED')
        self.assertEqual(self.channel.sends, 0)
        self.assertIsNone(managed.load(self.key))

    async def test_missing_support_reference_never_guesses_an_id(self):
        db.set_setting(f'managed_channel:{self.guild.id}:need-support', '99999999')
        draft = await self.preview()
        self.assertEqual(draft['action'], 'CREATE')
        self.assertEqual(draft['row']['content'], rules.DEFAULT_COPY)
        self.assertNotIn('<#', draft['row']['content'])

    async def test_stale_preview_and_rebound_destination_cannot_publish(self):
        draft = await self.preview()
        self.add_message(self.channel, 'A new unrelated notice', author=42)
        with self.assertRaises(ServerMessageError):
            await self.confirm(draft)
        self.assertEqual(self.channel.sends, 0)
        self.assertIsNone(managed.load(self.key))
        db.set_setting(rules.mapping(self.guild), self.support.id)
        self.assertEqual((await self.preview())['action'], 'REVIEW_REQUIRED')

    async def test_lost_send_response_resumes_same_message_and_never_resends(self):
        draft = await self.preview()
        send = self.channel.send

        async def lost(**kwargs):
            await send(**kwargs)
            raise TimeoutError('synthetic lost response')

        with patch.object(self.channel, 'send', side_effect=lost):
            with self.assertRaises(TimeoutError):
                await self.confirm(draft)
        pending = managed.load(self.key)
        self.assertTrue(pending['pending'])
        self.assertEqual(pending['message_id'], 0)
        draft = await self.preview()
        self.assertEqual(draft['action'], 'RESUME', draft['row']['reason'])
        message = await self.confirm(draft)
        self.assertTrue(message.pinned)
        self.assertEqual(self.channel.sends, 1)
        self.assertEqual((await self.preview())['action'], 'REGISTERED')

    async def test_unknown_send_without_positive_evidence_stays_on_hold(self):
        draft = await self.preview()
        with patch.object(self.channel, 'send', AsyncMock(side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                await self.confirm(draft)
        self.assertTrue(managed.load(self.key)['pending'])
        self.assertEqual((await self.preview())['action'], 'REVIEW_REQUIRED')
        self.assertEqual(self.channel.sends, 0)

    async def test_pin_failure_recovers_existing_message_not_another_send(self):
        draft = await self.preview()
        with patch.object(fixtures.FakeMessage, 'pin', AsyncMock(side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                await self.confirm(draft)
        state = managed.load(self.key)
        self.assertTrue(state['pending'])
        self.assertGreater(state['message_id'], 0)
        self.assertEqual(self.channel.sends, 1)
        retry = await self.preview()
        self.assertEqual(retry['action'], 'RESUME', retry['row']['reason'])
        self.assertEqual((await self.confirm(retry)).id, state['message_id'])
        self.assertEqual(self.channel.sends, 1)

    async def test_tenant_scope_and_foreign_preview_are_rejected(self):
        draft = await self.preview()
        foreign = fixtures.FakeGuild()
        foreign.id = 71
        foreign.owner_id = self.owner.id
        foreign.members = [self.owner]
        with self.assertRaises(ServerMessageError):
            await rules.confirm(foreign, self.owner, draft, self.bot, confirmed=True)
        with tenants._bind(tenants.GuildTenant(71, db.current_path())):
            with self.assertRaises(PermissionError):
                await rules.preview(self.guild, self.owner, self.bot)
        self.assertIsNone(managed.load(self.key))
        self.assertEqual(self.channel.sends, 0)

    async def test_portable_pack_never_replaces_customized_rules_without_review(self):
        pin = self.add_message(self.channel, '# 📜 GamerHQ Rules\n\nCustom rules', pinned=True)
        await self.confirm(await self.preview())
        raw = batch.encode({'schema': 1, 'scope': 'GamerHQ reference community',
                            'boards': [{'board': 'rules', 'title': 'Rules', 'content': 'Do not replace automatically'}]})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]['status'], 'CONFLICT')
        self.assertEqual(pin.edits, 0)
