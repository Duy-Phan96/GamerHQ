"""New public channels become Discord default channels (owner wish 2026-12-20)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from services import member_onboarding_service as native
from services import bot_posts


def channel(cid, kind=discord.TextChannel, name=None):
    result = MagicMock(spec=kind)
    result.id, result.name = cid, name or f"c{cid}"
    return result


class AddDefaultChannelsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.prompt = SimpleNamespace(type=discord.OnboardingPromptType.multiple_choice, title="Q",
                                      single_select=False, required=False, in_onboarding=True, options=[])
        self.state = SimpleNamespace(enabled=True, mode=discord.OnboardingMode.default,
                                     default_channel_ids={1, 2}, prompts=[self.prompt])
        self.known = {}
        self.guild = SimpleNamespace(id=5, default_role=object(), get_channel=lambda cid: self.known.get(cid),
                                     get_role=lambda rid: object() if rid in (10, 11) else None)
        self.guild.onboarding = AsyncMock(side_effect=lambda: self.state)
        self.guild.edit_onboarding = AsyncMock(side_effect=self.write)
        self.store = {}
        p = patch.object(native.db, "get_setting", side_effect=self.store.get)
        p.start()
        self.addCleanup(p.stop)

    async def write(self, *, prompts, default_channels, reason):
        self.state = SimpleNamespace(enabled=self.state.enabled, mode=self.state.mode,
                                     default_channel_ids={c.id for c in default_channels}, prompts=prompts)
        return self.state

    async def run_add(self, candidates):
        changed, failed = [], []
        with patch.object(native, "public_core_channels", return_value=candidates):
            await native.add_new_default_channels(self.guild, changed, failed)
        return changed, failed

    async def test_adds_new_text_and_forum_channels_without_removing(self):
        changed, failed = await self.run_add([channel(2), channel(3), channel(4, discord.ForumChannel, "discussions")])
        self.assertEqual(failed, [])
        self.assertEqual(self.state.default_channel_ids, {1, 2, 3, 4})
        self.assertEqual(self.state.prompts, [self.prompt])
        self.assertIn("#discussions", changed[0])
        kwargs = self.guild.edit_onboarding.await_args.kwargs
        self.assertNotIn("enabled", kwargs)
        self.assertNotIn("mode", kwargs)

    async def test_preview_names_missing_channels_so_apply_stays_available(self):
        async def preview(candidates):
            with patch.object(native, "public_core_channels", return_value=candidates):
                return await native.pending_default_channels(self.guild)
        self.assertEqual(await preview([channel(2), channel(3, name="counting")]),
                         ["New default channels for new members: #counting"])
        self.assertEqual(await preview([channel(2)]), [])
        self.state.enabled = False
        self.assertEqual(await preview([channel(3)]), [])
        self.state.enabled = True
        with patch.object(native, "_native_record", return_value={"state": "pending"}):
            self.assertEqual(await preview([channel(3)]), [])
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_missing_channel_alone_enables_apply_template(self):
        from services import server_templates
        draft = {"structure": {"rows": [{"name": "choose-your-roles"}]}, "follow_up": []}
        with patch.object(native, "public_core_channels", return_value=[channel(3, name="counting")]), \
                patch.object(server_templates, "counts", return_value={"Will create": 0, "Will reuse": 0}):
            await server_templates.add_onboarding_follow_up(self.guild, draft)
            self.assertTrue(server_templates.can_apply(draft))
        self.guild.onboarding.side_effect = discord.DiscordException
        draft["follow_up"] = []
        await server_templates.add_onboarding_follow_up(self.guild, draft)
        self.assertEqual(draft["follow_up"], [])

    async def test_default_channel_hidden_from_everyone_no_longer_blocks_the_update(self):
        for cid, visible in ((1, True), (2, False)):
            self.known[cid] = channel(cid)
            self.known[cid].permissions_for.return_value = discord.Permissions(view_channel=visible)
        changed, failed = await self.run_add([channel(3)])
        self.assertEqual(failed, [])
        self.assertEqual(self.state.default_channel_ids, {1, 3})
        self.assertIn("#c3", changed[0])
        self.assertIn("cannot see them: #c2", changed[1])

    async def test_deleted_roles_in_answers_no_longer_block_the_update(self):
        def option(title, roles, channels=()):
            return SimpleNamespace(title=title, description=None, emoji=None,
                                   role_ids=set(roles), channel_ids=set(channels))
        self.prompt.options = [option("Alive", {10}), option("Gone", {99}), option("Partly", {11, 99}),
                               option("Channel", {99}, {1})]
        changed, failed = await self.run_add([channel(3)])
        self.assertEqual(failed, [])
        self.assertEqual([(o.title, o.role_ids) for o in self.state.prompts[0].options],
                         [("Alive", {10}), ("Partly", {11}), ("Channel", set())])
        self.assertIn("deleted roles from the answers: Gone, Partly, Channel", changed[1])

    async def test_nothing_new_writes_nothing(self):
        changed, failed = await self.run_add([channel(1), channel(2)])
        self.assertEqual((changed, failed), ([], []))
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_disabled_onboarding_is_left_alone(self):
        self.state.enabled = False
        changed, failed = await self.run_add([channel(3)])
        self.assertEqual((changed, failed), ([], []))
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_pending_owner_publication_blocks(self):
        with patch.object(native, "_native_record", return_value={"state": "pending"}):
            changed, failed = await self.run_add([channel(3)])
        self.assertEqual(changed, [])
        self.assertIn("unconfirmed", failed[0])
        self.guild.edit_onboarding.assert_not_awaited()

    async def test_errors_are_reported_not_raised(self):
        self.guild.edit_onboarding.side_effect = RuntimeError("boom")
        changed, failed = await self.run_add([channel(3)])
        self.assertEqual(changed, [])
        self.assertEqual(len(failed), 1)

    async def test_discord_rejection_names_the_reason(self):
        response = SimpleNamespace(status=400, reason="Bad Request")
        self.guild.edit_onboarding.side_effect = discord.HTTPException(
            response, {"code": 50035, "message": "Invalid Form Body"})
        with self.assertLogs("services.member_onboarding_service", "WARNING"):
            changed, failed = await self.run_add([channel(3)])
        self.assertEqual(changed, [])
        self.assertIn("50035: Invalid Form Body", failed[0])


class ReleasePostNewChannelsTests(unittest.TestCase):
    def test_front_matter_lists_new_channels_with_hint(self):
        post = bot_posts.parse("---\nnew_channels: discussions, #hobbies, bad name!\n---\n# T\n\n## Community\nHi",
                               "release-x")
        self.assertEqual(post.new_channels, ("discussions", "hobbies"))
        text = bot_posts.new_channels_text(post)
        self.assertIn("{discussions} · {hobbies}", text)
        self.assertIn("Show All Channels", text)

    def test_without_front_matter_nothing_is_added(self):
        post = bot_posts.parse("# T\n\nHi", "release-x")
        self.assertEqual(bot_posts.new_channels_text(post), "")
