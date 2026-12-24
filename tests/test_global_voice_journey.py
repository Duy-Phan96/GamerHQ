"""Stateful offline regression tests for the Core Create Voice journey."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.voice import VoiceGenerator
from services import temp_voice_service as voice
from database import db


class GlobalVoiceJourneyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = {'managed_category:10:voice-channels': '20',
                         'managed_channel:10:create-voice': '21'}
        self.rooms = {}
        self.channels = {}
        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id = 10
        self.guild.me = MagicMock(spec=discord.Member)
        self.guild.me.id = 99
        self.guild.me.guild = self.guild
        self.guild.me.guild_permissions = discord.Permissions.all()
        self.parent = MagicMock(spec=discord.CategoryChannel)
        self.parent.id, self.parent.guild, self.parent.name = 20, self.guild, 'Voice Channels'
        self.parent.overwrites = {}
        self.parent.permissions_for.return_value = discord.Permissions.all()
        self.guild.categories = [self.parent]
        self.generator = self.make_channel(21, 'Renamed Join to Create')
        self.parent.voice_channels = [self.generator]
        self.channels[20] = self.parent
        self.guild.get_channel.side_effect = self.channels.get
        self.guild.fetch_channel = AsyncMock(side_effect=lambda cid: self.channels[cid])
        self.guild.create_voice_channel = AsyncMock(side_effect=self.create_channel)
        self.cog = VoiceGenerator(SimpleNamespace())
        for patcher in (
            patch.object(db, 'get_setting', side_effect=self.settings.get),
            patch.object(db, 'set_setting', side_effect=self.settings.__setitem__),
            patch.object(db, 'get_temp_voice_ids', side_effect=lambda: list(self.rooms)),
            patch.object(db, 'get_area_games', return_value=[]),
            patch.object(db, 'get_streamer_profile_by_create_voice', return_value=None),
            patch.object(db, 'get_temp_voice', side_effect=self.rooms.get),
            patch.object(db, 'add_temp_voice', side_effect=self.store_room),
            patch.object(db, 'remove_temp_voice', side_effect=lambda cid: self.rooms.pop(cid, None)),
            patch.object(voice, 'resolve_music_role', return_value=(None, None)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_channel(self, cid, name):
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.name, channel.guild = cid, name, self.guild
        channel.category, channel.category_id = self.parent, self.parent.id
        channel.members = []
        channel.permissions_for.return_value = discord.Permissions.all()
        channel.delete = AsyncMock()
        self.channels[cid] = channel
        return channel

    async def create_channel(self, *, name, category, overwrites, reason):
        channel = self.make_channel(100 + len(self.rooms), name)
        channel.overwrites = overwrites
        return channel

    def store_room(self, cid, host_id, game_id):
        self.rooms[cid] = dict(channel_id=cid, host_id=host_id, game_id=game_id)

    def member(self, uid):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.display_name = uid, self.guild, False, f'Member {uid}'
        member.voice = SimpleNamespace(channel=self.generator)
        async def move(channel, **kwargs):
            member.voice = SimpleNamespace(channel=channel)
        member.move_to = AsyncMock(side_effect=move)
        return member

    async def join(self, member):
        member.voice = SimpleNamespace(channel=self.generator)
        await self.cog.on_voice_state_update(member, SimpleNamespace(channel=None), member.voice)

    async def test_mapped_renamed_generator_creates_distinct_rooms_for_two_members(self):
        one, two = self.member(1), self.member(2)
        await self.join(one)
        await self.join(two)
        self.assertEqual(self.guild.create_voice_channel.await_count, 2)
        self.assertNotEqual(one.voice.channel.id, two.voice.channel.id)
        self.assertEqual({row['host_id'] for row in self.rooms.values()}, {1, 2})
        for member in (one, two):
            own = member.voice.channel.overwrites[member]
            self.assertTrue(own.connect)
            self.assertFalse(own.manage_channels)
            self.assertFalse(own.move_members)
        first = one.voice.channel
        first.members = []
        await voice.empty_cleanup(first)
        first.delete.assert_awaited_once()
        self.assertNotIn(first.id, self.rooms)
        self.assertIn(two.voice.channel.id, self.rooms)

    async def test_failed_move_retry_reuses_confirmed_room_without_second_create(self):
        member = self.member(1)
        member.move_to.side_effect = TimeoutError
        await self.join(member)
        self.assertEqual(len(self.rooms), 1)
        room_id = next(iter(self.rooms))
        member.move_to.side_effect = None
        await self.join(member)
        self.guild.create_voice_channel.assert_awaited_once()
        self.assertEqual(member.move_to.await_args.args[0].id, room_id)

    async def test_departure_during_create_never_forces_member_back(self):
        member = self.member(1)
        async def departed(**kwargs):
            room = await self.create_channel(**kwargs)
            member.voice = None
            return room
        self.guild.create_voice_channel.side_effect = departed
        await self.join(member)
        member.move_to.assert_not_awaited()
        self.assertEqual(len(self.rooms), 1)

    async def test_uncertain_create_is_not_repeated(self):
        member = self.member(1)
        self.guild.create_voice_channel.side_effect = TimeoutError
        await self.join(member)
        await self.join(member)
        self.guild.create_voice_channel.assert_awaited_once()
        self.assertEqual(self.settings['temp_voice_creation:10:1:0'], '21')
        member.move_to.assert_not_awaited()

    async def test_streamer_generator_makes_private_rooms_next_to_a_public_one(self):
        self.settings.update({'streamer_area:10': '1', 'managed_category:10:streamers': '30',
                              'managed_channel:10:streamer-create-voice': '31'})
        streamers = MagicMock(spec=discord.CategoryChannel)
        streamers.id, streamers.guild, streamers.name, streamers.overwrites = 30, self.guild, 'STREAMERS', {}
        streamers.permissions_for.return_value = discord.Permissions.all()
        self.channels[30] = streamers
        entry = self.make_channel(31, '➕ Create Streamer Voice')
        entry.category, entry.category_id = streamers, 30
        everyone, role = MagicMock(spec=discord.Role), MagicMock(spec=discord.Role)
        entry.overwrites = {everyone: discord.PermissionOverwrite(view_channel=False, connect=False),
                            role: discord.PermissionOverwrite(view_channel=True, connect=True, speak=True)}
        member = self.member(1)
        await self.join(member)  # The public room stays its own area.
        public = member.voice.channel

        async def join_streamer():
            member.voice = SimpleNamespace(channel=entry)
            await self.cog.on_voice_state_update(member, SimpleNamespace(channel=None), member.voice)
        await join_streamer()
        room = member.voice.channel
        self.assertNotEqual(room.id, public.id)
        self.assertIs(room.overwrites[everyone].view_channel, False)
        self.assertIs(room.overwrites[role].connect, True)
        self.assertIs(room.overwrites[member].manage_channels, False)
        self.assertEqual(self.guild.create_voice_channel.await_args.kwargs['category'], streamers)
        room.category_id = 30
        await join_streamer()
        self.assertEqual(member.voice.channel.id, room.id)
        self.assertEqual(self.guild.create_voice_channel.await_count, 2)
        await voice.empty_cleanup(room)
        self.assertEqual(self.settings[f'temp_voice_streamer:{room.id}'], '')

    async def test_stale_mapping_does_not_fall_back_to_similar_name(self):
        self.generator.name = 'Create Voice'
        self.settings['managed_channel:10:create-voice'] = '999'
        channel, reason = voice.global_generator(self.guild)
        self.assertIsNone(channel)
        self.assertIn('binding', reason)
        await self.join(self.member(1))
        self.guild.create_voice_channel.assert_not_awaited()

    async def test_permission_blocker_is_shared_with_creation_check(self):
        self.guild.me.guild_permissions.move_members = False
        reason = voice.creation_issue(self.guild, self.generator)
        self.assertIn('Move Members', reason)
        member = self.member(1)
        await self.join(member)
        self.guild.create_voice_channel.assert_not_awaited()
        member.move_to.assert_not_awaited()


    async def test_voice_invite_notifies_without_changing_permissions(self):
        owner, target = self.member(1), self.member(2)
        owner.roles = target.roles = []
        self.guild.owner_id = 99
        self.guild.name = 'Synthetic guild'
        self.guild.get_member.side_effect = {1: owner, 2: target}.get
        await self.join(owner)
        room = owner.voice.channel
        room.overwrites_for.side_effect = lambda member: room.overwrites.get(member, discord.PermissionOverwrite())
        room.set_permissions = AsyncMock()
        target.send = AsyncMock()
        with patch.dict(voice._invite_cooldowns, {}, clear=True):
            result = await voice.act(self.guild, owner, room.id, 'invite', target.id)
            self.assertIn('sent', result)
            self.assertIn(f'https://discord.com/channels/{self.guild.id}/{room.id}', target.send.await_args.args[0])
            room.set_permissions.assert_not_awaited()
            with self.assertRaisesRegex(ValueError, 'wait'):
                await voice.act(self.guild, owner, room.id, 'invite', target.id)
            target.send.assert_awaited_once()

    async def test_voice_block_and_unblock_preserve_original_permissions(self):
        owner, target, outsider = self.member(1), self.member(2), self.member(3)
        owner.roles = target.roles = outsider.roles = []
        self.guild.owner_id = 99
        self.guild.get_member.side_effect = {1: owner, 2: target, 3: outsider}.get
        await self.join(owner)
        room = owner.voice.channel
        room.overwrites[target] = discord.PermissionOverwrite(speak=False)
        room.overwrites_for.side_effect = lambda member: discord.PermissionOverwrite.from_pair(
            *room.overwrites.get(member, discord.PermissionOverwrite()).pair())
        async def set_permissions(member, *, overwrite, reason):
            if overwrite is None:
                room.overwrites.pop(member, None)
            else:
                room.overwrites[member] = overwrite
        room.set_permissions = AsyncMock(side_effect=set_permissions)
        target.voice = SimpleNamespace(channel=room)
        with self.assertRaises(ValueError):
            await voice.act(self.guild, outsider, room.id, 'block', target.id)
        room.set_permissions.assert_not_awaited()
        voice.review_block(self.guild, owner, room.id, target.id)
        room.set_permissions.assert_not_awaited()
        await voice.act(self.guild, owner, room.id, 'block', target.id)
        self.assertIs(room.overwrites[target].connect, False)
        target.move_to.assert_awaited_once()
        self.assertEqual(voice.blocks(room.id), {str(target.id): None})
        await voice.act(self.guild, owner, room.id, 'unblock', target.id)
        self.assertIsNone(room.overwrites[target].connect)
        self.assertIs(room.overwrites[target].speak, False)
        self.assertEqual(voice.blocks(room.id), {})
        room.overwrites[target] = discord.PermissionOverwrite(connect=False)
        with self.assertRaises(ValueError):
            await voice.act(self.guild, owner, room.id, 'unblock', target.id)
        self.assertIs(room.overwrites[target].connect, False)

    async def test_voice_block_confirmation_rejects_protected_target(self):
        owner, target = self.member(1), self.member(2)
        owner.roles = target.roles = []
        self.guild.owner_id = target.id
        self.guild.get_member.side_effect = {1: owner, 2: target}.get
        await self.join(owner)
        room = owner.voice.channel
        room.overwrites_for.return_value = discord.PermissionOverwrite()
        room.set_permissions = AsyncMock()
        with self.assertRaisesRegex(ValueError, 'Owner, staff and bots'):
            voice.review_block(self.guild, owner, room.id, target.id)
        with self.assertRaisesRegex(ValueError, 'Owner, staff and bots'):
            await voice.act(self.guild, owner, room.id, 'block', target.id)
        room.set_permissions.assert_not_awaited()

    async def test_block_confirmation_is_actor_bound_and_cancellable(self):
        from cogs.voice_controls import VoiceBlockConfirm
        owner, target = self.member(1), self.member(2)
        interaction = SimpleNamespace(guild=self.guild, user=owner,
            response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()))
        view = VoiceBlockConfirm(self.guild.id, owner.id, 100, target.id)
        forged = SimpleNamespace(guild=self.guild, user=target,
            response=SimpleNamespace(send_message=AsyncMock()))
        with patch('cogs.voice_controls.perform', new_callable=AsyncMock) as perform:
            await view.confirm.callback(forged)
            perform.assert_not_awaited()
            await view.cancel.callback(interaction)
            await view.confirm.callback(interaction)
            perform.assert_not_awaited()
            approved = VoiceBlockConfirm(self.guild.id, owner.id, 100, target.id)
            await approved.confirm.callback(interaction)
            perform.assert_awaited_once_with(interaction, 100, 'block', target.id)
            await approved.confirm.callback(interaction)
            perform.assert_awaited_once()
