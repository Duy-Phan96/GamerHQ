"""Offline editor acceptance tests over real persistence and stateful Discord fakes."""
import asyncio
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import test_onboarding as fixtures
from database import db
from services import managed_message_service as managed, support_service as support
from services import managed_content_batch as batch
from services.server_setup_service import repair_server
from services.server_service import ServerMessageError
from cogs import managed_messages as ui


def link(label='Public link', url='https://example.com/public'):
    return dict(label=label, emoji='🔗', type='LINK', target=url, enabled=True)


class ManagedMessageTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp
    add_message = fixtures.OnboardingTests.add_message

    async def asyncSetUp(self):
        managed._locks.clear()
        self.admin = SimpleNamespace(id=20, guild_permissions=discord.Permissions(administrator=True))
        self.owner = SimpleNamespace(id=90, guild_permissions=discord.Permissions())
        self.mod = SimpleNamespace(id=30, guild_permissions=discord.Permissions(manage_messages=True))
        self.member = SimpleNamespace(id=40, guild_permissions=discord.Permissions())
        self.guild.owner_id = self.owner.id
        self.members = {u.id: u for u in (self.admin, self.owner, self.mod, self.member)}
        self.guild.get_member = self.members.get
        # The real LFG refresh intentionally requires a Discord text channel.
        # Give this fixture the same type contract as the duplicate tests.
        class TextChannel(fixtures.FakeChannel):
            __class__ = discord.TextChannel
        lfg = next(c for c in self.guild.text_channels if c.name == 'looking-for-group')
        lfg.__class__ = TextChannel
        self.guild.add_channel('🎉・community-events', self.start)  # Existing channel, merged 2026-12-22.
        await repair_server(self.guild, self.bot)
        self.key = support.message_key(self.guild, 'household')

    def interaction(self, user=None):
        return SimpleNamespace(guild=self.guild, user=user or self.admin,
                               response=SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(),
                                                        send_modal=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    def draft(self, key=None):
        return managed.load(key or self.key)

    def message(self, state):
        return self.guild.get_channel(state['channel_id']).messages[state['message_id']]

    def portable_pack(self, *rows):
        return batch.encode({"schema": 1, "scope": "GamerHQ reference community", "boards": list(rows)})

    async def test_portable_pack_resolves_existing_board_and_mentions(self):
        before = self.draft()
        old_view = self.message(before).view
        raw = self.portable_pack({"board": "electricity", "title": "Ignored display label",
                                  "content": "Read {guide}."})
        guide = self.guild.get_channel(int(db.get_setting(f"managed_channel:{self.guild.id}:guide")))
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(report[0]["status"], "READY")
        self.assertEqual(drafts[0]["key"], self.key)
        self.assertEqual(drafts[0]["content"], f"Read {guide.mention}.")
        self.assertEqual(self.draft(), before)
        self.assertEqual((await batch.apply(self.guild, self.admin, drafts, confirmed=True))[0]["status"], "SAVED")
        after = self.draft()
        self.assertEqual(after["message_id"], before["message_id"])
        self.assertEqual(after["buttons"], before["buttons"])
        self.assertIs(self.message(after).view, old_view)
        self.assertEqual((await batch.preview_upload(self.guild, self.admin, raw))[1][0]["status"], "UNCHANGED")

    async def test_portable_pack_protects_customized_and_unreviewed_boards(self):
        state = self.draft()
        state["customized"] = True
        managed.store(state)
        raw = self.portable_pack({"board": "electricity", "title": "Electricity", "content": "New copy"},
                                 {"board": "suggestions-entry", "title": "Suggestions", "content": "New copy", "review": "Check buttons"},
                                 {"board": "unknown", "title": "Unknown", "content": "Do not adopt"})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(drafts, [])
        self.assertEqual([r["status"] for r in report], ["CONFLICT", "REVIEW_REQUIRED", "REVIEW_REQUIRED"])
        self.assertEqual(self.draft(), state)

    async def test_portable_pack_protects_enrolled_legacy_information_copy(self):
        from services import server_operations as operations
        from cogs.server import setting_key_for
        channel = next(c for c in self.guild.text_channels if c.name == "announcements")
        db.set_setting(f"managed_channel:{self.guild.id}:announcements", channel.id)
        key = setting_key_for(channel)
        default = managed.information_boards(self.guild)[key][3]
        pin = self.add_message(channel, "# 📢 GamerHQ Announcements\n\nModerator-specific introduction.", pinned=True)
        db.set_setting(key, pin.id)
        with patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            row = await operations.inspect_message(self.guild, key, channel, default, default,
                boards={key: (channel, default)})
            self.assertEqual(row["status"], "EXACT_MATCH")
            operations.persist(self.guild, row, pin)
        before = managed.load(key)
        self.assertFalse(before["customized"])
        self.assertEqual(before["content"], before["default_content"])
        raw = self.portable_pack({"board": "announcements", "title": "Announcements", "content": "Replacement copy"})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]["status"], "CONFLICT")
        self.assertEqual(managed.load(key), before)
        self.assertEqual(pin.edits, 0)

    async def test_portable_pack_rejects_skill_owned_channel_reference(self):
        guide = self.guild.get_channel(int(db.get_setting(f"managed_channel:{self.guild.id}:guide")))
        guide.topic = "skill-resource:example"
        raw = self.portable_pack({"board": "electricity", "title": "Electricity", "content": "See {guide}."})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]["status"], "REVIEW_REQUIRED")

    async def test_portable_pack_rechecks_mapping_at_confirmation(self):
        raw = self.portable_pack({"board": "electricity", "title": "Electricity", "content": "See {guide}."})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(report[0]["status"], "READY")
        before = self.draft()
        db.set_setting(f"managed_channel:{self.guild.id}:guide", "99999999")
        result = await batch.apply(self.guild, self.admin, drafts, confirmed=True)
        self.assertEqual(result[0]["status"], "SKIPPED")
        self.assertEqual(self.draft(), before)
        self.assertEqual((await batch.preview_upload(self.guild, self.admin, raw))[1][0]["status"], "REVIEW_REQUIRED")

    async def test_portable_pack_rejects_duplicate_rows_and_foreign_mentions(self):
        row = {"board": "electricity", "title": "Electricity", "content": "See <#123456789>."}
        raw = self.portable_pack(row)
        self.assertEqual((await batch.preview_upload(self.guild, self.admin, raw))[1][0]["status"], "REVIEW_REQUIRED")
        with self.assertRaises(ServerMessageError):
            await batch.preview_upload(self.guild, self.admin, self.portable_pack(row, row))
        with self.assertRaises(ServerMessageError):
            await batch.preview_upload(self.guild, self.mod, raw)

    async def test_scoped_introduction_preview_excludes_other_boards_and_requires_owner(self):
        from services import server_operations as operations
        channel = managed.public_events_board(self.guild)
        key = f"public_events_intro:{self.guild.id}"
        default = managed.public_events_copy(self.guild)
        boards = managed.canonical_boards(self.guild, self.bot)
        with patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            row = await operations.inspect_message(self.guild, key, channel, default, default, boards=boards)
            self.assertEqual(row["status"], "MISSING")
            other = dict(row, key=self.key)
            with patch.object(operations, "scan", AsyncMock(return_value=[row, other])) as scan:
                with self.assertRaises(ServerMessageError):
                    await operations.preview_introduction_setup(self.guild, self.admin, self.bot)
                draft, report = await operations.preview_introduction_setup(self.guild, self.owner, self.bot)
                self.assertEqual({r["key"] for r in draft["rows"]}, {key})
                self.assertEqual(scan.call_args.kwargs["message_keys"], set(operations.introduction_keys(self.guild)))
                self.assertEqual(report[0]["status"], "READY")
                self.assertEqual(channel.sends, 0)
                with self.assertRaises(ServerMessageError):
                    await operations.apply_introduction_setup(self.guild, self.owner, draft, self.bot)
                with self.assertRaises(ServerMessageError):
                    await operations.apply_introduction_setup(self.guild, self.admin, draft, self.bot, confirmed=True)
                done, skipped = await operations.apply_introduction_setup(self.guild, self.owner, draft, self.bot, confirmed=True)
                self.assertEqual(done, [row["label"]])
                self.assertEqual(skipped, [])
                self.assertEqual(channel.sends, 1)
                state = managed.load(key)
                self.assertTrue(self.message(state).pinned)
                self.assertEqual(self.message(state).content, default)
                # Revalidate a fresh real row on replay, rather than a stale mock.
                linked = await operations.inspect_message(self.guild, key, channel, default, default, boards=boards)
                scan.return_value = [linked]
                again, report = await operations.preview_introduction_setup(self.guild, self.owner, self.bot)
                self.assertEqual(again["rows"], [])
                self.assertEqual(report[0]["status"], "EXISTS")
                self.assertEqual(channel.sends, 1)

    async def test_voice_board_requires_exact_host_child_in_shared_voice_parent(self):
        from services import temp_voice_service as voice
        board = self.guild.add_channel("manage-voice", self.voice)
        db.set_setting(f"managed_channel:{self.guild.id}:manage-voice", board.id)
        generator = fixtures.FakeChannel(self.guild, "Create Voice", self.voice, 99999)
        db.set_setting(f"managed_category:{self.guild.id}:voice-channels", self.voice.id)
        db.set_setting(f"managed_channel:{self.guild.id}:create-voice", generator.id)
        db.set_setting(f"skill_resources:{self.guild.id}:event-manager",
                       batch.encode({"voiceCategoryId": str(self.voice.id)}).decode())
        with patch.object(voice, "global_generator", return_value=(generator, "")):
            self.assertEqual(managed.temporary_voice_board(self.guild), board)
            board.topic = "skill-resource:foreign"
            self.assertIsNone(managed.temporary_voice_board(self.guild))
            board.topic = None
            db.set_setting(f"skill_resources:{self.guild.id}:other-skill",
                           batch.encode({"voiceCategoryId": str(self.voice.id)}).decode())
            self.assertIsNone(managed.temporary_voice_board(self.guild))
            db.set_setting(f"skill_resources:{self.guild.id}:other-skill", "{}")
            db.set_setting(f"managed_channel:{self.guild.id}:create-voice", "")
            self.assertIsNone(managed.temporary_voice_board(self.guild))

    async def test_public_events_intro_is_separate_and_requires_reviewed_creation(self):
        from services import server_operations as operations
        channel = managed.public_events_board(self.guild)
        self.assertIsNotNone(channel)
        key = f"public_events_intro:{self.guild.id}"
        default = managed.public_events_copy(self.guild)
        boards = managed.canonical_boards(self.guild, self.bot)
        self.assertEqual(boards[key], (channel, default))
        self.assertEqual(managed.specs(self.guild)[key][2], [])
        self.assertIsNone(managed.load(key))
        with patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            empty = await operations.inspect_message(self.guild, key, channel, default, default, boards=boards)
            self.assertEqual(empty["status"], "MISSING")
            listing = self.add_message(channel, "Upcoming event: gaming night", pinned=False)
            row = await operations.inspect_message(self.guild, key, channel, default, default, boards=boards)
            self.assertEqual(row["status"], "AMBIGUOUS")
            self.assertEqual(row["safe"], [])
            self.assertEqual(channel.sends, 0)
            pin = self.add_message(channel, default, pinned=True)
            db.set_setting(key, pin.id)
            row = await operations.inspect_message(self.guild, key, channel, default, default, boards=boards)
            self.assertEqual(row["status"], "EXACT_MATCH")
            self.assertEqual(row["safe"], [pin.id])
            operations.persist(self.guild, row, pin)
        raw = self.portable_pack({"board": "public-events", "title": "Public Events", "content": "Updated guide."})
        drafts, report = await batch.preview_upload(self.guild, self.admin, raw)
        self.assertEqual(report[0]["status"], "READY")
        self.assertEqual((await batch.apply(self.guild, self.admin, drafts, confirmed=True))[0]["status"], "SAVED")
        self.assertEqual(managed.load(key)["message_id"], pin.id)
        self.assertTrue(pin.pinned)
        self.assertEqual(listing.edits, 0)
        self.assertFalse(listing.deleted)
        self.assertEqual(channel.sends, 0)

    async def test_public_events_intro_rejects_missing_private_or_skill_owned_mapping(self):
        channel = managed.public_events_board(self.guild)
        self.assertIsNotNone(channel)
        key = f"public_events_intro:{self.guild.id}"
        mapping = f"managed_channel:{self.guild.id}:public-events"
        db.set_setting(mapping, "")
        self.assertNotIn(key, managed.specs(self.guild))
        db.set_setting(mapping, channel.id)
        channel.topic = "skill-resource:event-listing"
        self.assertNotIn(key, managed.specs(self.guild))
        channel.topic = None
        channel.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        self.assertNotIn(key, managed.specs(self.guild))

    async def test_temporary_voice_intro_uses_manage_voice_and_persistent_control(self):
        from services import temp_voice_service as voice
        from services import server_operations as operations
        from cogs.voice_controls import VoiceManageEntry
        from services.community_structure_service import guide_text
        board = self.guild.add_channel("manage-voice", self.voice)
        db.set_setting(f"managed_channel:{self.guild.id}:manage-voice", board.id)
        key = f"temporary_voice_intro:{self.guild.id}"
        generator = fixtures.FakeChannel(self.guild, "Create Voice", self.voice, 99999)
        db.set_setting(f"managed_category:{self.guild.id}:voice-channels", self.voice.id)
        db.set_setting(f"managed_channel:{self.guild.id}:create-voice", generator.id)
        with patch.object(voice, "global_generator", return_value=(generator, "")):
            self.assertEqual(managed.temporary_voice_board(self.guild), board)
            self.assertIn(board.mention, guide_text(self.guild))
            self.assertEqual(managed.canonical_boards(self.guild, self.bot)[key], (board, managed.TEMP_VOICE_COPY))
            self.assertEqual(managed.specs(self.guild)[key][2], ["MANAGE_VOICE"])
            view = operations.message_view(self.guild, key)
            self.assertIsInstance(view, VoiceManageEntry)
            self.assertTrue(view.is_persistent())
            controls = managed.serialize_view(view)
            rendered = managed.render(controls)
            self.assertEqual(rendered.children[0].custom_id, "gamerhq:voice:manage")
            with patch("cogs.voice_controls.open_voice_panel", new_callable=AsyncMock) as open_panel:
                interaction = self.interaction()
                await rendered.children[0].callback(interaction)
                open_panel.assert_awaited_once_with(interaction)
            self.assertIsNone(managed.load(key))
        with patch.object(voice, "global_generator", return_value=(None, "missing")):
            self.assertNotIn(key, managed.specs(self.guild))

    async def test_apply_template_renews_voice_pin_but_keeps_a_customized_one(self):
        from services import temp_voice_service as voice
        from services.community_structure_service import pending_voice_board, refresh_voice_board
        board = self.guild.add_channel("manage-voice", self.voice)
        key = f"temporary_voice_intro:{self.guild.id}"
        generator = fixtures.FakeChannel(self.guild, "Create Voice", self.voice, 99999)
        for name, value in ((f"managed_channel:{self.guild.id}:manage-voice", board.id),
                            (f"managed_category:{self.guild.id}:voice-channels", self.voice.id),
                            (f"managed_channel:{self.guild.id}:create-voice", generator.id)):
            db.set_setting(name, value)
        with patch.object(voice, "global_generator", return_value=(generator, "")):
            changed, failed = [], []
            await refresh_voice_board(self.guild, changed, failed)
            self.assertEqual((changed, failed, db.get_setting(key)), ([], [], None))  # never posts a new pin
            with patch.object(managed, "TEMP_VOICE_COPY", "# 🔊 Temporary Voice\n\nOld text."):
                from cogs.voice_controls import VoiceManageEntry
                from services.community_structure_service import upsert_fixed_message
                message = await upsert_fixed_message(board, setting_key=key, content=managed.TEMP_VOICE_COPY,
                                                     pin=True, view=VoiceManageEntry())
            self.assertEqual(len(pending_voice_board(self.guild)), 1)  # keeps Apply Template available
            await refresh_voice_board(self.guild, changed, failed)
            self.assertEqual(failed, [])
            self.assertEqual(pending_voice_board(self.guild), [])
            self.assertEqual(changed, ["[VOICE] Temporary Voice text renewed"])
            self.assertEqual(db.get_setting(key), str(message.id))
            self.assertIn("**Make Private**", managed.load(key)["content"])
            await refresh_voice_board(self.guild, changed, failed)
            self.assertEqual(len(changed), 1)
            state = managed.load(key)
            own = "# 🔊 Temporary Voice\n\nOwner text."
            current = await board.fetch_message(message.id)
            current.content = own
            managed.store({**state, "content": own, "content_hash": managed.digest(own), "customized": True})
            self.assertEqual(pending_voice_board(self.guild), [])
            await refresh_voice_board(self.guild, changed, failed)
            self.assertEqual((len(changed), failed, managed.load(key)["content"]), (1, [], own))

    async def test_voice_manage_entry_uses_existing_authorization_and_private_panel(self):
        from cogs.voice_controls import VoiceManageEntry, VoicePanel
        from services import temp_voice_service as voice
        room = SimpleNamespace(id=12345, mention="<#12345>")
        interaction = self.interaction()
        interaction.user.voice = SimpleNamespace(channel=room)
        entry = VoiceManageEntry()
        with patch.object(db, "get_temp_voice", return_value={"host_id": self.admin.id, "game_id": 0}):
            with patch.object(voice, "resolve", side_effect=ValueError("Only owner or staff")) as resolve:
                await entry.children[0].callback(interaction)
                resolve.assert_called_once_with(self.guild, self.admin, room.id)
                interaction.response.send_message.assert_awaited_once_with("Only owner or staff", ephemeral=True)
            interaction.response.send_message.reset_mock()
            with patch.object(voice, "resolve", return_value=(room, {})):
                await entry.children[0].callback(interaction)
                self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
                self.assertIsInstance(interaction.response.send_message.call_args.kwargs["view"], VoicePanel)

    async def test_batch_export_preview_apply_and_replay(self):
        manifest = await batch.export(self.guild, self.admin)
        before = self.draft()
        other = self.draft(support.message_key(self.guild, 'amazon'))
        selected = next(row for row in manifest['updates'] if row['key'] == self.key)
        selected['content'] = '# Updated electricity board'
        manifest['updates'] = [selected]
        message = self.message(before)
        old_view = message.view
        old_sends = message.channel.sends
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual(report[0]['status'], 'READY')
        self.assertEqual(self.draft(), before)
        with self.assertRaises(ServerMessageError):
            await batch.apply(self.guild, self.admin, drafts)
        results = await batch.apply(self.guild, self.admin, drafts, confirmed=True)
        self.assertEqual(results[0]['status'], 'SAVED')
        after = self.draft()
        self.assertEqual(after['content'], selected['content'])
        self.assertEqual(after['buttons'], before['buttons'])
        self.assertEqual(after['message_id'], before['message_id'])
        self.assertIs(message.view, old_view)
        self.assertTrue(message.pinned)
        self.assertEqual(message.channel.sends, old_sends)
        self.assertEqual(self.draft(other['key']), other)
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]['status'], 'UNCHANGED')
        self.assertEqual(self.draft(), after)
        with db.connect() as conn:
            audit = dict(conn.execute("SELECT * FROM managed_message_audit WHERE action='content-update'").fetchone())
        self.assertEqual((audit['content_changed'], audit['buttons_changed']), (1, 0))

    async def test_unchanged_export_upload_sends_report_without_webhook_view(self):
        manifest = await batch.export(self.guild, self.admin)
        before = managed.records(self.guild)
        raw = batch.encode(manifest)
        interaction = self.interaction()
        attachment = SimpleNamespace(size=len(raw), read=AsyncMock(return_value=raw))

        async def send(content, **kwargs):
            # Real discord.py Webhook.send rejects explicit view=None.
            self.assertNotIn("view", kwargs)
            self.assertTrue(kwargs["ephemeral"])
            self.assertIn(f"{len(manifest['updates'])} unchanged", content)
            self.assertIn("0 ready", content)
            self.assertEqual(kwargs["file"].filename, "content-update-preview.json")
            import json
            report = json.load(kwargs["file"].fp)
            self.assertEqual(len(report), len(manifest["updates"]))
            self.assertTrue(all(row["status"] == "UNCHANGED" for row in report))

        interaction.followup.send.side_effect = send
        await ui.open_batch(interaction, attachment)
        interaction.followup.send.assert_awaited_once()
        self.assertEqual(managed.records(self.guild), before)

    async def test_changed_export_upload_keeps_confirm_view(self):
        manifest = await batch.export(self.guild, self.admin)
        row = next(r for r in manifest["updates"] if r["key"] == self.key)
        row["content"] = "# Updated board"
        manifest["updates"] = [row]
        raw = batch.encode(manifest)
        before = self.draft()
        interaction = self.interaction()
        await ui.open_batch(interaction, SimpleNamespace(size=len(raw), read=AsyncMock(return_value=raw)))
        interaction.followup.send.assert_awaited_once()
        args = interaction.followup.send.call_args
        self.assertIn("1 ready", args.args[0])
        self.assertIsInstance(args.kwargs["view"], ui.ConfirmContentBatch)
        self.assertEqual(self.draft(), before)

    async def test_review_only_pack_upload_omits_webhook_view(self):
        raw = self.portable_pack({"board": "unknown", "title": "Unknown", "content": "Do not adopt"})
        before = managed.records(self.guild)
        interaction = self.interaction()
        await ui.open_batch(interaction, SimpleNamespace(size=len(raw), read=AsyncMock(return_value=raw)))
        interaction.followup.send.assert_awaited_once()
        args = interaction.followup.send.call_args
        self.assertIn("1 need review", args.args[0])
        self.assertNotIn("view", args.kwargs)
        self.assertEqual(managed.records(self.guild), before)

    async def test_exact_legacy_notification_control_repair(self):
        from services import server_operations as operations
        key = managed.legacy_notification_key(self.guild)
        state = self.draft(key)
        message = self.message(state)
        old_buttons = copy.deepcopy(state["buttons"])
        slot = next(b for b in old_buttons if b["target"] == "ROLE_public-events")
        slot.update(target="ROLE_stream-updates", label="Stream Updates", emoji="🎥")
        state["buttons"] = copy.deepcopy(old_buttons)
        state["default_buttons"] = copy.deepcopy(old_buttons)
        managed.store(state)
        legacy = discord.ui.View(timeout=None)
        for b in old_buttons:
            cid = ("gamerhq:preference:base:stream-updates" if b["target"] == "ROLE_stream-updates"
                   else managed.ACTIONS[b["target"]][1])
            legacy.add_item(discord.ui.Button(label=b["label"], emoji=b["emoji"] or None, custom_id=cid))
        message.view = legacy
        message.components = [SimpleNamespace(to_dict=lambda row=row: row)
                              for row in legacy.to_components()]
        body = message.content
        with patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            draft = await managed.preview_notification_controls(self.guild, self.admin)
            self.assertEqual(self.draft(key), state)
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, self.member, draft, notification_repair=True, confirmed=True)
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, self.admin, draft, notification_repair=True)
            changed = copy.deepcopy(draft)
            changed["content"] = "Unreviewed change"
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, self.admin, changed, notification_repair=True, confirmed=True)
            updated = await managed.save(self.guild, self.admin, draft, notification_repair=True, confirmed=True)
            self.assertEqual(updated["buttons"], updated["default_buttons"])
            self.assertEqual(updated["message_id"], state["message_id"])
            self.assertEqual(updated["content"], body)
            self.assertEqual(message.content, body)
            self.assertTrue(message.pinned)
            self.assertFalse(updated["pending"])
            self.assertEqual(updated["customized"], state["customized"])
            self.assertIn("ROLE_public-events", [b["target"] for b in updated["buttons"]])
            self.assertNotIn("ROLE_stream-updates", [b["target"] for b in updated["buttons"]])
            self.assertIn(key, [s["key"] for s in await managed.available(self.guild)])
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, self.admin, draft, notification_repair=True, confirmed=True)

    async def test_register_existing_pin_preview_apply_and_replay(self):
        from services import server_operations as operations
        key = f"suggestions_entry:{self.guild.id}"
        before = managed.load(key)
        message = self.message(before)
        channel = message.channel
        view = operations.message_view(self.guild, key)
        message.components = [SimpleNamespace(to_dict=lambda row=row: row)
                              for row in view.to_components()]
        message.content += "\n\nModerator-specific existing copy."
        live_content = message.content
        old_sends, old_edits, old_view = channel.sends, message.edits, message.view
        with db.connect() as conn:
            conn.execute("DELETE FROM managed_message_content WHERE setting_key=?", (key,))

        async def scan(guild, bot=None, **kwargs):
            row = await operations.inspect_message(guild, key, channel, before["default_content"],
                before["default_content"], boards={key: (channel, before["default_content"])})
            return [row]

        with patch.object(operations, "scan", side_effect=scan), \
                patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            draft = await operations.preview_pin_registration(self.guild, self.admin, keys={key})
            self.assertEqual(list(draft["ready"]), [key])
            self.assertIsNone(managed.load(key))
            with self.assertRaises(ServerMessageError):
                await operations.apply_pin_registration(self.guild, self.admin, draft)
            with self.assertRaises(ServerMessageError):
                await operations.apply_pin_registration(self.guild, self.member, draft, confirmed=True)
            result = await operations.apply_pin_registration(self.guild, self.admin, draft, confirmed=True)
            self.assertEqual(result, [{"key": key, "status": "REGISTERED"}])
            state = managed.load(key)
            self.assertEqual(state["message_id"], message.id)
            self.assertEqual(state["content"], live_content)
            self.assertTrue(state["customized"])
            self.assertEqual(state["buttons"], before["buttons"])
            self.assertEqual((channel.sends, message.edits, message.view), (old_sends, old_edits, old_view))
            self.assertTrue(message.pinned)
            replay = await operations.apply_pin_registration(self.guild, self.admin, draft, confirmed=True)
            self.assertEqual(replay, [{"key": key, "status": "SKIPPED"}])
            self.assertEqual(managed.load(key), state)

    async def test_register_existing_pin_rejects_drift_and_unpinned_message(self):
        from services import server_operations as operations
        key = f"suggestions_entry:{self.guild.id}"
        before = managed.load(key)
        message = self.message(before)
        channel = message.channel
        view = operations.message_view(self.guild, key)
        message.components = [SimpleNamespace(to_dict=lambda row=row: row)
                              for row in view.to_components()]
        with db.connect() as conn:
            conn.execute("DELETE FROM managed_message_content WHERE setting_key=?", (key,))

        async def scan(guild, bot=None, **kwargs):
            return [await operations.inspect_message(guild, key, channel, before["default_content"],
                before["default_content"], boards={key: (channel, before["default_content"])})]

        with patch.object(operations, "scan", side_effect=scan), \
                patch.object(operations, "public_message_issue", AsyncMock(return_value=None)):
            draft = await operations.preview_pin_registration(self.guild, self.admin, keys={key})
            self.assertEqual(list(draft["ready"]), [key])
            message.content += "\n\nChanged after review."
            result = await operations.apply_pin_registration(self.guild, self.admin, draft, confirmed=True)
            self.assertEqual(result, [{"key": key, "status": "SKIPPED"}])
            self.assertIsNone(managed.load(key))
            message.pinned = False
            draft = await operations.preview_pin_registration(self.guild, self.admin, keys={key})
            self.assertEqual(draft["ready"], {})
            self.assertEqual(draft["report"][0]["status"], "REVIEW_REQUIRED")
            self.assertIsNone(managed.load(key))

    async def test_batch_preserves_intervening_manual_changes(self):
        manifest = await batch.export(self.guild, self.admin)
        row = next(r for r in manifest['updates'] if r['key'] == self.key)
        row['content'] = 'Batch proposal'
        manifest['updates'] = [row]
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual(report[0]['status'], 'READY')
        manual = self.draft()
        manual['content'] = 'Manual moderator update'
        await managed.save(self.guild, self.admin, manual, confirmed=True)
        results = await batch.apply(self.guild, self.admin, drafts, confirmed=True)
        self.assertEqual(results[0]['status'], 'SKIPPED')
        self.assertEqual(self.draft()['content'], manual['content'])
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]['status'], 'CONFLICT')

    async def test_batch_rejects_wrong_server_invalid_rows_and_unauthorized_actor(self):
        manifest = await batch.export(self.guild, self.admin)
        manifest['updates'] = manifest['updates'][:1]
        for actor in (self.mod, self.member):
            with self.assertRaises(ServerMessageError):
                await batch.export(self.guild, actor)
            with self.assertRaises(ServerMessageError):
                await batch.preview(self.guild, actor, batch.encode(manifest))
        wrong = copy.deepcopy(manifest)
        wrong['guild'] = str(self.guild.id + 1)
        with self.assertRaises(ServerMessageError):
            await batch.preview(self.guild, self.admin, batch.encode(wrong))
        duplicate = copy.deepcopy(manifest)
        duplicate['updates'] *= 2
        with self.assertRaises(ServerMessageError):
            await batch.preview(self.guild, self.admin, batch.encode(duplicate))
        oversized = copy.deepcopy(manifest)
        oversized['updates'][0]['content'] = 'x' * 2001
        with self.assertRaises(ServerMessageError):
            await batch.preview(self.guild, self.admin, batch.encode(oversized))
        self.members[self.admin.id] = self.member
        with self.assertRaises(ServerMessageError):
            await batch.apply(self.guild, self.admin, [], confirmed=True)

    async def test_batch_unknown_board_cannot_be_adopted(self):
        manifest = await batch.export(self.guild, self.admin)
        manifest['updates'] = [{'key': 'unknown-board', 'snapshot': '0' * 64, 'content': 'Do not write'}]
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual(drafts, [])
        self.assertEqual(report[0]['status'], 'REVIEW_REQUIRED')
        self.assertIsNone(managed.load('unknown-board'))

    async def test_event_entry_points_and_command_board_are_editable(self):
        from services.community_structure_service import core_channel
        from services.command_guide_service import COMMUNITY_GUIDE_MESSAGE_KEYS
        from cogs.server import setting_key_for
        expected = {
            setting_key_for(core_channel(self.guild, 'looking-for-group')): ['gamerhq:events:browse-public'],
            setting_key_for(core_channel(self.guild, 'create-event')): [
                'gamerhq:lfg:create', 'gamerhq:events:my-events', 'gamerhq:events:invitations'],
            COMMUNITY_GUIDE_MESSAGE_KEYS[0]: [],
        }
        manifest = await batch.export(self.guild, self.admin)
        manifest['updates'] = [r for r in manifest['updates'] if r['key'] in expected]
        self.assertEqual(len(manifest['updates']), 3)
        for row in manifest['updates']:
            state = self.draft(row['key'])
            self.assertEqual([b.custom_id for b in managed.render(state['buttons']).children], expected[row['key']])
            row['content'] = state['content'] + '\n\nUpdated instructions.'
        drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
        self.assertEqual([r['status'] for r in report], ['READY'] * 3)
        before = {k: self.draft(k) for k in expected}
        result = await batch.apply(self.guild, self.admin, drafts, confirmed=True)
        self.assertEqual([r['status'] for r in result], ['SAVED'] * 3)
        await repair_server(self.guild, self.bot)
        for key, ids in expected.items():
            state = self.draft(key)
            self.assertEqual(state['message_id'], before[key]['message_id'])
            self.assertEqual(state['buttons'], before[key]['buttons'])
            self.assertTrue(state['content'].endswith('Updated instructions.'))
            self.assertEqual([b.custom_id for b in self.message(state).view.children], ids)
            # Reconcile/repair must see the customized body, not the old default.
            self.assertEqual(managed.canonical_boards(self.guild, self.bot)[key][1], state['content'])
            self.assertEqual(managed.canonical_boards(self.guild, self.bot, defaults=True)[key][1], state['content'])
    
    async def test_unregistered_lfg_with_legacy_text_is_not_replaced(self):
        from services.community_structure_service import core_channel
        from cogs.server import setting_key_for, refresh_lfg_guide_message
        channel = core_channel(self.guild, 'looking-for-group')
        key = setting_key_for(channel)
        state = self.draft(key)
        message = self.message(state)
        # Simulate the mapped pin from before editor registration.
        with db.connect() as conn:
            conn.execute('DELETE FROM managed_message_content WHERE setting_key=?', (key,))
        message.content = '# 🎮 Looking for Group\n\nOlder introduction and controls.'
        before = (message.content, message.view, channel.sends)
        with self.assertRaisesRegex(ServerMessageError, 'unknown canonical content'):
            await refresh_lfg_guide_message(self.guild)
        self.assertEqual((message.content, message.view, channel.sends), before)
        self.assertEqual(db.get_setting(key), str(message.id))
        self.assertIsNone(managed.load(key))

    async def test_selector_registration_batch_and_refresh_preserve_identity(self):
        from services import game_service as games
        from cogs.games import ChooseGamesButtons, GameCategoryView
        from services.community_structure_service import core_channel
        channel = core_channel(self.guild, 'choose-your-games')
        if channel is None:
            channel = next(c for c in self.guild.text_channels if c.name == 'choose-your-games')
        class TextChannel(fixtures.FakeChannel):
            __class__ = discord.TextChannel
        channel.__class__ = TextChannel
        db.set_setting(f'managed_channel:{self.guild.id}:choose-your-games', channel.id)
        key = 'choose_games_message_id'
        view = ChooseGamesButtons()
        pin = self.add_message(channel, games.build_choose_games_message(), pinned=True)
        pin.view = view
        pin.components = [SimpleNamespace(to_dict=lambda row=row: row) for row in view.to_components()]
        db.set_setting(key, pin.id)
        bot = SimpleNamespace(get_channel=self.guild.get_channel, user=self.guild.me)

        async def refresh():
            await games._refresh_choose_games_message(bot, GameCategoryView, ChooseGamesButtons,
                channel_id=channel.id, guild_id=self.guild.id)

        with patch.object(games, 'CHOOSE_GAMES_CHANNEL_ID', 0):
            await refresh()
            before = self.draft(key)
            self.assertEqual(before['message_id'], pin.id)
            manifest = await batch.export(self.guild, self.admin)
            manifest['updates'] = [r for r in manifest['updates'] if r['key'] == key]
            self.assertEqual(len(manifest['updates']), 1)
            manifest['updates'][0]['content'] = '# 🎮 Choose Your Games\n\nUpdated game selection instructions.'
            drafts, report = await batch.preview(self.guild, self.admin, batch.encode(manifest))
            self.assertEqual(report[0]['status'], 'READY')
            self.assertEqual((await batch.apply(self.guild, self.admin, drafts, confirmed=True))[0]['status'], 'SAVED')
            await refresh()
            after = self.draft(key)
            self.assertEqual(after['content'], manifest['updates'][0]['content'])
            self.assertEqual(after['message_id'], pin.id)
            self.assertEqual(after['buttons'], before['buttons'])
            self.assertEqual([b.custom_id for b in pin.view.children],
                ['gamerhq:select_games_categories', 'gamerhq:suggest_game'])
            self.assertEqual(channel.sends, 0)
            self.assertTrue(pin.pinned)
            with self.assertRaisesRegex(games.GameStructureError, 'Registered selector'):
                await games.rebuild_choose_games_message(bot, GameCategoryView, ChooseGamesButtons)
            self.assertFalse(pin.deleted)

    async def test_selector_legacy_controls_are_not_overwritten(self):
        from services import game_service as games
        from cogs.games import ChooseGamesButtons, GameCategoryView
        channel = next(c for c in self.guild.text_channels if c.name == 'choose-your-games')
        class TextChannel(fixtures.FakeChannel):
            __class__ = discord.TextChannel
        channel.__class__ = TextChannel
        db.set_setting(f'managed_channel:{self.guild.id}:choose-your-games', channel.id)
        view = ChooseGamesButtons()
        view.add_item(discord.ui.Button(label='LFG Notifications', custom_id='legacy:notifications'))
        pin = self.add_message(channel, games.build_choose_games_message(), pinned=True)
        pin.view = view
        pin.components = [SimpleNamespace(to_dict=lambda row=row: row) for row in view.to_components()]
        db.set_setting('choose_games_message_id', pin.id)
        bot = SimpleNamespace(get_channel=self.guild.get_channel, user=self.guild.me)
        with patch.object(games, 'CHOOSE_GAMES_CHANNEL_ID', 0):
            with self.assertRaisesRegex(games.GameStructureError, 'controls differ'):
                await games._refresh_choose_games_message(bot, GameCategoryView, ChooseGamesButtons,
                    channel_id=channel.id, guild_id=self.guild.id)
        self.assertIsNone(managed.load('choose_games_message_id'))
        self.assertEqual(pin.edits, 0)
        self.assertEqual(channel.sends, 0)
        self.assertTrue(pin.pinned)
        self.assertIs(pin.view, view)

    async def test_information_pin_enrollment_keeps_existing_body_and_missing_is_not_created(self):
        from services import server_operations as operations
        from cogs.server import setting_key_for
        channel = next(c for c in self.guild.text_channels if c.name == 'announcements')
        mapping = f'managed_channel:{self.guild.id}:announcements'
        db.set_setting(mapping, channel.id)
        key = setting_key_for(channel)
        default = managed.information_boards(self.guild)[key][3]
        with patch.object(operations, 'public_message_issue', AsyncMock(return_value=None)):
            row = await operations.inspect_message(self.guild, key, channel, default, default,
                boards={key: (channel, default)})
            self.assertEqual(row['status'], 'AMBIGUOUS')
            self.assertEqual(channel.sends, 0)
            pin = self.add_message(channel, '# 📢 GamerHQ Announcements\n\nExisting custom introduction.', pinned=True)
            db.set_setting(key, pin.id)
            row = await operations.inspect_message(self.guild, key, channel, default, default,
                boards={key: (channel, default)})
            self.assertEqual(row['status'], 'EXACT_MATCH')
            self.assertEqual(row['safe'], [pin.id])
            self.assertEqual(row['content'], pin.content)
            self.assertIsNone(managed.load(key))
            # The existing confirmed reconciliation path calls persist only
            # after revalidation. Registration itself does not edit the pin.
            operations.persist(self.guild, row, pin)
            saved = managed.load(key)
            self.assertEqual(saved['content'], pin.content)
            self.assertEqual(saved['default_content'], pin.content)
            self.assertEqual(managed.canonical_boards(self.guild, self.bot, defaults=True)[key][1], pin.content)
            self.assertEqual(pin.edits, 0)
            self.assertTrue(pin.pinned)
            manifest = await batch.export(self.guild, self.admin)
            self.assertIn(key, {r['key'] for r in manifest['updates']})

    async def test_information_board_rejects_private_or_unmapped_destination(self):
        from cogs.server import setting_key_for
        channel = next(c for c in self.guild.text_channels if c.name == 'announcements')
        key = setting_key_for(channel)
        mapping = f'managed_channel:{self.guild.id}:announcements'
        db.set_setting(mapping, '')
        self.assertNotIn(key, managed.specs(self.guild))
        db.set_setting(mapping, channel.id)
        channel.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        self.assertNotIn(key, managed.specs(self.guild))

    async def test_owner_admin_only_and_revoked_permissions(self):
        for user in (self.admin, self.owner):
            self.assertTrue(managed.authorized(self.guild, user))
        for user in (self.mod, self.member):
            self.assertFalse(managed.authorized(self.guild, user))
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, user, self.draft(), confirmed=True)
        view = ui.Main(ui.Session(self.guild, self.admin.id), self.draft())
        self.members[self.admin.id] = self.member
        self.assertFalse(await view.interaction_check(self.interaction()))
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.admin, self.draft(), confirmed=True)

    async def test_more_than_25_channels_use_a_second_menu(self):
        states = [{'channel_id': number} for number in range(1, 31)]
        with patch.object(self.guild, 'get_channel', lambda cid: SimpleNamespace(name=f'channel-{cid}')):
            view = ui.Channels(ui.Session(self.guild, self.guild.owner_id), states)
        menus = [child for child in view.children if isinstance(child, discord.ui.Select)]
        self.assertEqual([len(menu.options) for menu in menus], [25, 5])
        self.assertLessEqual(len(view.to_components()), 5)

    async def test_channel_single_autoselect_and_multiple_selection(self):
        states = await managed.available(self.guild)
        self.assertEqual(len(states), 24)
        self.assertIn(f'community_events:{self.guild.id}', {state['key'] for state in states})
        view = ui.Channels(ui.Session(self.guild, self.admin.id), states)
        interaction = self.interaction()
        amazon = self.draft(support.message_key(self.guild, 'amazon'))
        await view.choose(interaction, str(amazon['channel_id']))
        self.assertIsInstance(interaction.response.edit_message.call_args.kwargs['view'], ui.Main)
        from services.role_panel_service import channel as role_channel
        await view.choose(interaction, str(role_channel(self.guild).id))
        self.assertIsInstance(interaction.response.edit_message.call_args.kwargs['view'], ui.Messages)
        self.assertEqual(len(interaction.response.edit_message.call_args.kwargs['view'].children[0].options), 4)
        # Exercise the generic multi-message menu with two supported boards mapped to one channel.
        other = copy.deepcopy(amazon)
        other['channel_id'] = self.draft()['channel_id']
        view = ui.Channels(ui.Session(self.guild, self.admin.id), [self.draft(), other])
        await view.choose(interaction, str(self.draft()['channel_id']))
        menu = interaction.response.edit_message.call_args.kwargs['view']
        self.assertIsInstance(menu, ui.Messages)
        self.assertEqual({o.label for o in menu.children[0].options}, {'Random Coupons', 'Headset Deals'})

    async def test_unknown_manual_pins_and_wrong_author_excluded(self):
        state = self.draft()
        channel = self.guild.get_channel(state['channel_id'])
        manual = self.add_message(channel, 'Manual admin pin', author=123, pinned=True)
        unknown_bot = self.add_message(channel, 'Unmapped bot pin', pinned=True)
        available = await managed.available(self.guild)
        self.assertNotIn(manual.id, [s['message_id'] for s in available])
        self.assertNotIn(unknown_bot.id, [s['message_id'] for s in available])
        db.set_setting(self.key, manual.id)
        self.assertNotIn(self.key, [s['key'] for s in await managed.available(self.guild)])
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.admin, state, confirmed=True)
        self.assertEqual(manual.content, 'Manual admin pin')

    async def test_markdown_saved_in_place_independent_partner_and_audit(self):
        draft = self.draft()
        message = self.message(draft)
        other = self.draft(support.message_key(self.guild, 'amazon'))
        channel = message.channel
        count = channel.sends
        draft['content'] = '# Neues Angebot\n\n**Markdown** und `code`\n- Item\n<#123> @everyone'
        draft['buttons'] = [link(), *draft['buttons']]
        result = await managed.save(self.guild, self.admin, draft, confirmed=True)
        self.assertEqual(message.content, draft['content'])
        self.assertEqual(message.id, result['message_id'])
        self.assertTrue(message.pinned)
        self.assertEqual(channel.sends, count)
        self.assertEqual(managed.load(other['key']), other)
        self.assertEqual([b.label for b in message.view.children], [b['label'] for b in draft['buttons']])
        with db.connect() as conn:
            audit = dict(conn.execute('SELECT * FROM managed_message_audit').fetchone())
        self.assertEqual(audit['actor_id'], self.admin.id)
        self.assertEqual(audit['setting_key'], self.key)
        self.assertEqual((audit['content_changed'], audit['buttons_changed']), (1, 1))
        self.assertNotIn('example.com', str(audit))
        self.assertEqual(len(audit['after_hash']), 64)

    async def test_oversized_and_empty_content_no_partial_save(self):
        before = self.draft()
        for body in ('x'*2001, '😀'*1001, '   '):
            draft = copy.deepcopy(before)
            draft['content'] = body
            with self.assertRaises(ServerMessageError):
                await managed.save(self.guild, self.admin, draft, confirmed=True)
            self.assertEqual(self.draft(), before)
            self.assertEqual(self.message(before).content, before['content'])

    async def test_preview_and_cancel_do_not_write(self):
        before = self.draft()
        draft = copy.deepcopy(before)
        draft['content'] = '# Draft only'
        view = ui.Main(ui.Session(self.guild, self.admin.id), draft)
        interaction = self.interaction()
        labels = [button.label for button in view.children]
        self.assertEqual(labels, ['Edit Content', 'Manage Buttons', 'Review Changes',
                                  'Reset to Default', 'Back', 'Cancel'])
        review = next(button for button in view.children if button.label == 'Review Changes')
        self.assertEqual(review.style, discord.ButtonStyle.primary)
        self.assertTrue(await view.interaction_check(interaction))
        await review.callback(interaction)
        args = interaction.response.send_message.call_args
        self.assertEqual(args.args[0], draft['content'])
        self.assertTrue(all(b.disabled and b.url is None for b in args.kwargs['view'].children))
        confirm = interaction.followup.send.call_args.kwargs['view']
        self.assertEqual([button.label for button in confirm.children], ['Save Changes', 'Back', 'Cancel'])
        self.assertEqual(self.draft(), before)
        self.assertEqual(self.message(before).content, before['content'])
        self.assertTrue(await confirm.interaction_check(interaction))
        await confirm.cancel(interaction)
        self.assertTrue(view.session.finished)
        self.assertEqual(self.draft(), before)
        self.assertEqual(self.message(before).content, before['content'])

    async def test_saved_preview_snapshot_cannot_be_mutated(self):
        draft = self.draft()
        draft['content'] = 'Previewed'
        message = self.message(draft)
        before = self.draft()
        sends = message.channel.sends
        view = ui.Main(ui.Session(self.guild, self.admin.id), draft)
        interaction = self.interaction()
        review = next(button for button in view.children if button.label == 'Review Changes')
        await review.callback(interaction)
        confirm = interaction.followup.send.call_args.kwargs['view']
        self.assertEqual(self.draft(), before)
        draft['content'] = 'Not previewed'
        self.assertFalse(await view.interaction_check(interaction))
        self.assertTrue(await confirm.interaction_check(interaction))
        save = next(button for button in confirm.children if button.label == 'Save Changes')
        await save.callback(self.interaction())
        self.assertEqual(self.draft()['content'], 'Previewed')
        self.assertEqual(self.draft()['message_id'], before['message_id'])
        self.assertEqual(message.channel.sends, sends)
        self.assertTrue(message.pinned)
        self.assertTrue(confirm.session.finished)

    async def test_rules_editor_has_single_review_without_button_editor(self):
        from services import managed_rules
        draft = {**self.draft(), 'key': managed_rules.key(self.guild)}
        view = ui.Main(ui.Session(self.guild, self.admin.id), draft)
        self.assertEqual([button.label for button in view.children],
                         ['Edit Content', 'Review Changes', 'Reset to Default', 'Back', 'Cancel'])

    async def test_custom_content_buttons_survive_restart_repair_and_health(self):
        draft = self.draft()
        draft['content'] = '# Completely different heading\n\nCustom offer'
        draft['buttons'] = [draft['buttons'][0], link('New public link')]
        draft['buttons'][0]['label'] = 'Contact us'
        draft['buttons'][0]['enabled'] = False
        await managed.save(self.guild, self.admin, draft, confirmed=True)
        managed._locks.clear()
        db.init_db()
        before = self.draft()
        await repair_server(self.guild, self.bot)
        await support.sync_support_messages(self.guild)
        after = self.draft()
        self.assertEqual(after['content'], before['content'])
        self.assertEqual(after['buttons'], before['buttons'])
        self.assertEqual(after['message_id'], before['message_id'])
        self.assertEqual(await managed.health(self.guild), [])
        from services.health_service import scan
        findings = await scan(self.guild)
        self.assertTrue(all(f.state == 'PASS' for f in findings if f.name in {'electricity pin', 'Managed message registry'}))

    async def test_reset_confirmation_restores_latest_defaults(self):
        draft = self.draft()
        draft['content'], draft['buttons'] = 'Custom', [link()]
        await managed.save(self.guild, self.admin, draft, confirmed=True)
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.admin, self.draft(), reset=True)
        before = self.draft()
        ui_view = ui.Main(ui.Session(self.guild, self.admin.id), before)
        interaction = self.interaction()
        await ui_view.reset(interaction)
        self.assertEqual(self.draft(), before)
        confirmation = interaction.followup.send.call_args.kwargs['view']
        self.assertTrue(confirmation.reset)
        await confirmation.save(self.interaction())
        result = self.draft()
        self.assertFalse(result['customized'])
        self.assertEqual(result['content'], result['default_content'])
        self.assertEqual(result['buttons'], result['default_buttons'])

    async def test_stale_and_concurrent_edits_cannot_overwrite(self):
        drafts = [self.draft(), self.draft()]
        drafts[0]['content'], drafts[1]['content'] = 'First', 'Second'
        results = await asyncio.gather(*(managed.save(self.guild, self.admin, d, confirmed=True) for d in drafts), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, ServerMessageError) for r in results), 1)
        self.assertEqual(self.draft()['content'], 'First')

    async def test_defaults_update_invalidates_open_draft(self):
        draft = self.draft()
        from services.server_service import upsert_fixed_message
        await upsert_fixed_message(self.message(draft).channel, setting_key=self.key, content='New default', view=support.section_view('household', None))
        with self.assertRaisesRegex(ServerMessageError, 'stale'):
            await managed.save(self.guild, self.admin, draft, confirmed=True)

    async def test_unsafe_links_and_arbitrary_actions_rejected(self):
        draft = self.draft()
        for url in ('javascript:alert(1)', 'file:///private', 'data:text/plain,test', 'http://example.com',
                    'https://' + 'name:password@' + 'example.com', 'https://example.com?api_key=hidden',
                    'https://example.com?access_token=hidden', 'https://', 'https://bad host.com', 'https://example.com:bad',
                    'https://.com', 'https://example.com/#access_token=hidden'):
            with self.subTest(url=url), self.assertRaises(ServerMessageError):
                managed.validate(self.guild, self.key, draft['content'], [link(url=url)])
        for target in ('eval', 'DELETE_SERVER', 'FINANCE_REQUEST'):
            with self.assertRaises(ServerMessageError):
                managed.validate(self.guild, self.key, draft['content'], [dict(label='Action', emoji='', type='ACTION', target=target, enabled=True)])
        with self.assertRaises(ServerMessageError):
            managed.validate(self.guild, self.key, draft['content'], [draft['buttons'][0]] * 2)
        with self.assertRaises(ServerMessageError):
            managed.validate(self.guild, self.key, draft['content'], [link()] * 26)

    async def test_community_events_allows_only_existing_create_event_action(self):
        state = self.draft(f'community_events:{self.guild.id}')
        self.assertEqual(
            [b['target'] for b in state['buttons'] if b['type'] == 'ACTION'],
            ['CREATE_EVENT'],
        )
        managed.validate(self.guild, state['key'], state['content'], state['buttons'])
        rendered = managed.render(state['buttons'])
        self.assertEqual(len(rendered.children), 1)
        self.assertEqual(rendered.children[0].custom_id, 'gamerhq:lfg:create')
        with self.assertRaises(ServerMessageError):
            managed.validate(
                self.guild,
                state['key'],
                state['content'],
                [dict(label='Support', emoji='', type='ACTION', target='CREATE_SUPPORT_TICKET', enabled=True)],
            )

    async def test_link_add_edit_remove_reorder_and_enabled(self):
        draft = self.draft()
        before = self.draft()
        view = ui.Buttons(ui.Session(self.guild, self.admin.id), draft)
        modal = ui.ButtonModal(view, link())
        modal.label_input._value = 'Added'
        modal.emoji_input._value = '🔗'
        modal.url_input._value = 'https://example.com/added'
        interaction = self.interaction()
        await modal.on_submit(interaction)
        view = interaction.response.edit_message.call_args.kwargs['view']
        self.assertEqual(draft['buttons'][-1]['label'], 'Added')
        view.selected = 1
        modal = ui.ButtonModal(view, draft['buttons'][1], 1)
        modal.label_input._value, modal.emoji_input._value = 'Edited', ''
        modal.url_input._value = 'https://example.com/edited'
        await modal.on_submit(interaction)
        view = interaction.response.edit_message.call_args.kwargs['view']
        await view.up(interaction)
        self.assertEqual(draft['buttons'][0]['label'], 'Edited')
        view = interaction.response.edit_message.call_args.kwargs['view']
        await view.toggle(interaction)
        self.assertFalse(draft['buttons'][0]['enabled'])
        view = interaction.response.edit_message.call_args.kwargs['view']
        await view.remove(interaction)
        self.assertEqual(draft['buttons'], before['buttons'])
        self.assertEqual(self.draft(), before)

    async def test_registered_callbacks_and_restart_custom_ids(self):
        from cogs.tickets import SupportOffers, TicketEntry
        from cogs.suggestions import SuggestionEntryView
        from cogs.lfg import LFGHubView
        from cogs.event_manager import EventBrowseEntry, EventCreateEntry
        from cogs.roles import OnboardingEntry, ChooseRolesHubView, RoleToggleView
        from services.role_panel_service import SECTIONS
        from cogs.voice_controls import VoiceManageEntry
        from cogs.text_translations import TranslateView
        views = [TranslateView('guide'), SupportOffers(), TicketEntry(), SuggestionEntryView(), LFGHubView(), OnboardingEntry(), ChooseRolesHubView(),
                 EventBrowseEntry(), EventCreateEntry(), VoiceManageEntry()]
        views.extend(RoleToggleView(group) for _, group, _ in SECTIONS)
        registered = {b.custom_id for view in views for b in view.children if b.custom_id}
        for state in await managed.available(self.guild):
            rendered = managed.render(state['buttons'])
            self.assertTrue(all(b.custom_id in registered for b in rendered.children if not b.url))
        action = self.draft()['buttons'][0]
        view = managed.render([action])
        with patch.object(SupportOffers, 'request', AsyncMock()) as request:
            await view.children[0].callback(self.interaction())
            self.assertEqual(request.call_args.args[1], 'ELECTRICITY_REQUEST')

    async def test_http_failure_durable_pending_then_repair(self):
        draft = self.draft()
        message = self.message(draft)
        draft['content'] = 'Durably saved draft'
        failure = discord.Forbidden(SimpleNamespace(status=403, reason='Forbidden'), 'test')
        with patch.object(message, 'edit', AsyncMock(side_effect=failure)):
            with self.assertRaisesRegex(ServerMessageError, 'stored'):
                await managed.save(self.guild, self.admin, draft, confirmed=True)
        self.assertTrue(self.draft()['pending'])
        self.assertTrue(await managed.health(self.guild))
        await support.sync_support_messages(self.guild)
        self.assertFalse(self.draft()['pending'])
        self.assertEqual(message.content, draft['content'])
        self.assertEqual(message.id, draft['message_id'])

    async def test_fingerprint_change_requires_review_without_duplicate(self):
        state = self.draft()
        message = self.message(state)
        message.content = 'Changed outside editor'
        sends = message.channel.sends
        with self.assertRaises(ServerMessageError):
            await managed.save(self.guild, self.admin, state, confirmed=True)
        with self.assertRaises(ServerMessageError):
            await support.sync_support_messages(self.guild)
        self.assertEqual(message.channel.sends, sends)
        self.assertEqual(message.content, 'Changed outside editor')

    async def test_core_boards_customization_and_suggestion_handler(self):
        keys = [key for key, spec in managed.specs(self.guild).items() if spec[0] in {'Welcome', 'Guide', 'Suggestions', 'Need Support', 'Community Events'}]
        for key in keys:
            state = self.draft(key)
            state['content'] = '# Custom ' + state['label']
            await managed.save(self.guild, self.admin, state, confirmed=True)
        await repair_server(self.guild, self.bot)
        for key in keys:
            state = self.draft(key)
            self.assertEqual(self.message(state).content, '# Custom ' + state['label'])
        state = self.draft(f'suggestions_entry:{self.guild.id}')
        interaction = self.interaction()
        await self.message(state).view.children[0].callback(interaction)
        interaction.response.send_modal.assert_awaited_once()

    async def test_health_detects_bad_registry_and_remains_read_only(self):
        state = self.draft()
        state['buttons'][0]['target'] = 'ARBITRARY_CALLBACK'
        managed.store(state)
        before = managed.records(self.guild)
        self.assertTrue(await managed.health(self.guild))
        self.assertEqual(managed.records(self.guild), before)
        self.assertNotIn(self.key, [s['key'] for s in await managed.available(self.guild)])

    async def test_content_modal_permission_and_preserved_newlines(self):
        draft = self.draft()
        parent = ui.Main(ui.Session(self.guild, self.admin.id), draft)
        modal = ui.ContentModal(parent)
        modal.body._value = '# Heading\n\n**bold**\n- item'
        await modal.on_submit(self.interaction(self.member))
        self.assertNotEqual(draft['content'], str(modal.body))
        await modal.on_submit(self.interaction())
        self.assertEqual(draft['content'], str(modal.body))
        self.assertNotEqual(self.draft()['content'], draft['content'])

    async def test_action_menu_only_offers_board_allowlist(self):
        draft = self.draft()
        draft['buttons'] = []
        view = ui.Actions(ui.Session(self.guild, self.admin.id), draft)
        self.assertEqual([o.value for o in view.children[0].options], ['ELECTRICITY_REQUEST'])
        await view.choose(self.interaction(), 'ELECTRICITY_REQUEST')
        self.assertEqual(draft['buttons'][0]['target'], 'ELECTRICITY_REQUEST')

    async def test_support_disclosure_exact(self):
        self.assertEqual(support.DISCLOSURE, '**Anzeige · Ad** · We earn a commission if you buy through our link. You pay nothing extra.')

    async def test_health_missing_message_channel_and_duplicate_mapping(self):
        state = self.draft()
        channel = self.message(state).channel
        original = channel.messages.pop(state['message_id'])
        self.assertTrue(await managed.health(self.guild))
        channel.messages[state['message_id']] = original
        self.guild.text_channels.remove(channel)
        self.assertTrue(await managed.health(self.guild, messages=False))
        self.guild.text_channels.append(channel)
        other = self.draft(support.message_key(self.guild, 'amazon'))
        other['channel_id'] = state['channel_id']
        other['message_id'] = state['message_id']
        other['content_hash'] = state['content_hash']
        db.set_setting(other['key'], state['message_id'])
        managed.store(other)
        self.assertTrue(await managed.health(self.guild))
        self.assertNotIn(self.key, [s['key'] for s in await managed.available(self.guild)])
        with self.assertRaisesRegex(ServerMessageError, 'Multiple'):
            await managed.save(self.guild, self.admin, state, confirmed=True)

    async def test_deleted_custom_message_repair_preserves_customization(self):
        state = self.draft()
        state['content'] = 'Custom surviving a deleted message'
        await managed.save(self.guild, self.admin, state, confirmed=True)
        await self.message(state).delete()
        await support.sync_support_messages(self.guild)
        current = self.draft()
        self.assertEqual(current['content'], state['content'])
        self.assertNotEqual(current['message_id'], state['message_id'])
        self.assertTrue(self.message(current).pinned)
        other = self.draft(support.message_key(self.guild, 'amazon'))
        self.assertGreater(current['message_id'], other['message_id'])
        # Customized messages are not replaced just to restore chronological order.
        await support.sync_support_messages(self.guild)
        self.assertEqual(self.draft()['message_id'], current['message_id'])

    async def test_editor_pending_delivery_closes_without_false_cancel(self):
        state = self.draft()
        state['content'] = 'Pending body'
        view = ui.Confirm(ui.Session(self.guild, self.admin.id), state)
        failure = discord.Forbidden(SimpleNamespace(status=403, reason='Forbidden'), 'test')
        interaction = self.interaction()
        with patch.object(self.message(state), 'edit', AsyncMock(side_effect=failure)):
            await view.save(interaction)
        self.assertTrue(view.session.finished)
        args = interaction.response.edit_message.call_args.kwargs
        self.assertIn('stored', args['content'])
        self.assertIsNone(args['view'])

    async def test_maximum_buttons_render_without_extra_control_rows(self):
        state = self.draft()
        buttons = [link(str(i)) for i in range(25)]
        managed.validate(self.guild, state['key'], state['content'], buttons)
        for preview in (False, True):
            view = managed.render(buttons, preview=preview)
            self.assertEqual(len(view.to_components()), 5)
            self.assertTrue(all(len(row['components']) == 5 for row in view.to_components()))

    async def test_pending_partner_migration_blocks_editor(self):
        db.set_setting(f'partner_reorder:{self.guild.id}', 'pending')
        with self.assertRaisesRegex(ServerMessageError, 'migration'):
            await managed.save(self.guild, self.admin, self.draft(), confirmed=True)

    async def test_definite_discord_rejection_restores_editable_state(self):
        state = self.draft()
        before = self.draft()
        state['content'] = 'Rejected edit'
        failure = discord.HTTPException(SimpleNamespace(status=400, reason='Bad Request'), 'Invalid emoji')
        with patch.object(self.message(state), 'edit', AsyncMock(side_effect=failure)):
            with self.assertRaisesRegex(ServerMessageError, 'rejected'):
                await managed.save(self.guild, self.admin, state, confirmed=True)
        current = self.draft()
        self.assertFalse(current['pending'])
        self.assertEqual(current['content'], before['content'])
        self.assertEqual(current['buttons'], before['buttons'])
        self.assertEqual(await managed.health(self.guild), [])


    async def test_compact_selector_migration_preserves_content_and_refresh(self):
        from services import compact_selector_migration as migration, server_operations as operations
        from services import role_panel_service as panels
        keys = [f'role_message:{self.guild.id}:{suffix}' for suffix in ('gaming_content', 'language')]
        before = {key: managed.load(key) for key in keys}
        self.assertTrue(all(before.values()))
        for key in keys:
            message = self.message(before[key])
            message.components = [SimpleNamespace(to_dict=lambda row=row: row)
                                  for row in message.view.to_components()]
        with patch.object(operations, 'public_message_issue', AsyncMock(return_value=None)):
            with self.assertRaises(ServerMessageError):
                await migration.preview(self.guild, self.admin)
            drafts, report = await migration.preview(self.guild, self.owner)
            role_drafts = [d for d in drafts if d['key'] in keys]
            self.assertEqual(len(role_drafts), 2)
            self.assertEqual({key: managed.load(key) for key in keys}, before)
            with self.assertRaises(ServerMessageError):
                await migration.apply(self.guild, self.owner, role_drafts)
            forged = copy.deepcopy(role_drafts[0])
            forged['content'] = 'Unreviewed copy'
            self.assertEqual((await migration.apply(self.guild, self.owner, [forged],
                                                   confirmed=True))[0]['status'], 'SKIPPED')
            result = await migration.apply(self.guild, self.owner, role_drafts, confirmed=True)
            self.assertEqual([row['status'] for row in result], ['SAVED', 'SAVED'])
            for key, target in zip(keys, ('OPEN_PLATFORMS', 'OPEN_INTERESTS')):
                state = managed.load(key)
                self.assertEqual(state['content'], before[key]['content'])
                self.assertEqual(state['message_id'], before[key]['message_id'])
                self.assertEqual(state['buttons'], state['default_buttons'])
                self.assertEqual([b['target'] for b in state['buttons']], [target])
                self.assertFalse(state['pending'])
                message = self.message(state)
                self.assertTrue(message.pinned)
                message.components = [SimpleNamespace(to_dict=lambda row=row: row)
                                      for row in message.view.to_components()]
            replay = await migration.apply(self.guild, self.owner, role_drafts, confirmed=True)
            self.assertEqual([row['status'] for row in replay], ['SKIPPED', 'SKIPPED'])
            await panels.refresh(self.guild)
            for key, target in zip(keys, ('OPEN_PLATFORMS', 'OPEN_INTERESTS')):
                state = managed.load(key)
                self.assertEqual(state['message_id'], before[key]['message_id'])
                self.assertEqual([b['target'] for b in state['buttons']], [target])
                self.assertEqual([b['target'] for b in state['default_buttons']], [target])

    async def test_profile_settings_gets_new_buttons_and_keeps_owner_text(self):
        import json
        from pathlib import Path
        from services import role_panel_service as panels
        pack = json.loads((Path(__file__).parent.parent / 'docs/development/GAMERHQ_CONTENT_PACK_V1.json').read_text())
        self.assertEqual(panels.PACK_INTRO, next(b for b in pack['boards'] if b['board'] == 'role-profile')['content'])
        key = panels.message_keys(self.guild, panels.channel(self.guild))['intro']
        profile = [b for b in managed.load(key)['buttons'] if b['target'] == 'ROLE_PROFILE']
        for text, updated in ((panels.PACK_INTRO, True), ('# 👤 Profile Settings\n\nWritten by the owner.', False)):
            state = managed.load(key)
            message = self.message(state)
            message.content, message.view = text, managed.render(profile)
            managed.store({**state, 'content': text, 'buttons': profile, 'default_content': 'Old', 'customized': True,
                           'default_buttons': profile, 'content_hash': managed.digest(text)})
            await panels.refresh_intro(self.guild)
            state = managed.load(key)
            self.assertEqual(state['message_id'], message.id)
            self.assertEqual(state['customized'], not updated)
            self.assertEqual(message.content, panels.INTRO if updated else text)
            self.assertEqual('STREAMER_JOIN' in [b['target'] for b in state['buttons']], updated)
            self.assertEqual(state['default_content'], panels.INTRO)  # Reset to Default offers the current text.
            self.assertIn('STREAMER_JOIN', [b['target'] for b in state['default_buttons']])

    async def test_compact_game_layout_keeps_browse_and_suggest_callbacks(self):
        from cogs.games import ChooseGamesButtons, GameQuickEntryView
        browse, suggest = managed.serialize_view(ChooseGamesButtons())
        browse['label'] = 'Browse Games'
        buttons = [browse, *managed.serialize_view(GameQuickEntryView()), suggest]
        view = managed.render(buttons)
        self.assertEqual(managed.serialize_view(view), buttons)
        self.assertTrue(view.is_persistent())
        rows = view.to_components()
        self.assertEqual([len(row['components']) for row in rows], [1, 1, 5, 1, 1])
        self.assertEqual(rows[0]['components'][0]['custom_id'], 'gamerhq:select_games_categories')
        self.assertEqual(rows[-1]['components'][0]['custom_id'], 'gamerhq:suggest_game')


    async def test_unregistered_games_diagnostic_reports_exact_pin_without_writes(self):
        from services import compact_selector_migration as migration, server_operations as operations
        from services import game_service as games
        from cogs.games import ChooseGamesButtons
        channel = next(c for c in self.guild.text_channels if c.name == 'choose-your-games')
        db.set_setting(f'managed_channel:{self.guild.id}:choose-your-games', channel.id)
        key = 'choose_games_message_id'
        view = ChooseGamesButtons()
        pin = self.add_message(channel, games.build_choose_games_message(), pinned=True)
        pin.view = view
        pin.components = [SimpleNamespace(to_dict=lambda row=row: row)
                          for row in view.to_components()]
        db.set_setting(key, pin.id)
        with patch.object(games, 'CHOOSE_GAMES_CHANNEL_ID', 0), \
                patch.object(operations, 'public_message_issue', AsyncMock(return_value=None)):
            result = await migration.diagnose_unregistered_games(self.guild)
            self.assertTrue(result['registration_eligible'])
            self.assertEqual(result['candidate_count'], 1)
            self.assertEqual(result['mapped_message_id'], str(pin.id))
            self.assertIsNone(managed.load(key))
            self.assertEqual(pin.edits, 0)
            pin.components = []
            result = await migration.diagnose_unregistered_games(self.guild)
            self.assertFalse(result['registration_eligible'])
            self.assertFalse(result['candidates'][0]['legacy_controls_match'])
            self.assertIsNone(managed.load(key))
            self.assertEqual(pin.edits, 0)
