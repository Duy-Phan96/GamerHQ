"""Join as a Streamer (owner 2026-12-31): channel link, role at once, the team can take it away."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import streamer_join as cog
from database import db
from hosts.gamerhq import member_requests
from hosts.gamerhq.public_api import Refused
from services import streamer_area as area, streamer_join as streamers, ticket_service as tickets
from services.server_service import ServerMessageError

LINK = 'https://twitch.tv/example'


class JoinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.role = SimpleNamespace(id=95)
        self.member = MagicMock(spec=discord.Member, id=7, bot=False)
        self.member.roles = []
        self.member.add_roles = AsyncMock(side_effect=lambda role, **_: self.member.roles.append(role))
        self.member.remove_roles = AsyncMock(side_effect=lambda role, **_: self.member.roles.remove(role))
        self.guild = SimpleNamespace(id=1, owner_id=1, fetch_member=AsyncMock(return_value=self.member),
                                     get_role=lambda ident: self.role if ident == 95 else None,
                                     get_channel=lambda ident: None, me=None, text_channels=[], channels=[])
        self.member.guild = self.guild
        self.inbox = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(id=500)))
        self.bound = {'role_id': 95, 'permissions': 0}
        self.inspect = AsyncMock(return_value=(self.role, self.bound))
        for target in (patch.object(db, 'DB_PATH', Path(temp.name) / 'test.db'),
                       patch('database.tenants.require_guild'),
                       patch('services.team_recruitment_roles.mapping', side_effect=lambda guild, kind: self.bound),
                       patch('services.team_recruitment_roles.inspect_role', self.inspect),
                       patch('cogs.suggestions.inbox', return_value=self.inbox)):
            target.start()
            self.addCleanup(target.stop)
        db.init_db()
        db.set_setting(tickets.recruitment_key(self.guild, area.STREAMER), '1')
        self.staff = SimpleNamespace(id=1, guild=self.guild, roles=[])

    async def test_link_gives_the_role_fills_the_card_and_tells_the_team(self):
        self.assertEqual(await streamers.join(self.guild, self.member, 'twitch.tv/example'), streamers.JOINED)
        self.assertEqual(self.member.roles, [self.role])
        self.assertEqual(area.load_setup(1, 7)[0]['links'], {'twitch': LINK})
        sent = self.inbox.send.await_args.kwargs
        self.assertIn(LINK, sent['content'])
        self.assertEqual([item.label for item in sent['view'].children], ['Remove Role'])
        self.assertEqual(await streamers.join(self.guild, self.member, LINK), streamers.ALREADY)
        self.member.add_roles.assert_awaited_once()

    async def test_nothing_is_given_for_a_wrong_link_a_pause_or_a_changed_role(self):
        with self.assertRaises(ValueError):
            await streamers.join(self.guild, self.member, 'https://example.com/me')
        self.inspect.return_value = (self.role, {'role_id': 95, 'permissions': 8})
        with self.assertRaises(ServerMessageError):
            await streamers.join(self.guild, self.member, LINK)
        db.set_setting(tickets.recruitment_key(self.guild, area.STREAMER), '0')
        with self.assertRaises(streamers.Paused):
            await streamers.join(self.guild, self.member, LINK)
        self.member.add_roles.assert_not_awaited()

    async def test_removed_streamer_stays_out_until_the_team_allows_it(self):
        await streamers.join(self.guild, self.member, LINK)
        with self.assertRaises(PermissionError):
            await streamers.decide(self.guild, SimpleNamespace(id=8, guild=self.guild, roles=[]), 500, True)
        self.assertEqual(self.member.roles, [self.role])
        self.assertIn('Allow Again', await streamers.decide(self.guild, self.staff, 500, True))
        self.assertEqual(self.member.roles, [])
        with self.assertRaises(streamers.Removed):
            await streamers.join(self.guild, self.member, LINK)
        self.assertIn('allowed them to come back', await streamers.decide(self.guild, self.staff, 500, False))
        self.assertEqual(await streamers.join(self.guild, self.member, LINK), streamers.JOINED)
        with self.assertRaises(ValueError):
            await streamers.decide(self.guild, self.staff, 501, True)

    async def test_data_deletion_covers_the_record_and_the_team_message(self):
        from services import member_erasure
        ident = 282135683383033999
        self.member.id, self.inbox.id = ident, 60
        await streamers.join(self.guild, self.member, LINK)
        self.assertEqual(member_erasure._streamer_notices(self.guild, ident), [{'channel_id': 60, 'message_id': 500}])
        self.assertEqual(member_erasure._streamer_notices(self.guild, 7), [])
        with db.connect() as conn:
            member_erasure._erase(conn, member_erasure.Person(ident))
        self.assertEqual(streamers.record(1, ident), {})
        self.assertIsNone(db.get_setting(streamers.notice_key(1, 500)))

    async def test_leaving_deletes_everything_and_a_failed_delete_is_tried_again(self):
        def http(kind, status, code):
            return kind(SimpleNamespace(status=status, reason='x'), {'code': code, 'message': 'x'})
        await streamers.join(self.guild, self.member, LINK)
        await streamers.decide(self.guild, self.staff, 500, True)
        db.set_setting(area.card_key(1, 7), '{"link": "x", "message_id": 600}')
        db.set_setting('streamer_collab:1:7', '{"thread_id": 700, "open": false}')
        db.set_setting('streamer_collab_post:1:700', '7')
        db.set_setting(area.card_key(1, 8), '{"link": "y", "message_id": 601}')
        deleted = {}

        def channel(name):
            def partial(message_id):
                deleted.setdefault((name, message_id), AsyncMock())
                return SimpleNamespace(delete=deleted[name, message_id])
            return SimpleNamespace(get_partial_message=partial)
        self.inbox.get_partial_message = channel('inbox').get_partial_message
        self.guild.get_channel_or_thread = lambda ident: channel('collab')
        self.guild.get_member = lambda ident: object() if ident == 8 else None
        with patch.object(area, 'channel', return_value=channel('cards')):
            self.assertEqual(await streamers.sweep(self.guild), 0, 'still a member')
            self.guild.fetch_member.side_effect = http(discord.NotFound, 404, 10007)
            deleted['inbox', 500] = AsyncMock(side_effect=http(discord.Forbidden, 403, 50013))
            self.assertEqual(await streamers.sweep(self.guild), 0)
            self.assertEqual(streamers.stored_members(1), [7, 8])
            deleted['inbox', 500] = AsyncMock()
            self.assertEqual(await streamers.sweep(self.guild), 1)
        deleted['inbox', 500].assert_awaited_once()
        deleted['cards', 600].assert_awaited_once()
        deleted['collab', 700].assert_awaited()
        self.assertIsNone(db.get_setting('streamer_collab_post:1:700'))
        self.assertNotIn(('cards', 601), deleted)
        self.assertEqual(streamers.stored_members(1), [8])
        self.assertEqual(streamers.record(1, 7), {})

    async def test_team_message_failure_does_not_take_the_role_back(self):
        self.inbox.send.side_effect = ServerMessageError('no inbox')
        self.assertEqual(await streamers.join(self.guild, self.member, LINK), streamers.JOINED)
        self.assertEqual(self.member.roles, [self.role])

    async def test_button_opens_the_form_or_says_why_not(self):
        interaction = SimpleNamespace(guild=self.guild, user=self.member, response=SimpleNamespace(
            send_message=AsyncMock(), send_modal=AsyncMock()))
        await cog.open_join(interaction)
        self.assertIsInstance(interaction.response.send_modal.await_args.args[0], cog.JoinModal)
        self.member.roles.append(self.role)
        await cog.open_join(interaction)
        self.assertIn('already', interaction.response.send_message.await_args.args[0])
        self.assertTrue(cog.NoticeView().is_persistent())

    async def test_website_uses_the_same_step(self):
        read, writes = member_requests.actions(SimpleNamespace())
        self.assertEqual((await read(self.guild, self.member, None))['streamer'], {'open': True, 'joined': False})

        async def send(link):
            return await writes['requests'](self.guild, self.member, {'kind': 'streamer', 'fields': {'link': link}})
        with self.assertRaises(Refused) as refused:
            await send('example.com')
        self.assertEqual(refused.exception.code, 'invalid_link')
        self.assertEqual(await send(LINK), {'saved': True, 'existing': False, 'url': None})
        self.assertTrue((await read(self.guild, self.member, None))['streamer']['joined'])
        await streamers.decide(self.guild, self.staff, 500, True)
        with self.assertRaises(Refused) as refused:
            await send(LINK)
        self.assertEqual(refused.exception.code, 'removed')


if __name__ == '__main__':
    unittest.main()
