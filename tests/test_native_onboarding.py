"""Offline native onboarding publication and recovery boundaries."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from services import member_onboarding_service as native


class NativeOnboardingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = {}
        self.guild = SimpleNamespace(id=101, owner_id=77, features=["COMMUNITY"],
                                     me=SimpleNamespace(guild_permissions=discord.Permissions(
                                         manage_guild=True, manage_roles=True)))
        self.guild.default_role = object()
        self.channels = {}
        for number in range(200, 207):
            channel = MagicMock(spec=discord.TextChannel)
            channel.id, channel.guild, channel.name = number, self.guild, f"public-{number}"
            channel.is_nsfw.return_value = False
            channel.permissions_for.return_value = discord.Permissions(
                view_channel=True, send_messages=number < 205)
            self.channels[number] = channel
        self.guild.get_channel = self.channels.get
        self.state = SimpleNamespace(enabled=False, mode=discord.OnboardingMode.default,
                                     default_channel_ids=set(), prompts=[])
        self.guild.onboarding = AsyncMock(side_effect=lambda: self.state)
        self.guild.edit_onboarding = AsyncMock(side_effect=self.write)
        self.question = native.OnboardingQuestion("platform", "Which platform?", (
            native.OnboardingAnswer("nintendo", "Nintendo"),))
        patches = [
            patch.object(native.db, "get_setting", side_effect=self.store.get),
            patch.object(native.db, "set_setting", side_effect=self.store.__setitem__),
            patch.object(native, "questions_for_guild", side_effect=lambda guild: (self.question,)),
            patch.object(native.roles, "preference_role", return_value=SimpleNamespace(id=333)),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        native._native_locks.clear()

    async def write(self, *, prompts, default_channels, enabled, mode, reason):
        for index, prompt in enumerate(prompts):
            if not prompt.id:
                prompt.id = 500 + index
            for option_index, option in enumerate(prompt.options):
                if not option.id:
                    option.id = 800 + index * 25 + option_index
        self.state = SimpleNamespace(enabled=enabled, mode=mode,
                                     default_channel_ids={c.id for c in default_channels},
                                     prompts=prompts)
        return self.state

    async def preview(self):
        return await native.preview_native(self.guild, 77, self.channels)

    async def test_platform_is_a_default_question(self):
        question = next(q for q in native.default_questions() if q.key == "platform")
        self.assertEqual({a.key for a in question.answers},
                         {"pc", "playstation", "xbox", "nintendo", "mobile"})
        self.assertTrue(question.multiple)
        self.assertFalse(question.required)

    async def test_preview_publish_replay_preserves_foreign_prompt(self):
        foreign = discord.OnboardingPrompt(
            type=discord.OnboardingPromptType.multiple_choice,
            title="Custom question", options=[discord.OnboardingPromptOption(title="Custom", roles=[999])])
        foreign.id = 400
        foreign.options[0].id = 401
        self.state.prompts.append(foreign)
        plan = await self.preview()
        self.guild.edit_onboarding.assert_not_awaited()
        self.assertEqual(self.store, {})
        await native.confirm_native(self.guild, 77, native.native_review_token(plan))
        self.assertTrue(self.state.enabled)
        self.assertEqual(len(self.state.prompts), 2)
        self.assertEqual(self.state.prompts[0].id, 400)
        self.assertEqual(self.state.prompts[1].options[0].role_ids, {333})
        await native.confirm_native(self.guild, 77, native.native_review_token(await self.preview()))
        self.guild.edit_onboarding.assert_awaited_once()

    async def test_stale_review_and_non_owner_cannot_write(self):
        plan = await self.preview()
        with self.assertRaises(ValueError):
            await native.confirm_native(self.guild, 88, native.native_review_token(plan))
        self.state.enabled = True
        with self.assertRaises(ValueError):
            await native.confirm_native(self.guild, 77, native.native_review_token(plan))
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_private_or_insufficient_channels_block(self):
        self.channels[200].permissions_for.return_value = discord.Permissions.none()
        with self.assertRaises(ValueError):
            await self.preview()
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_uncertain_write_blocks_blind_retry(self):
        plan = await self.preview()
        self.guild.edit_onboarding.side_effect = RuntimeError("ambiguous simulated transport failure")
        with self.assertRaises(RuntimeError):
            await native.confirm_native(self.guild, 77, native.native_review_token(plan))
        with self.assertRaisesRegex(ValueError, "prior publication"):
            await self.preview()
        self.guild.edit_onboarding.assert_awaited_once()

    async def test_conflicting_foreign_prompt_is_not_overwritten(self):
        self.state.prompts.append(discord.OnboardingPrompt(
            type=discord.OnboardingPromptType.multiple_choice, title=self.question.prompt,
            options=[discord.OnboardingPromptOption(title="Other", roles=[444])]))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            await self.preview()
        self.guild.edit_onboarding.assert_not_awaited()

    async def publish(self):
        return await native.confirm_native(self.guild, 77, native.native_review_token(await self.preview()))

    async def test_managed_title_edit_retains_prompt_and_answer_ids(self):
        from dataclasses import replace
        await self.publish()
        prompt_id, option_id = self.state.prompts[0].id, self.state.prompts[0].options[0].id
        self.question = replace(self.question, prompt="Which platforms do you play on?",
                                multiple=True)
        review = await self.preview()
        self.assertEqual(review["updates"], ["platform"])
        self.assertEqual(review["additions"], [])
        await native.confirm_native(self.guild, 77, native.native_review_token(review))
        self.assertEqual(self.state.prompts[0].id, prompt_id)
        self.assertEqual(self.state.prompts[0].options[0].id, option_id)
        self.assertEqual(self.state.prompts[0].title, self.question.prompt)
        self.assertFalse(self.state.prompts[0].single_select)

    async def test_external_managed_question_edit_blocks_sync(self):
        await self.publish()
        self.state.prompts[0].title = "External edit"
        with self.assertRaisesRegex(ValueError, "changed or disappeared"):
            await self.preview()
        self.guild.edit_onboarding.assert_awaited_once()

    async def test_disable_only_removes_proven_managed_prompt(self):
        from dataclasses import replace
        await self.publish()
        foreign = discord.OnboardingPrompt(
            type=discord.OnboardingPromptType.multiple_choice, title="External",
            options=[discord.OnboardingPromptOption(title="External", roles=[999])])
        foreign.id, foreign.options[0].id = 400, 401
        self.state.prompts.append(foreign)
        # Keep a different desired question enabled.
        self.question = replace(self.question, key="other", prompt="New question")
        review = await self.preview()
        self.assertEqual(list(review["removals"]), ["platform"])
        await native.confirm_native(self.guild, 77, native.native_review_token(review))
        self.assertEqual(len(self.state.prompts), 2)
        self.assertEqual(self.state.prompts[0].id, 400)
        self.assertEqual(self.state.prompts[1].title, "New question")

    async def test_recovery_not_applied_clears_pending_without_discord_write(self):
        self.guild.edit_onboarding.side_effect = RuntimeError("simulated timeout")
        with self.assertRaises(RuntimeError):
            await self.publish()
        review = await native.preview_native_recovery(self.guild, 77)
        self.assertEqual(review["outcome"], "NOT_APPLIED")
        await native.confirm_native_recovery(self.guild, 77, review)
        self.assertIsNone(native._native_record(self.guild.id))
        self.guild.edit_onboarding.assert_awaited_once()

    async def test_recovery_applied_records_ids_without_replay(self):
        async def applied_then_failed(**kwargs):
            await self.write(**kwargs)
            raise RuntimeError("simulated lost response")
        self.guild.edit_onboarding.side_effect = applied_then_failed
        with self.assertRaises(RuntimeError):
            await self.publish()
        review = await native.preview_native_recovery(self.guild, 77)
        self.assertEqual(review["outcome"], "APPLIED")
        await native.confirm_native_recovery(self.guild, 77, review)
        self.assertEqual(native._native_record(self.guild.id)["managed"]["platform"],
                         self.state.prompts[0].id)
        self.guild.edit_onboarding.assert_awaited_once()

    async def test_additive_undo_restores_exact_previous_state(self):
        before = native._native_snapshot(self.state)
        await self.publish()
        review = await native.preview_native_undo(self.guild, 77)
        self.guild.edit_onboarding.assert_awaited_once()
        await native.confirm_native_undo(self.guild, 77, review)
        self.assertEqual(native._native_snapshot(self.state), before)
        self.assertIsNone(native._native_record(self.guild.id))
        self.assertEqual(self.guild.edit_onboarding.await_count, 2)

    async def test_undo_rejects_drift(self):
        await self.publish()
        review = await native.preview_native_undo(self.guild, 77)
        self.state.prompts[0].title = "External edit"
        with self.assertRaises(ValueError):
            await native.confirm_native_undo(self.guild, 77, review)
        self.guild.edit_onboarding.assert_awaited_once()


class RecommendedOnboardingTests(unittest.IsolatedAsyncioTestCase):
    write = NativeOnboardingTests.write

    def setUp(self):
        NativeOnboardingTests.setUp(self)
        from services import structure_adoption_service as structure, shared_event_category, channel_change_service
        self.category = MagicMock(spec=discord.CategoryChannel)
        self.category.id, self.category.guild = 900, self.guild
        self.category.permissions_for.return_value = discord.Permissions(view_channel=True)
        self.channels[900] = self.category
        names = ("welcome", "rules", "announcements", "choose-your-games",
                 "choose-your-roles", "guide", "looking-for-group")
        self.mapping = {}
        for cid, name in zip(range(200, 207), names):
            self.channels[cid].category_id = 900
            self.channels[cid].topic = None
            self.mapping[cid] = name
            self.store[f"managed_channel:{self.guild.id}:{name}"] = str(cid)
        self.skill_owned = set()
        for item in (
            patch.object(structure, "channel_mapping", side_effect=lambda guild, cid: self.mapping.get(cid)),
            patch.object(structure, "category_mapping", side_effect=lambda guild, cid: "start-here" if cid == 900 else None),
            patch.object(shared_event_category, "owned_ids", side_effect=lambda guild: self.skill_owned),
            patch.object(channel_change_service, "removed", return_value=False),
        ):
            item.start()
            self.addCleanup(item.stop)

    async def test_recommendation_is_read_only_and_publishes_all_qualifying_defaults(self):
        self.store["managed_channel:101:test"] = "900"
        plan = await native.preview_native(self.guild, 77, recommended=True)
        self.assertEqual(plan["channels"], list(range(200, 207)))
        self.assertTrue(plan["recommended"])
        self.guild.edit_onboarding.assert_not_awaited()
        await native.confirm_native(self.guild, 77, native.native_review_token(plan))
        self.assertEqual(self.state.default_channel_ids, set(range(200, 207)))

    async def test_recommendation_rechecks_ownership_before_write(self):
        plan = await native.preview_native(self.guild, 77, recommended=True)
        self.skill_owned.add(206)
        with self.assertRaisesRegex(ValueError, "Recommended channels"):
            await native.confirm_native(self.guild, 77, native.native_review_token(plan))
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_recommendation_never_silently_replaces_existing_defaults(self):
        self.state.default_channel_ids = {999}
        with self.assertRaisesRegex(ValueError, "outside the recommendation"):
            await native.preview_native(self.guild, 77, recommended=True)
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_recommendation_excludes_private_or_conflicting_mapped_channels(self):
        self.channels[206].permissions_for.return_value = discord.Permissions.none()
        with self.assertRaisesRegex(ValueError, "6 public"):
            native.recommended_default_channels(self.guild)
        self.channels[206].permissions_for.return_value = discord.Permissions(view_channel=True)
        self.mapping[206] = "game:1"
        with self.assertRaisesRegex(ValueError, "6 public"):
            native.recommended_default_channels(self.guild)
        self.guild.edit_onboarding.assert_not_awaited()


    async def test_recommendation_adds_only_verified_permanent_voice_defaults(self):
        from services import structure_adoption_service as structure
        parent = MagicMock(spec=discord.CategoryChannel)
        parent.id, parent.guild = 901, self.guild
        parent.permissions_for.return_value = discord.Permissions(view_channel=True)
        self.channels[901] = parent
        self.store["managed_category:101:voice-channels"] = "901"
        for ident, name, key in (
            (910, "🔊 Chill Lounge", "chill-lounge"),
            (911, "😴 AFK", "afk"),
            (912, "➕ Create Voice", "create-voice"),
            (913, "Allgemein", "legacy-voice"),
            (914, "Mavik's Room", "temporary-voice"),
        ):
            room = MagicMock(spec=discord.VoiceChannel)
            room.id, room.guild, room.name, room.category_id = ident, self.guild, name, 901
            room.nsfw = False
            room.permissions_for.return_value = discord.Permissions(view_channel=True, connect=True)
            self.channels[ident] = room
            self.mapping[ident] = key
            self.store[f"managed_channel:101:{key}"] = str(ident)
        with patch.object(structure, "category_mapping",
                          side_effect=lambda guild, cid: {900: "start-here", 901: "voice-channels"}.get(cid)), \
                patch.object(native.db, "get_temp_voice", side_effect=lambda cid: {"id": cid} if cid == 914 else None):
            plan = await native.preview_native(self.guild, 77, recommended=True)
            self.assertEqual(plan["channels"], [*range(200, 207), 910, 911, 912])
            await native.confirm_native(self.guild, 77, native.native_review_token(plan))
            self.assertEqual(self.state.default_channel_ids, {*range(200, 207), 910, 911, 912})
            self.channels[910].permissions_for.return_value = discord.Permissions(view_channel=True, connect=False)
            with self.assertRaisesRegex(ValueError, "outside the recommendation"):
                await native.preview_native(self.guild, 77, recommended=True)
            self.assertNotIn(913, native.recommended_default_channels(self.guild))
            self.assertNotIn(914, native.recommended_default_channels(self.guild))
            self.guild.edit_onboarding.assert_awaited_once()
