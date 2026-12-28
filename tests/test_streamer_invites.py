"""Own invite link per streamer: attribution, seven-day check, privacy and access (offline fakes)."""
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.streamer_invites import OverviewView, StreamerInvites
from database import db
from services import streamer_area as area, streamer_invites as invites
from tests import test_onboarding as fixtures

REAL_DESTINATION = invites.destination
NOW = 1_800_000_000
DAY = 86400


class StreamerInviteTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        self.uses, self.members = {}, {}
        self.guild.rules_channel = MagicMock()
        self.guild.rules_channel.create_invite = AsyncMock(side_effect=self.create)
        self.guild.invites = AsyncMock(side_effect=lambda: [
            SimpleNamespace(code=code, uses=uses) for code, uses in self.uses.items()])
        self.guild.get_member = lambda ident: self.members.get(ident)
        self.guild.fetch_member = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), 'gone'))
        for target, value in ((patch.object(invites, 'destination', lambda guild: guild.rules_channel), None),
                              (patch.object(invites, 'RETRY_SECONDS', 0), None)):
            target.start()
            self.addCleanup(target.stop)
        invites._locks.clear()
        await invites.set_enabled(self.guild, True, NOW)

    async def create(self, **kwargs):
        self.assertEqual((kwargs['max_age'], kwargs['max_uses'], kwargs['unique']), (0, 0, True))
        code = f'code{len(self.uses) + 1}'
        self.uses[code] = 0
        return SimpleNamespace(code=code)

    def member(self, ident, *, rejoin=False, bot=False):
        found = SimpleNamespace(id=ident, bot=bot, guild=self.guild, flags=SimpleNamespace(did_rejoin=rejoin))
        self.members[ident] = found
        return found

    async def link(self, ident):
        return (await invites.link_for(self.guild, SimpleNamespace(id=ident), NOW)).rsplit('/', 1)[1]

    async def join(self, code, ident, now=NOW, **kwargs):
        if code:
            self.uses[code] += 1
        return await invites.on_join(self.member(ident, **kwargs), now)

    async def test_two_links_are_counted_separately_and_other_joins_ignored(self):
        first, second = await self.link(10), await self.link(20)
        self.assertNotEqual(first, second)
        self.assertEqual(await self.link(10), first)
        self.uses['vanity'] = 5
        self.assertTrue(await self.join(first, 101))
        self.assertTrue(await self.join(second, 102))
        self.assertTrue(await self.join(first, 103))
        self.assertFalse(await self.join('vanity', 104))
        counts = invites.totals(self.guild)
        self.assertEqual((counts[10]['joined'], counts[20]['joined']), (2, 1))

    async def test_two_joins_at_the_same_moment_are_both_counted(self):
        code = await self.link(10)
        self.uses[code] += 2
        self.assertTrue(await invites.on_join(self.member(101), NOW))
        self.assertTrue(await invites.on_join(self.member(102), NOW))
        self.assertEqual(invites.totals(self.guild)[10]['joined'], 2)

    async def test_returning_members_and_bots_do_not_count(self):
        code = await self.link(10)
        self.assertFalse(await self.join(code, 101, rejoin=True))
        self.assertFalse(await self.join(None, 102, bot=True))
        await invites.settle(self.guild, NOW)
        self.assertEqual(invites.totals(self.guild)[10]['joined'], 0)

    async def test_seven_days_and_ids_are_deleted_afterwards(self):
        code = await self.link(10)
        for ident in (101, 102, 103):
            await self.join(code, ident)
        await invites.on_leave(self.guild, 102)
        del self.members[103]  # Left while the bot was offline.
        await invites.settle(self.guild, NOW + 6 * DAY)
        row = invites.totals(self.guild)[10]
        self.assertEqual((row['stayed'], row['left'], row['waiting']), (0, 2, 1))
        await invites.settle(self.guild, NOW + 7 * DAY)
        row = invites.totals(self.guild)[10]
        self.assertEqual((row['joined'], row['stayed'], row['left'], row['waiting']), (3, 1, 2, 0))
        # Results belong to the week of joining, and no member ID is left.
        self.assertEqual(invites.totals(self.guild, invites.week(NOW))[10]['stayed'], 1)
        self.assertEqual(invites.totals(self.guild, invites.week(NOW + 7 * DAY))[10]['stayed'], 0)
        raw = json.dumps(invites.load(self.guild))
        for ident in ('101', '102', '103'):
            self.assertNotIn(f'"{ident}"', raw)

    async def test_failed_lookup_never_counts_a_member_as_gone(self):
        code = await self.link(10)
        await self.join(code, 101)
        self.members.clear()
        self.guild.fetch_member = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=500), 'down'))
        with self.assertRaises(discord.HTTPException):
            await invites.settle(self.guild, NOW + DAY)
        self.assertEqual(invites.totals(self.guild)[10]['waiting'], 1)

    async def test_joins_while_offline_count_without_a_result(self):
        code = await self.link(10)
        self.uses[code] += 3
        await invites.settle(self.guild, NOW)
        self.assertFalse(await self.join(None, 105))
        row = invites.totals(self.guild)[10]
        self.assertEqual((row['joined'], row['unknown'], row['waiting']), (3, 3, 0))

    async def test_turning_off_deletes_ids_and_stops_counting(self):
        code = await self.link(10)
        await self.join(code, 101)
        await invites.set_enabled(self.guild, False, NOW)
        self.assertEqual(invites.load(self.guild)[code]['waiting'], {})
        self.assertFalse(await self.join(code, 102))
        await invites.set_enabled(self.guild, True, NOW)
        await invites.settle(self.guild, NOW)
        self.assertEqual(invites.totals(self.guild)[10]['joined'], 1)

    async def test_deleted_link_is_replaced_and_numbers_stay(self):
        code = await self.link(10)
        await self.join(code, 101)
        del self.uses[code]
        self.uses['other'] = 0
        self.assertNotEqual(await self.link(10), code)
        self.assertEqual(invites.totals(self.guild)[10]['joined'], 1)

    async def test_link_leads_to_a_public_channel_where_the_bot_may_invite(self):
        def room(allowed):
            return SimpleNamespace(permissions_for=lambda me: SimpleNamespace(create_instant_invite=allowed))
        self.guild.rules_channel, guide = room(False), room(True)
        with (patch('services.community_structure_service.core_channel',
                    lambda guild, name: guide if name == 'guide' else None),
              patch('services.welcome_post.everyone_can_view', lambda guild, channel: True)):
            self.assertIs(REAL_DESTINATION(self.guild), guide)
        with (patch('services.community_structure_service.core_channel', lambda guild, name: guide),
              patch('services.welcome_post.everyone_can_view', lambda guild, channel: False)):
            self.assertIsNone(REAL_DESTINATION(self.guild))

    async def test_button_only_while_on_and_only_for_streamers(self):
        labels = lambda: [b.label for b in area._guide_view(self.guild).children]
        self.assertIn('My Invite Link', labels())
        self.assertIn('Your own invite link', area.guide_text(self.guild))
        text = re.sub(r'<#\d+>', '<#1234567890123456789>', area.guide_text(self.guild))
        self.assertLess(len(text), 2000)
        db.set_setting(invites.enabled_key(self.guild), '0')
        self.assertNotIn('My Invite Link', labels())
        self.assertNotIn('Your own invite link', area.guide_text(self.guild))
        interaction = SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=10, guild=self.guild, roles=[]),
                                      response=SimpleNamespace(send_message=AsyncMock()))
        await invites.open_link(interaction, NOW)
        self.assertIn('Streamer role', interaction.response.send_message.await_args.args[0])

    async def test_overview_is_for_staff_and_shows_numbers_only(self):
        code = await self.link(10)
        await self.join(code, 101)
        self.assertNotIn('101', invites.overview(self.guild))
        self.assertIn('**1** joined', invites.overview(self.guild))
        cog = StreamerInvites(MagicMock())

        async def ask(roles, administrator=False):
            interaction = SimpleNamespace(
                guild=self.guild, response=SimpleNamespace(send_message=AsyncMock()),
                user=SimpleNamespace(id=5, guild=self.guild, roles=roles,
                                     guild_permissions=SimpleNamespace(administrator=administrator)))
            await StreamerInvites.overview_command.callback(cog, interaction)
            return interaction.response.send_message.await_args
        with patch.object(self.guild, 'owner_id', 1, create=True):
            self.assertIn('for the team', (await ask([])).args[0])
            staff = await ask([self.guild.mod])
            self.assertIn('**1** joined', staff.args[0])
            self.assertNotIn('view', staff.kwargs)
            self.assertIs(staff.kwargs['ephemeral'], True)
            self.assertIsInstance((await ask([self.guild.mod], True)).kwargs['view'], OverviewView)
