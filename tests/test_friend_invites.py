"""Own invite link for every member: counting next to streamer links, limits, leaving, achievement, website."""
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.friend_links import FriendLinksView, settings_text
from hosts.gamerhq import member_invite
from hosts.gamerhq.public_api import Refused
from services import friend_invites as friends, minigame_achievements as feats, streamer_invites as invites
from tests import test_streamer_invites as base

NOW, DAY = base.NOW, base.DAY


class FriendInviteTests(unittest.IsolatedAsyncioTestCase):
    setUp = base.StreamerInviteTests.setUp
    create = base.StreamerInviteTests.create
    join = base.StreamerInviteTests.join

    async def asyncSetUp(self):
        await base.StreamerInviteTests.asyncSetUp(self)
        self.deleted = []
        self.guild.invites = AsyncMock(side_effect=lambda: [
            SimpleNamespace(code=code, uses=uses, delete=AsyncMock(side_effect=lambda code=code, **_: self.remove(code)))
            for code, uses in self.uses.items()])
        await invites.set_enabled(self.guild, True, NOW, invites.FRIEND)

    def remove(self, code):
        self.deleted.append(code)
        del self.uses[code]

    def member(self, ident, *, days=400, **kwargs):
        found = base.StreamerInviteTests.member(self, ident, **kwargs)
        found.created_at = datetime.fromtimestamp(NOW - days * DAY, timezone.utc)
        return found

    async def link(self, ident):
        self.members.setdefault(ident, SimpleNamespace(id=ident))
        return (await friends.create(self.guild, SimpleNamespace(id=ident), NOW))['url'].rsplit('/', 1)[1]

    def numbers(self, ident):
        return tuple(friends.status(self.guild, ident)[key] for key in ('joined', 'stayed', 'open'))

    async def test_a_streamer_has_both_links_and_each_counts_on_its_own(self):
        stream = (await invites.link_for(self.guild, SimpleNamespace(id=10), NOW)).rsplit('/', 1)[1]
        friend = await self.link(10)
        self.assertNotEqual(stream, friend)
        self.assertEqual(await self.link(10), friend)
        await self.join(stream, 101)
        await self.join(friend, 102)
        await self.join(friend, 103)
        self.assertEqual(self.numbers(10), (2, 0, 2))
        self.assertEqual(invites.totals(self.guild)[10]['joined'], 1)
        self.assertIn('**1** joined', invites.overview(self.guild))
        await invites.settle(self.guild, NOW + 7 * DAY)
        self.assertEqual(self.numbers(10), (2, 2, 0))
        self.assertNotIn('"102"', json.dumps(invites.load(self.guild)))

    async def test_young_accounts_and_returning_members_do_not_count(self):
        code = await self.link(10)
        self.assertFalse(await self.join(code, 101, days=29))
        self.assertFalse(await self.join(code, 102, rejoin=True))
        self.assertTrue(await self.join(code, 103, days=30))
        await invites.settle(self.guild, NOW)  # The skipped joins do not come back as missed ones.
        self.assertEqual(self.numbers(10), (1, 0, 1))

    async def test_each_switch_stops_only_its_own_links(self):
        stream = (await invites.link_for(self.guild, SimpleNamespace(id=10), NOW)).rsplit('/', 1)[1]
        friend = await self.link(20)
        await self.join(stream, 101)
        await self.join(friend, 102)
        await invites.set_enabled(self.guild, False, NOW, invites.FRIEND)
        self.assertEqual((self.numbers(20), invites.totals(self.guild)[10]['waiting']), ((1, 0, 0), 1))
        self.assertFalse(await self.join(friend, 103))
        self.assertTrue(await self.join(stream, 104))
        await invites.settle(self.guild, NOW)
        self.assertEqual(self.numbers(20), (1, 0, 0))

    async def test_no_new_link_when_the_server_is_nearly_full(self):
        first = await self.link(10)
        self.uses.update({f'x{i}': 0 for i in range(friends.LIMIT)})
        self.assertEqual(await self.link(10), first)
        with self.assertRaises(invites.LinksFull):
            await self.link(20)
        self.assertTrue(await invites.link_for(self.guild, SimpleNamespace(id=30), NOW))  # Streamers still can.
        error = discord.HTTPException(MagicMock(status=400), {'code': invites.TOO_MANY_INVITES, 'message': 'full'})
        self.guild.rules_channel.create_invite = AsyncMock(side_effect=error)
        with self.assertRaises(invites.LinksFull):
            await invites.link_for(self.guild, SimpleNamespace(id=40), NOW)

    async def test_leaving_deletes_the_own_link_also_after_downtime(self):
        first, second = await self.link(10), await self.link(20)
        await self.join(first, 101)
        self.assertTrue(await friends.forget(self.guild, 10))
        self.assertEqual((self.deleted, list(invites.load(self.guild))), ([first], [second]))
        await friends.forget_departed(self.guild)
        self.assertEqual(self.deleted, [first])
        del self.members[20]
        await friends.forget_departed(self.guild)
        self.assertEqual((self.deleted, invites.load(self.guild)), ([first, second], {}))

    async def test_link_deleted_in_discord_is_offered_again_and_numbers_stay(self):
        code = await self.link(10)
        await self.join(code, 101)
        del self.uses[code]
        await invites.settle(self.guild, NOW)
        self.assertIsNone(friends.status(self.guild, 10)['url'])
        self.uses['other'] = 0
        self.assertNotEqual(await self.link(10), code)
        self.assertEqual(self.numbers(10), (1, 0, 1))

    async def test_achievement_once_after_seven_days_and_repeated_until_delivered(self):
        code = await self.link(10)
        for ident in (101, 102):
            await self.join(code, ident)
        config = {'achievements': [{'id': feats.LEGEND_ID, 'condition': {'type': 'collection_complete'}}]}
        achievements, _ = feats.planned(config, self.guild.id)
        self.assertEqual(achievements[0]['condition']['exclude'], [feats.FRIEND['id']])
        self.assertIn(feats.FRIEND, achievements)
        later = NOW + 7 * DAY
        with patch('cogs.progression_activity.emit_progression_signal', AsyncMock(side_effect=[False, True])) as emit:
            await friends.reward(None, self.guild, NOW)
            await invites.settle(self.guild, later)
            await friends.reward(None, self.guild, later)
            emit.assert_not_awaited()  # Nobody listens before the achievement exists.
            feats.remember(self.guild.id, {'achievements': achievements})
            for _ in range(3):
                await friends.reward(None, self.guild, later)
        self.assertEqual(emit.await_count, 2)
        payload = emit.await_args.args[2]
        self.assertEqual((payload['memberId'], payload['signal']), (10, 'friend_stayed'))
        self.assertNotIn('101', payload['dedupeKey'])
        await invites.set_enabled(self.guild, False, NOW, invites.FRIEND)
        self.assertNotIn(feats.FRIEND, feats.planned({}, self.guild.id)[0])

    async def test_website_answers_numbers_only_and_creates_on_request(self):
        member = self.member(10)
        empty = {'available': True, 'url': None, 'joined': 0, 'stayed': 0, 'open': 0}
        self.assertEqual(await member_invite.read(self.guild, member, None), empty)
        answer = await member_invite.save(self.guild, member, {})
        self.assertEqual(answer, {**empty, 'url': 'https://discord.gg/code1'})
        for body in (None, [], {'a': 1}):
            with self.assertRaises(Refused):
                await member_invite.save(self.guild, member, body)
        self.uses.update({f'x{i}': 0 for i in range(friends.LIMIT)})
        with self.assertRaises(Refused) as full:
            await member_invite.save(self.guild, self.member(20), {})
        self.assertEqual((full.exception.status, full.exception.code), (409, 'links_full'))
        await invites.set_enabled(self.guild, False, NOW, invites.FRIEND)
        with self.assertRaises(Refused) as closed:
            await member_invite.save(self.guild, member, {})
        self.assertEqual(closed.exception.code, 'not_open')
        self.assertFalse((await member_invite.read(self.guild, member, None))['available'])

    async def test_button_in_the_profile_and_switch_for_administrators(self):
        interaction = SimpleNamespace(guild=self.guild, user=self.member(10), followup=SimpleNamespace(send=AsyncMock()),
                                      response=SimpleNamespace(defer=AsyncMock()),
                                      created_at=datetime.fromtimestamp(NOW, timezone.utc))
        await friends.InviteButton().callback(interaction)
        sent = interaction.followup.send.await_args
        self.assertIn('https://discord.gg/code1', sent.args[0])
        self.assertTrue(sent.kwargs['ephemeral'])
        labels = lambda: [item.label for item in FriendLinksView(self.guild, 1).children]
        self.assertIn('Turn Off', labels())
        self.assertIn('**1** link ·', settings_text(self.guild))
        view = FriendLinksView(self.guild, 1)
        switch = SimpleNamespace(guild=self.guild, client=SimpleNamespace(), edit_original_response=AsyncMock(),
                                 response=SimpleNamespace(defer=AsyncMock(), is_done=lambda: True))
        with patch('cogs.friend_links.check_admin', AsyncMock(return_value=False)):
            await view.turn_off(switch)
        self.assertTrue(friends.is_enabled(self.guild.id))
        with (patch('cogs.friend_links.check_admin', AsyncMock(return_value=True)),
              patch('services.progression_structure.refresh_texts', AsyncMock()) as texts):
            await view.turn_off(switch)
            self.assertFalse(friends.is_enabled(self.guild.id))
            await view.turn_on(switch)
        self.assertTrue(friends.is_enabled(self.guild.id))
        texts.assert_awaited_once()
        self.assertIn('✅ Friend links are on.\n', switch.edit_original_response.await_args.kwargs['content'])


if __name__ == '__main__':
    unittest.main()
