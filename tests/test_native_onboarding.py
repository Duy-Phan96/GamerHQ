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
