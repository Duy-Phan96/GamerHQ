"""Move Conversation (#658): copy, verify, delete. Offline, no Discord login."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest

import discord

from cogs import move_conversation as ui
from database import db
from services import move_conversation as moving
from services.server_service import ServerMessageError
from tests import test_community_publishing as publishing
from tests.test_onboarding import missing

START = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


def http_error():
    return discord.Forbidden(SimpleNamespace(status=403, reason='Forbidden'), 'denied')


class File:
    def __init__(self, ident, size=10):
        self.id, self.filename, self.size, self.description = ident, f'{ident}.png', size, None
        self.read = AsyncMock(return_value=b'x' * size)

    def is_spoiler(self):
        return False


class Message:
    def __init__(self, channel, ident, content, *, bot=False, name='Mika', files=(), reply=None, author_id=70):
        self.channel, self.id, self.content = channel, ident, content
        self.author = SimpleNamespace(id=author_id, bot=bot, display_name=name,
                                      display_avatar=SimpleNamespace(url='https://cdn.example/a.png'))
        self.type = discord.MessageType.reply if reply else discord.MessageType.default
        self.reference = SimpleNamespace(message_id=reply, channel_id=channel.id) if reply else None
        self.attachments, self.embeds, self.stickers, self.components = list(files), [], [], []
        self.webhook_id = self.poll = self.edited_at = None
        self.pinned = False
        self.flags = SimpleNamespace(has_thread=False, voice=False)
        self.created_at = START + timedelta(minutes=ident % 100)
        self.jump_url = f'https://discord.com/channels/1/{channel.id}/{ident}'
        self.fail_delete = False

    async def delete(self):
        if self.fail_delete:
            raise http_error()
        if self.channel.store.pop(self.id, None) is None:
            raise missing()


class MoveTests(unittest.IsolatedAsyncioTestCase):
    setUp = publishing.PublishingTests.setUp

    async def asyncSetUp(self):
        await publishing.PublishingTests.asyncSetUp(self)
        guild = self.guild
        guild.filesize_limit = 10 * 1024 * 1024
        self.other = publishing.Text(guild, 'gaming-chat', self.community, 900)
        guild.text_channels.append(self.other)
        self.events = []
        for channel in (self.general, self.other):
            self.prepare(channel)
        self.forum.is_nsfw = lambda: False
        self.forum.flags.require_tag = True
        self.topics = []

        async def create_thread(**kwargs):
            topic = publishing.Thread(guild, kwargs['name'], self.community, 2000)
            self.prepare(topic)
            topic.delete = AsyncMock()
            self.topics.append((topic, kwargs))
            starter = await topic.send(embed=kwargs['embed'], files=kwargs['files'], allowed_mentions=kwargs['allowed_mentions'])
            return SimpleNamespace(thread=topic, message=starter)
        self.forum.create_thread = create_thread
        self.bot_rights = discord.Permissions(manage_messages=True, embed_links=True, attach_files=True)
        self.enterContext(patch.object(moving, '_rights', side_effect=lambda channel, member:
            self.bot_rights if member is guild.me else member.guild_permissions))
        self.first = self.add(1001, 'I love anime', files=[File(5)])
        self.unrelated = self.add(1002, 'Hello, I am new here', name='Newbie', author_id=71)
        self.last = self.add(1003, 'Me too @everyone', name='Rin', author_id=72, reply=1001)

    def prepare(self, channel):
        channel.store, channel.sent, channel.break_at = {}, [], None
        channel.is_nsfw = lambda: False

        async def send(content=None, *, embed=None, files=(), allowed_mentions=None):
            if channel.break_at is not None and len(channel.sent) >= channel.break_at:
                raise http_error()
            self.assertFalse(allowed_mentions.everyone or allowed_mentions.users or allowed_mentions.roles)
            copy = Message(channel, 5000 + channel.id * 10 + len(channel.sent), content or '', bot=True)
            copy.embeds = [embed] if embed else []
            copy.attachments = [SimpleNamespace(size=len(item.fp.read())) for item in files]
            channel.store[copy.id] = copy
            channel.sent.append(copy)
            self.events.append('send')
            return copy

        async def fetch_message(ident):
            if ident not in channel.store:
                raise missing()
            return channel.store[ident]

        async def history(*, after, limit, oldest_first):
            for ident in sorted(channel.store):
                if ident > after.id and limit:
                    limit -= 1
                    yield channel.store[ident]
        channel.send, channel.fetch_message, channel.history = send, fetch_message, history

    def add(self, ident, content, **kwargs):
        message = Message(self.general, ident, content, **kwargs)
        self.general.store[ident] = message
        return message

    async def move(self, messages, destination=None, operation=1, **kwargs):
        return await moving.move(self.guild, self.actor.id, self.general.id, messages,
                                 (destination or self.other).id, operation, **kwargs)

    def records(self):
        with db.connect() as conn:
            return [row[0] for row in conn.execute("SELECT value FROM settings WHERE key LIKE 'move_conversation:%'")]

    async def test_moves_a_mixed_selection_and_keeps_unrelated_messages(self):
        result = await self.move([self.last, self.first])
        first, last = self.other.sent
        self.assertEqual(first.embeds[0].description, 'I love anime')
        self.assertEqual(first.embeds[0].author.name, 'Mika')
        self.assertEqual(first.embeds[0].timestamp, self.first.created_at)
        self.assertEqual(len(first.attachments), 1)
        self.assertIn(first.jump_url, last.embeds[0].fields[0].value)   # the reply points to the new copy
        self.assertNotIn(1001, self.general.store)
        self.assertIn(1002, self.general.store)
        self.assertEqual(result.link, first.jump_url)
        self.assertIn(f'<#{self.other.id}>', self.general.sent[0].content)
        self.assertEqual(len(self.general.sent), 1)
        self.assertEqual(self.records(), [])
        self.assertNotIn('anime', str(self.audit.await_args))

    async def test_new_forum_topic_needs_title_and_tag(self):
        tag = self.forum.available_tags[0]
        for title, tags in (('', (tag.id,)), ('Anime Discussion', ())):
            with self.assertRaises(ServerMessageError):
                await self.move([self.first], self.forum, title=title, tag_ids=tags)
        self.assertEqual(self.topics, [])
        await self.move([self.first, self.last], self.forum, title='Anime Discussion', tag_ids=(tag.id,))
        (topic, kwargs), = self.topics
        self.assertEqual((kwargs['name'], kwargs['applied_tags']), ('Anime Discussion', [tag]))
        self.assertEqual(len(topic.sent), 2)
        self.assertEqual(list(self.general.store)[0], 1002)

    async def test_a_failed_copy_removes_the_copies_and_keeps_every_original(self):
        self.other.break_at = 1
        with self.assertRaisesRegex(ServerMessageError, 'All original messages are still here'):
            await self.move([self.first, self.last])
        self.assertEqual(self.other.store, {})
        self.assertEqual(set(self.general.store), {1001, 1002, 1003})
        self.assertEqual(self.records(), [])
        self.other.break_at = None
        await self.move([self.first, self.last], operation=2)

    async def test_incomplete_copy_edit_during_the_move_and_lost_rights_never_delete(self):
        tag = self.forum.available_tags[0]
        with patch.object(moving, '_matches', return_value=False), self.assertRaisesRegex(ServerMessageError, 'not complete'):
            await self.move([self.first], self.forum, title='Anime', tag_ids=(tag.id,))
        self.topics[0][0].delete.assert_awaited_once()
        original = moving._matches

        def edited(copy, message):
            self.general.store[1001] = Message(self.general, 1001, 'edited')
            return original(copy, message)
        with patch.object(moving, '_matches', side_effect=edited), self.assertRaisesRegex(ServerMessageError, 'changed'):
            await self.move([self.first])
        self.general.store[1001] = self.first

        def revoked(copy, message):
            self.actor.guild_permissions = discord.Permissions.none()
            return original(copy, message)
        with patch.object(moving, '_matches', side_effect=revoked), self.assertRaisesRegex(ServerMessageError, 'moderator'):
            await self.move([self.first])
        self.assertIn(1001, self.general.store)
        self.assertEqual(self.other.store, {})

    async def test_partial_deletion_is_reported_and_blocks_a_second_copy(self):
        self.last.fail_delete = True
        result = await self.move([self.first, self.last])
        self.assertEqual(result.remaining, [self.last.jump_url])
        with self.assertRaisesRegex(ServerMessageError, 'already copied'):
            await self.move([self.last], operation=2)
        self.assertEqual(len(self.other.sent), 2)

    async def test_running_move_blocks_and_an_interrupted_one_expires(self):
        moving._claim(1, 77, [1001], self.other.id)
        with self.assertRaisesRegex(ServerMessageError, 'already being moved'):
            await self.move([self.first])
        with patch.object(moving, 'STALE_AFTER', -1):
            await self.move([self.first], operation=2)

    async def test_refuses_private_same_and_age_restricted_destinations_and_missing_rights(self):
        with self.assertRaisesRegex(ServerMessageError, 'different channel'):
            await self.move([self.first], self.general)
        self.other.hidden = True
        with self.assertRaisesRegex(ServerMessageError, 'Private'):
            await self.move([self.first])
        self.other.hidden = False
        self.general.is_nsfw = lambda: True
        with self.assertRaisesRegex(ServerMessageError, 'age-restricted'):
            await self.move([self.first])
        self.general.is_nsfw = lambda: False
        with self.assertRaisesRegex(ServerMessageError, 'moderator'):
            await moving.move(self.guild, self.normal.id, self.general.id, [self.first], self.other.id, 3)
        self.bot_rights = discord.Permissions(embed_links=True, attach_files=True)
        with self.assertRaisesRegex(ServerMessageError, 'Manage Messages'):
            await self.move([self.first])
        db.set_setting('managed_channel:1:counting', self.general.id)
        with self.assertRaisesRegex(ServerMessageError, 'minigame'):
            await self.move([self.first])
        self.assertEqual(self.events, [])

    async def test_list_starts_at_the_message_and_leaves_out_what_would_lose_content(self):
        self.add(1004, 'bot', bot=True)
        self.add(1005, '')
        self.add(1006, 'pinned').pinned = True
        for ident in range(1110, 1140):
            self.add(ident, 'later')
        listing = await moving.candidates(self.guild, self.actor.id, self.general.id, 1002)
        self.assertEqual([row.id for row in listing.messages[:3]], [1002, 1003, 1110])
        self.assertEqual(sum(listing.skipped.values()), 3)
        self.assertEqual(len(listing.messages) + 3, moving.LIMIT)
        self.assertTrue(listing.more)
        with self.assertRaisesRegex(ServerMessageError, 'posted by a bot'):
            await moving.candidates(self.guild, self.actor.id, self.general.id, 1004)

    def interaction(self, user=None):
        response = SimpleNamespace(done=False)
        response.is_done = lambda: response.done
        for name in ('send_message', 'edit_message', 'defer', 'send_modal'):
            setattr(response, name, AsyncMock())
        return SimpleNamespace(id=9, guild=self.guild, guild_id=1, user=user or self.actor, response=response,
                               edit_original_response=AsyncMock(), followup=SimpleNamespace(send=AsyncMock()))

    async def test_panel_guides_to_one_confirming_click(self):
        with patch('services.community_publishing.can_open', side_effect=lambda guild, user: user is self.actor):
            denied = self.interaction(self.normal)
            await ui.open_move(denied, self.first)
            self.assertIn('Moderator', denied.response.send_message.await_args.args[0])
            actor = self.interaction()
            await ui.open_move(actor, self.first)
            view = actor.edit_original_response.await_args.kwargs['view']
            self.assertEqual((view.confirm.label, view.confirm.disabled), ('Move 1 Message', True))
            await view.select_all.callback(self.interaction())
            self.assertEqual(view.confirm.label, 'Move 3 Messages')
            view.target = await moving.target(self.guild, self.actor.id, self.general, self.forum.id)
            view.rebuild()
            self.assertIn('Topic Title', view.missing())
            view.topic = 'Anime'
            view.rebuild()
            self.assertIn('tag', view.missing())
            view.tag_ids = (self.forum.available_tags[0].id,)
            view.rebuild()
            self.assertFalse(view.confirm.disabled)
            self.assertFalse(await view.interaction_check(self.interaction(self.normal)))
            click = self.interaction()
            await view.confirm.callback(click)
            self.assertIn('3 message(s) moved', click.edit_original_response.await_args.kwargs['content'])
            self.assertFalse(await view.interaction_check(self.interaction()))

    async def test_command_is_a_moderator_message_menu_and_does_not_break_the_command_inventory(self):
        from services.health_service import command_inventory
        client = discord.Client(intents=discord.Intents.none())
        tree = discord.app_commands.CommandTree(client)
        cog = ui.MoveConversation(SimpleNamespace(tree=tree))
        await cog.cog_load()
        menu, = tree.get_commands()
        self.assertEqual(menu.default_permissions, discord.Permissions(manage_messages=True))
        self.assertTrue(menu.guild_only)
        self.assertEqual(command_inventory(SimpleNamespace(tree=tree), None)[0][0], 'Move Conversation')
        await cog.cog_unload()
        self.assertEqual(tree.get_commands(), [])


if __name__ == '__main__':
    unittest.main()
