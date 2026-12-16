"""Offline manual publishing coverage. No Discord login or scheduled writes."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest

import discord

from database import db
from services import community_publishing as posts
from services.server_service import ServerMessageError
from tests import test_onboarding as fixtures


class Forum(fixtures.FakeForum):
    pass


class PublishingTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        guild = self.guild
        guild.owner_id = 42
        guild.default_role.permissions = discord.Permissions(view_channel=True, read_message_history=True,
                                                             send_messages=True, send_messages_in_threads=True)
        guild.mod.permissions = discord.Permissions(manage_messages=True)
        self.actor = SimpleNamespace(id=50, guild=guild, guild_permissions=guild.mod.permissions, bot=False)
        self.normal = SimpleNamespace(id=51, guild=guild, guild_permissions=discord.Permissions.none(), bot=False)
        guild.me.guild = guild
        guild.members = [self.actor, self.normal]
        guild.sequence += 1
        self.general = Text(guild, 'general', self.community, guild.sequence)
        guild.text_channels.append(self.general)
        from services.community_forums import creation_options
        self.forum = await guild.create_forum('discussions', category=self.community, **creation_options('discussions'))
        self.forum.flags.require_tag = True
        self.forum.create_thread = AsyncMock(return_value=SimpleNamespace(thread=SimpleNamespace(id=500), message=SimpleNamespace(id=500)))
        self.general.send = AsyncMock(return_value=SimpleNamespace(id=501))
        db.set_setting('managed_category:1:community', self.community.id)
        db.set_setting('managed_channel:1:general', self.general.id)
        db.set_setting('managed_channel:1:discussions', self.forum.id)
        self.audit = AsyncMock(return_value=True)
        self.enterContext(patch('services.server_log_service.emit', self.audit))
        # Fresh actor membership and role snapshot are still exercised; the
        # effective permission function is replaced with explicit channel policy.
        def effective(channel, scope, subject):
            if subject.id == guild.id:
                return discord.Permissions(view_channel=not getattr(channel, 'hidden', False))
            if subject.id == guild.me.id:
                return discord.Permissions(view_channel=True, read_message_history=True,
                    send_messages=not getattr(channel, 'bot_denied', False),
                    send_messages_in_threads=not getattr(channel, 'bot_denied', False),
                    create_polls=not getattr(channel, 'poll_denied', False))
            result = discord.Permissions(view_channel=not getattr(channel, 'actor_hidden', False),
                                         read_message_history=True)
            result.manage_messages = subject.guild_permissions.manage_messages
            return result
        self.enterContext(patch.object(posts, '_effective', side_effect=effective))

    async def test_publish_text_and_forum_and_prevent_double_confirmation(self):
        tag = self.forum.available_tags[0]
        link, audited = await posts.publish(self.guild, self.actor.id, self.forum.id, 100, 'Hello', 'Gaming night', (tag.id,))
        self.assertTrue(audited)
        self.assertEqual(link, 'https://discord.com/channels/1/500/500')
        kwargs = self.forum.create_thread.await_args.kwargs
        self.assertEqual(kwargs['applied_tags'], [tag])
        self.assertFalse(kwargs['allowed_mentions'].everyone)
        self.assertFalse(kwargs['allowed_mentions'].users)
        with self.assertRaisesRegex(ServerMessageError, 'already used'):
            await posts.publish(self.guild, self.actor.id, self.forum.id, 100, 'Hello', 'Gaming night', (tag.id,))
        self.forum.create_thread.assert_awaited_once()
        self.assertIn('"state": "published"', db.get_setting('community_publish:1:100'))
        link, _ = await posts.publish(self.guild, self.actor.id, self.general.id, 101, 'A message')
        self.assertTrue(link.endswith('/501'))
        self.general.send.assert_awaited_once()
        self.assertEqual(self.audit.await_count, 2)

    async def test_revocation_private_destination_invalid_tags_and_bot_denial(self):
        tag = self.forum.available_tags[0]
        await posts.destination(self.guild, self.actor.id, self.forum.id)
        self.actor.guild_permissions = discord.Permissions.none()
        with self.assertRaisesRegex(ServerMessageError, 'moderator'):
            await posts.publish(self.guild, self.actor.id, self.forum.id, 110, 'Hello', 'Title', (tag.id,))
        self.actor.guild_permissions = discord.Permissions(manage_messages=True)
        with self.assertRaisesRegex(ServerMessageError, 'moderator'):
            await posts.destination(self.guild, self.normal.id, self.forum.id)
        self.forum.hidden = True
        with self.assertRaisesRegex(ServerMessageError, 'Private'):
            await posts.destination(self.guild, self.actor.id, self.forum.id)
        self.forum.hidden = False
        self.forum.bot_denied = True
        with self.assertRaisesRegex(ServerMessageError, 'Send Messages'):
            await posts.destination(self.guild, self.actor.id, self.forum.id)
        self.forum.bot_denied = False
        tag.moderated = True
        for ids in ((), (tag.id,), (999999,)):
            with self.assertRaises(ServerMessageError):
                await posts.publish(self.guild, self.actor.id, self.forum.id, 110, 'Hello', 'Title', ids)
        self.forum.create_thread.assert_not_awaited()
        self.assertIsNone(db.get_setting('community_publish:1:110'))

    async def test_ambiguous_delivery_is_reserved_and_never_automatically_retried(self):
        self.general.send.side_effect = TimeoutError()
        with self.assertRaisesRegex(ServerMessageError, 'do not retry blindly'):
            await posts.publish(self.guild, self.actor.id, self.general.id, 120, 'Hello')
        self.assertIn('"state": "reserved"', db.get_setting('community_publish:1:120'))
        with self.assertRaisesRegex(ServerMessageError, 'already used'):
            await posts.publish(self.guild, self.actor.id, self.general.id, 120, 'Hello')
        self.general.send.assert_awaited_once()
        self.audit.assert_not_awaited()

    async def test_unsupported_and_foreign_resource_refused(self):
        room = self.guild.add_channel('unsupported', self.community)
        with self.assertRaisesRegex(ServerMessageError, 'public text'):
            await posts.destination(self.guild, self.actor.id, room.id)
        self.forum.guild = SimpleNamespace(id=2)
        with self.assertRaisesRegex(ServerMessageError, 'identity'):
            await posts.destination(self.guild, self.actor.id, self.forum.id)
        self.forum.create_thread.assert_not_awaited()

    async def test_current_unmapped_public_text_and_native_poll(self):
        guild = self.guild
        guild.sequence += 1
        room = Text(guild, 'new-public-chat', self.community, guild.sequence)
        guild.text_channels.append(room)
        room.send = AsyncMock(return_value=SimpleNamespace(id=600))
        draft = posts.PollDraft('Which game?', ('ARAM', 'Party Games'), 24, True)
        link, _ = await posts.publish(guild, self.actor.id, room.id, 130, '', poll=draft, expected_forum=False)
        self.assertTrue(link.endswith(f'/{room.id}/600'))
        payload = room.send.await_args.kwargs
        self.assertIsInstance(payload['poll'], discord.Poll)
        self.assertNotIn('content', payload)
        self.assertEqual(len(payload['poll'].answers), 2)
        room.poll_denied = True
        with self.assertRaisesRegex(ServerMessageError, 'Create Polls'):
            await posts.publish(guild, self.actor.id, room.id, 131, '', poll=draft)
        self.assertIsNone(db.get_setting('community_publish:1:131'))
        room.send.assert_awaited_once()

    async def test_existing_public_forum_thread_keeps_current_destination(self):
        guild = self.guild
        guild.sequence += 1
        thread = Thread(guild, 'Existing discussion', self.community, guild.sequence)
        thread.parent_id = self.forum.id
        guild.text_channels.append(thread)
        thread.send = AsyncMock(return_value=SimpleNamespace(id=601))
        target = await posts.destination(guild, self.actor.id, thread.id)
        self.assertFalse(target.forum)
        link, _ = await posts.publish(guild, self.actor.id, thread.id, 140, 'A reply', expected_forum=False)
        self.assertTrue(link.endswith(f'/{thread.id}/601'))
        thread.send.assert_awaited_once()
        self.forum.create_thread.assert_not_awaited()
        thread.archived = True
        with self.assertRaisesRegex(ServerMessageError, 'open public threads'):
            await posts.destination(guild, self.actor.id, thread.id)
        thread.archived = False
        thread.type = discord.ChannelType.private_thread
        with self.assertRaisesRegex(ServerMessageError, 'open public threads'):
            await posts.destination(guild, self.actor.id, thread.id)

    async def test_command_binds_current_chat_without_selector(self):
        from cogs.community_publishing import open_post, PostModal, PollModal
        response = SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock())
        interaction = SimpleNamespace(guild=self.guild, guild_id=self.guild.id,
            channel=self.general, channel_id=self.general.id, user=self.actor, response=response)
        await open_post(interaction)
        modal = response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, PostModal)
        self.assertEqual(modal.channel_id, self.general.id)
        self.assertFalse(modal.forum)
        await open_post(interaction, poll=True)
        self.assertIsInstance(response.send_modal.await_args.args[0], PollModal)
        self.assertEqual(response.send_modal.await_args.args[0].channel_id, self.general.id)
        await open_post(interaction, self.forum)
        self.assertTrue(response.send_modal.await_args.args[0].forum)
        self.assertEqual(response.send_modal.await_args.args[0].channel_id, self.forum.id)
        self.assertEqual(response.send_modal.await_count, 3)

    async def test_native_poll_preview_uses_real_line_breaks(self):
        from cogs.community_publishing import PostReview
        target = await posts.destination(self.guild, self.actor.id, self.general.id)
        draft = posts.PollDraft('Which game?', ('ARAM', 'Party Games'), 24, True)
        view = PostReview(self.guild.id, self.actor.id, self.general.id, 150,
                          target, '', '', poll=draft)
        self.assertEqual(view.preview().description,
                         'Which game?\n\n1. ARAM\n2. Party Games\n\nDuration: 24 h · Multiple answers')
        view.stop()
        self.general.send.assert_not_awaited()

    async def test_poll_validation_and_forum_starter_rejection(self):
        draft = posts.PollDraft('Question?', ('A', 'B'), 24)
        with self.assertRaisesRegex(ServerMessageError, 'Create Polls'):
            await posts.publish(self.guild, self.actor.id, self.forum.id, 132, '', poll=draft)
        for invalid in (posts.PollDraft('Q', ('A',)), posts.PollDraft('Q', ('A', 'a')),
                        posts.PollDraft('Q', ('A', 'B'), 169)):
            with self.assertRaises(ServerMessageError):
                await posts.publish(self.guild, self.actor.id, self.general.id, 133, '', poll=invalid)
        self.general.send.assert_not_awaited()
        self.forum.create_thread.assert_not_awaited()


class Text(fixtures.FakeChannel):
    __class__ = discord.TextChannel


class Thread(fixtures.FakeChannel):
    __class__ = discord.Thread
    type = discord.ChannelType.public_thread
    archived = False
    locked = False
