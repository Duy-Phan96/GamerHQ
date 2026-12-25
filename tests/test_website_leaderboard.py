"""The 100 members with the most XP are listed on the website; names need the member's own choice."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import config
from database import tenants
from services import progression_member_ui as ui, website_achievements, website_consent as consent, website_leaderboard as board
from services.progression_ranks import Rank

GUILD = 4242
JOINED = datetime(2026, 1, 1, tzinfo=timezone.utc)
XP = {1: 500, 2: 900, 3: 700, 4: 700, 5: 0, 6: 800, 7: 950}  # 5 has no XP, 6 is a bot, 7 left


def build(case):
    settings = {}

    def replace(target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        case.addCleanup(patcher.stop)
    replace(consent.db, "get_setting", settings.get)
    replace(consent.db, "set_setting", settings.__setitem__)
    replace(board.progression_ranks, "load_ladder", AsyncMock(return_value=(Rank(3, 11, "Bronze"),)))
    replace(website_achievements, "member_states", lambda guild_id: [(ident, {}) for ident in XP])
    replace(tenants, "require_guild", lambda guild_id: guild_id)
    replace(config, "GAMERHQ_PUBLIC_API_ENABLED", True)
    replace(config, "GUILD_ID", GUILD)
    members = {}
    guild = SimpleNamespace(id=GUILD, get_member=members.get)
    for ident in XP:
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.joined_at = ident, guild, ident == 6, JOINED
        member.display_name = f"Player {ident}"
        members[ident] = member
    del members[7]

    async def manage(*, actor_id, **_):
        return {"level": 3 if actor_id != 1 else 2, "totalXp": XP[actor_id], "currentLevelXp": 0, "xpToNextLevel": 10}
    exposes = [SimpleNamespace(id=x) for x in ui.CONTRACTS]
    manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=exposes))
    runtime = SimpleNamespace(
        registry=SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest)),
        status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True)),
        call_management=AsyncMock(side_effect=manage))
    return SimpleNamespace(guild=guild, members=members, runtime=runtime, settings=settings)


async def public(server):
    return (await board.Leaderboard(server.runtime).public(server.runtime, server.guild))["entries"]


async def names(server):
    return [row["name"] for row in await public(server)]


def interaction(server, ident=1):
    return SimpleNamespace(
        user=server.members[ident], guild=server.guild, client=SimpleNamespace(skill_runtime=server.runtime),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()), edit_original_response=AsyncMock())


class WebsiteLeaderboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = build(self)

    async def test_everyone_with_xp_has_a_place_without_a_name(self):
        self.assertEqual(await public(self.server), [
            {"place": 1, "name": None, "rank": "Bronze", "level": 3},
            {"place": 2, "name": None, "rank": "Bronze", "level": 3},
            {"place": 2, "name": None, "rank": "Bronze", "level": 3},
            {"place": 4, "name": None, "rank": None, "level": 2}])

    async def test_consent_adds_name_and_xp_and_nothing_else(self):
        server = self.server
        consent.set_consent(consent.LEADERBOARD, server.members[2], True)
        first, *others = await public(server)
        # The website before this list needs totalXp in every named row.
        self.assertEqual(first, {"place": 1, "name": "Player 2", "rank": "Bronze", "level": 3, "totalXp": 900})
        self.assertTrue(all(set(row) == {"place", "name", "rank", "level"} for row in others))

    async def test_only_the_top_100_are_shown_but_everyone_knows_their_place(self):
        server = self.server
        for ident in range(100, 250):
            member = MagicMock(spec=discord.Member)
            member.id, member.bot, member.display_name = ident, False, f"Player {ident}"
            server.members[ident] = member
        with patch.object(website_achievements, "member_states", lambda _: [(ident, {}) for ident in range(100, 250)]), \
                patch.dict(XP, {ident: ident for ident in range(100, 250)}):
            rows = await public(server)
            own = await board.Leaderboard(server.runtime).read(server.guild, server.members[100], None)
        self.assertEqual([row["place"] for row in rows], list(range(1, 101)))
        self.assertEqual((own["place"], len(own["entries"])), (150, 100))

    async def test_signed_in_members_see_names_unless_hidden_at_once(self):
        server, viewer = self.server, self.server.members[1]
        shared = board.Leaderboard(server.runtime)
        body = await shared.read(server.guild, viewer, None)
        self.assertEqual((body["visible"], body["place"]), (True, 4))
        self.assertEqual(body["entries"][0], {"place": 1, "name": "Player 2", "rank": "Bronze", "level": 3, "isMe": False})
        calls = server.runtime.call_management.await_count
        for ident in (1, 2):
            consent.set_consent(consent.CARD_HIDDEN, server.members[ident], True)
        body = await shared.read(server.guild, viewer, None)
        self.assertFalse(body["visible"])
        self.assertEqual([row["name"] for row in body["entries"]], [None, "Player 3", "Player 4", "Player 1"])
        self.assertEqual([row["isMe"] for row in body["entries"]], [False, False, False, True])
        self.assertNotIn("totalXp", str(body))
        await shared.public(server.runtime, server.guild)
        self.assertEqual(server.runtime.call_management.await_count, calls, "one list for every viewer and page")

    async def test_without_xp_there_is_no_place(self):
        body = await board.Leaderboard(self.server.runtime).read(self.server.guild, self.server.members[5], None)
        self.assertEqual((body["visible"], body["place"], len(body["entries"])), (True, None, 4))

    async def test_withdrawing_and_leaving_end_the_consent(self):
        server = self.server
        for ident in (1, 2, 3, 4):
            consent.set_consent(consent.LEADERBOARD, server.members[ident], True)
        consent.set_consent(consent.LEADERBOARD, server.members[1], False)
        del server.members[2]
        consent.forget(GUILD, 4)
        self.assertEqual(await names(server), ["Player 3", None, None])
        consent.forget(GUILD, 3)
        self.assertEqual(await names(server), [None, None, None])

    async def test_a_rejoin_needs_new_consent(self):
        server = self.server
        member = server.members[1]
        consent.set_consent(consent.LEADERBOARD, member, True)
        member.joined_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        self.assertFalse(consent.given(consent.LEADERBOARD, member))
        self.assertEqual(await names(server), [None] * 4)

    async def test_disabled_progression_is_an_error_not_an_empty_board(self):
        server = self.server
        server.runtime.status.return_value.running = False
        with self.assertRaises(LookupError):
            await public(server)

    async def test_member_agrees_only_after_confirming(self):
        server = self.server
        actor = interaction(server)
        view = ui.ProgressionView(actor, {})
        self.assertEqual(view.website.label, "Show Me on the Website")
        await view.website.callback(actor)
        sent = actor.edit_original_response.await_args.kwargs
        self.assertIn("everyone on the internet", sent["embed"].description)
        self.assertIn("**Under 16?** A parent has to agree first.", sent["embed"].description)
        self.assertFalse(consent.given(consent.LEADERBOARD, actor.user))
        await sent["view"].confirm.callback(actor)
        self.assertTrue(consent.given(consent.LEADERBOARD, actor.user))
        called = {call.kwargs["contract_id"] for call in server.runtime.call_management.await_args_list}
        self.assertNotIn(ui.VISIBILITY, called, "the Discord leaderboard is a separate choice")
        self.assertEqual(actor.edit_original_response.await_args.kwargs["view"].website.label, "Hide Me from the Website")

    async def test_button_is_hidden_while_the_website_api_is_off(self):
        server = self.server
        with patch.object(config, "GAMERHQ_PUBLIC_API_ENABLED", False):
            view = ui.ProgressionView(interaction(server), {})
        self.assertNotIn(view.website, view.children)


if __name__ == "__main__":
    unittest.main()
