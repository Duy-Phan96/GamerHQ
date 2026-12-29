"""Streamer Hub area: idempotent setup, privacy and streamer cards (offline fakes)."""
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import streamer_area as area, streamer_reach, streamer_voice
from services.public_event_cards import PublicCard
from tests import test_onboarding as fixtures


class StreamerAreaTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def ensure(self):
        changed, failed = [], []
        with patch('services.streamer_area.publish_guide', AsyncMock(return_value=None)), \
             patch('services.streamer_area.publish_cards_intro', AsyncMock()), \
             patch('services.channel_change_service.edit', AsyncMock(side_effect=self.apply_edit)):
            ok = await area.ensure(self.guild, changed, failed)
        return ok, changed, failed

    async def apply_edit(self, resource, **kwargs):
        if 'overwrites' in kwargs:
            resource.overwrites = kwargs['overwrites']
        return resource

    async def test_setup_creates_area_once_with_private_guide_and_lounge(self):
        self.assertTrue(area.pending(self.guild))
        self.assertIn('Create Streamer Voice', '\n'.join(area.pending(self.guild)))
        ok, changed, _ = await self.ensure()
        self.assertTrue(ok)
        self.assertTrue(area.active(self.guild))
        role = area.role(self.guild)
        self.assertIsNotNone(role)
        self.assertEqual(role.permissions.value, 0)
        parent = area.category(self.guild)
        for name in area.CHANNELS:
            channel = area.channel(self.guild, name)
            self.assertEqual(channel.category_id, parent.id)
            everyone = channel.overwrites_for(self.guild.default_role)
            if name in area.PUBLIC:
                self.assertIs(everyone.view_channel, True)
                self.assertIs(everyone.send_messages, False)
                if name == area.CLIPS:  # Streamers post their own clips here.
                    self.assertEqual(channel.overwrites_for(role), area.clips_overwrite())
            else:
                self.assertIs(everyone.view_channel, False)
                self.assertEqual(channel.overwrites_for(role), area.streamer_guide_overwrite())
        lounge = area.forum(self.guild)
        self.assertIs(lounge.overwrites_for(self.guild.default_role).view_channel, False)
        self.assertEqual(lounge.overwrites_for(role), area.lounge_overwrite())
        self.assertEqual([tag.name for tag in lounge.available_tags], list(area.LOUNGE_TAGS))
        self.assertEqual({c.name.split('・')[-1] for c in self.guild.text_channels if c.category_id == parent.id
                          and c.name != 'streamer-commands'},
                         {'streamer-schedule', 'streamer-cards', 'streamer-clips', 'streamer-guide',
                          'streamer-setup'})
        for name in streamer_voice.CHANNELS:
            room = streamer_voice.channel(self.guild, name)
            self.assertEqual(room.category_id, parent.id)
            self.assertIs(room.overwrites_for(self.guild.default_role).view_channel, False)
            self.assertEqual(room.overwrites_for(role), streamer_voice.member_overwrite())
            self.assertIs(room.overwrites_for(self.guild.mod).connect, True)
        self.assertIn('Update the streamer guide', area.pending(self.guild)[0])
        db.set_setting(area._guide_posted_key(self.guild), area._guide_fingerprint(self.guild))
        self.assertEqual(area.pending(self.guild), [])
        before = {channel.id for channel in self.guild.channels}
        ok, changed, _ = await self.ensure()
        self.assertTrue(ok)
        self.assertEqual(before, {channel.id for channel in self.guild.channels})
        self.assertFalse([note for note in changed if 'Created' in note])

    async def test_repair_reports_a_renewed_guide_once(self):
        note = '[STREAMERS] ✅ Streamer guide and buttons updated in #streamer-guide'
        _, changed, _ = await self.ensure()
        self.assertNotIn(note, changed)  # Publishing is mocked away: nothing was updated.

        async def publish(guild):
            db.set_setting(area._guide_posted_key(guild), area._guide_fingerprint(guild))
            return object()
        for expected in (True, False):
            changed = []
            with patch('services.streamer_area.publish_guide', AsyncMock(side_effect=publish)), \
                 patch('services.streamer_area.publish_cards_intro', AsyncMock()), \
                 patch('services.channel_change_service.edit', AsyncMock(side_effect=self.apply_edit)):
                await area.ensure(self.guild, changed, [])
            self.assertEqual(note in changed, expected)

    async def test_streamer_role_passes_recruitment_inspection_with_lounge_grant(self):
        """2026-12-20: /applications configure Streamer failed with an unexpected grant."""
        from services import team_recruitment_roles as roles
        await self.ensure()
        role = area.role(self.guild)
        lounge = area.forum(self.guild)
        self.assertEqual(lounge.default_reaction_emoji, area.LOUNGE_REACTION)
        self.assertEqual({t.name: str(t.emoji) for t in lounge.available_tags}, area.LOUNGE_TAG_EMOJIS)
        # An older lounge without tag emojis gets them on repair.
        for tag in lounge.available_tags:
            tag.emoji = None
        _, changed, failed = await self.ensure()
        self.assertEqual(failed, [])
        self.assertTrue(all(t.emoji is not None for t in lounge.available_tags))
        self.assertIn('[STREAMERS] ✅ Emojis for the #streamer-lounge tags', changed)
        # One pinned welcome post (owner wish 2026-12-20), never duplicated on repair.
        self.assertEqual([t.name for t in lounge.threads], ['👋 Welcome to the Streamer Lounge', '👋 New Streamers'])
        self.assertEqual([t.flags.pinned for t in lounge.threads], [True, False])
        self.assertIn('Together we grow', lounge.threads[0].content)
        with patch('services.channel_inventory.fetch', AsyncMock(return_value=list(self.guild.channels))):
            found, signature = await roles.inspect_role(self.guild, area.STREAMER, role.id)
        self.assertEqual(found.id, role.id)
        # More than the reviewed voice access is still refused.
        room = streamer_voice.channel(self.guild, streamer_voice.LOUNGE)
        room.overwrites[role] = discord.PermissionOverwrite(view_channel=True, connect=True, speak=True,
                                                            move_members=True)
        with patch('services.channel_inventory.fetch', AsyncMock(return_value=list(self.guild.channels))):
            with self.assertRaises(Exception):
                await roles.inspect_role(self.guild, area.STREAMER, role.id)

    async def test_guide_and_lounge_post_are_edited_in_place(self):
        await self.ensure()
        self.assertTrue(area.pending(self.guild))
        guide = area.channel(self.guild, area.GUIDE)
        with patch('services.streamer_reach.links', return_value={}):
            for _ in range(2):
                self.assertIsNotNone(await area.publish_guide(self.guild))
            self.assertEqual(area.pending(self.guild), [])
            self.assertEqual(guide.sends, 1)
            message = next(iter(guide.messages.values()))
            self.assertTrue(message.pinned)
            self.assertNotIn('Get Featured', message.content)
            self.assertNotIn('Get Featured', [b.label for b in message.view.children])
        links = {name: f'https://www.{host}/gamerhq' for name, host in streamer_reach.HOSTS.items()}
        with patch('services.streamer_reach.links', return_value=links):
            self.assertTrue(area.pending(self.guild))
            await area.publish_guide(self.guild)
            text = area.guide_text(self.guild)
            self.assertIn('**Get Featured**', text)
            self.assertNotIn('https://', text)
            self.assertIn('event voice and chat', text)
            self.assertIn('Your own community', text)
            # Real channel mentions are longer than the ones of this fake server.
            self.assertLess(len(re.sub(r'<#\d+>', '<#1234567890123456789>', text)), 2000)
            self.assertIn('Get Featured', [b.label for b in area._guide_view(self.guild).children])
        self.assertEqual(guide.sends, 1)
        self.assertLess(len(area.lounge_text(self.guild)), 2000)
        self.assertIn(guide.mention, area.lounge_text(self.guild))

    def test_reach_accepts_only_own_platform_links(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'channels.json'
            with patch.object(streamer_reach, 'CHANNELS', path):
                self.assertEqual(streamer_reach.links(), {})
                path.write_text(json.dumps({'twitch': 'https://www.twitch.tv/gamerhq', 'youtube': 'http://youtube.com/x',
                                            'tiktok': 'https://tiktok.com.evil.example/x'}))
                self.assertEqual(list(streamer_reach.links()), ['twitch'])
                self.assertEqual(list(streamer_reach.options()), ['twitch'])
        streamer_reach.links()  # The shipped file is valid.

    async def test_featured_button_checks_role_card_and_team(self):
        db.set_setting('managed_role:1:streamer', '95')
        interaction = MagicMock()
        interaction.guild = self.guild
        interaction.response.send_message = AsyncMock()
        interaction.response.send_modal = AsyncMock()
        with patch('services.streamer_reach.options', return_value={'twitch': 'Show', 'clips': 'Clips'}), \
             patch('services.ticket_service.event_request_role', return_value=object()):
            interaction.user = SimpleNamespace(id=5, guild=self.guild, roles=[])
            await area.StreamerGuideView().featured.callback(interaction)
            interaction.user = SimpleNamespace(id=5, guild=self.guild, roles=[SimpleNamespace(id=95)])
            await area.StreamerGuideView().featured.callback(interaction)
            interaction.response.send_modal.assert_not_awaited()
            self.assertEqual(interaction.response.send_message.await_count, 2)
            db.set_setting(area.card_key(1, 5), '{"link": "https://twitch.tv/x"}')
            await area.StreamerGuideView().featured.callback(interaction)
        interaction.response.send_modal.assert_awaited_once()
        payload = interaction.response.send_modal.await_args.args[0].to_dict()
        self.assertEqual(len(payload['components']), 2)

    async def test_channel_outside_area_is_reported_not_moved(self):
        other = self.guild.add_category('Elsewhere')
        self.guild.add_channel('streamer-cards', other)
        ok, _, failed = await self.ensure()
        self.assertFalse(ok)
        self.assertIn('outside STREAMERS', failed[0])

    def test_card_payload_accepts_only_stream_platform_links(self):
        data = area.card_payload('https://www.twitch.tv/someone', 'Valorant', 'Wed 8 PM', 'Chill streams')
        self.assertEqual(data['link'], 'https://www.twitch.tv/someone')
        for link in ('twitch.tv/x', 'http://twitch.tv/x', ' https://twitch.tv/x '):
            self.assertEqual(area.card_payload(link, 'Valorant', 'Wed', 'About')['link'], 'https://twitch.tv/x')
        for link in ('ftp://twitch.tv/x', 'twitch', 'evil.example/twitch.tv', 'https://evil.example/twitch.tv', 'https://twitch.tv.evil.com/x'):
            with self.assertRaisesRegex(ValueError, 'channel link, for example'):
                area.card_payload(link, 'Valorant', 'Wed', 'About')
        with self.assertRaises(ValueError):
            area.card_payload('https://kick.com/x', '', 'Wed', 'About')

    def test_slot_requires_official_event_hosted_by_streamer(self):
        db.set_setting('managed_role:1:streamer', '95')
        streamer = SimpleNamespace(id=60, roles=[SimpleNamespace(id=95)])
        member = SimpleNamespace(id=70, roles=[])
        self.guild.members = [streamer, member]
        def card(owner, official=True):
            return PublicCard('e', 'T', 'G', '', str(owner), 100, 1, 5, True, official=official)
        self.assertTrue(area.is_slot(self.guild, card(60)))
        self.assertFalse(area.is_slot(self.guild, card(60, official=False)))
        self.assertFalse(area.is_slot(self.guild, card(70)))

    async def test_guide_buttons_refuse_non_streamers(self):
        view = area.StreamerGuideView()
        interaction = MagicMock()
        interaction.guild = self.guild
        interaction.user = SimpleNamespace(id=5, guild=self.guild, roles=[])
        interaction.response.send_message = AsyncMock()
        interaction.response.send_modal = AsyncMock()
        await view.card.callback(interaction)
        self.assertNotIn('view', interaction.response.send_message.await_args.kwargs)
        await view.slot.callback(interaction)
        interaction.response.send_modal.assert_not_awaited()
        self.assertEqual(interaction.response.send_message.await_count, 2)

    async def test_save_card_requires_role_and_updates_in_place(self):
        db.set_setting('managed_role:1:streamer', '95')
        target = MagicMock(spec=discord.TextChannel)
        message = MagicMock()
        message.id, message.author.id = 555, self.guild.me.id
        target.send = AsyncMock(return_value=message)
        target.fetch_message = AsyncMock(return_value=message)
        message.edit = AsyncMock()
        data = area.card_payload('https://twitch.tv/x', 'Valorant', 'Wed', 'Hi @everyone')
        outsider = SimpleNamespace(id=7, guild=self.guild, roles=[], display_name='X')
        streamer = SimpleNamespace(id=8, guild=self.guild, roles=[SimpleNamespace(id=95)], display_name='S')
        with patch.object(area, 'channel', return_value=target):
            with self.assertRaises(PermissionError):
                await area.save_card(self.guild, outsider, data)
            await area.save_card(self.guild, streamer, data)
            await area.save_card(self.guild, streamer, data)
        target.send.assert_awaited_once()
        message.edit.assert_awaited_once()
        self.assertEqual(area.load_card(1, 8)['message_id'], 555)
        self.assertNotIn('@everyone', json.dumps(area.render_card(streamer, data).to_components(), ensure_ascii=False))
        self.assertEqual({k: message.edit.await_args.kwargs[k] for k in ('content', 'embed')},
                         {'content': None, 'embed': None})
