"""Only members who agreed appear on the public website."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import config
from hosts.gamerhq import public_api
from services import progression_member_ui as ui, website_consent as consent, website_leaderboard as board

GUILD = 4242
JOINED = datetime(2026, 1, 1, tzinfo=timezone.utc)
XP = {1: 500, 2: 900, 3: 700}


def build(case):
    settings = {}

    def replace(target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        case.addCleanup(patcher.stop)
    replace(consent.db, "get_setting", settings.get)
    replace(consent.db, "set_setting", settings.__setitem__)
    replace(board.progression_ranks, "load_ladder", AsyncMock(return_value=()))
    replace(config, "GAMERHQ_PUBLIC_API_ENABLED", True)
    replace(config, "GUILD_ID", GUILD)
    members = {}
    guild = SimpleNamespace(id=GUILD, get_member=members.get)
    for ident in XP:
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot, member.joined_at = ident, guild, False, JOINED
        member.display_name = f"Player {ident}"
        members[ident] = member

    async def manage(*, actor_id, **_):
        return {"level": 3, "totalXp": XP[actor_id], "currentLevelXp": 0, "xpToNextLevel": 10}
    exposes = [SimpleNamespace(id=x) for x in ui.CONTRACTS]
    manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=exposes))
    runtime = SimpleNamespace(
        registry=SimpleNamespace(contains=lambda _: True, get=lambda _: SimpleNamespace(manifest=manifest)),
        status=AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True)),
        call_management=AsyncMock(side_effect=manage))
    return SimpleNamespace(guild=guild, members=members, runtime=runtime, settings=settings)


async def names(server):
    return [row["name"] for row in await board.read(server.runtime, server.guild)]


def interaction(server, ident=1):
    return SimpleNamespace(
        user=server.members[ident], guild=server.guild, client=SimpleNamespace(skill_runtime=server.runtime),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()), edit_original_response=AsyncMock())


class WebsiteLeaderboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = build(self)

    async def test_nobody_is_listed_without_consent(self):
        server = self.server
        self.assertEqual(await names(server), [])
        server.runtime.call_management.assert_not_awaited()

    async def test_consenting_members_are_sorted_without_ids(self):
        server = self.server
        for ident in (1, 2):
            consent.set_consent(consent.LEADERBOARD, server.members[ident], True)
        body = await public_api.leaderboard(server.runtime, server.guild)
        self.assertEqual(body, {"entries": [
            {"name": "Player 2", "level": 3, "rank": None, "totalXp": 900},
            {"name": "Player 1", "level": 3, "rank": None, "totalXp": 500}]})

    async def test_withdrawing_and_leaving_end_the_consent(self):
        server = self.server
        for ident in XP:
            consent.set_consent(consent.LEADERBOARD, server.members[ident], True)
        consent.set_consent(consent.LEADERBOARD, server.members[1], False)
        del server.members[2]
        self.assertEqual(await names(server), ["Player 3"])
        consent.forget(GUILD, 3)
        self.assertEqual(await names(server), [])

    async def test_a_rejoin_needs_new_consent(self):
        server = self.server
        member = server.members[1]
        consent.set_consent(consent.LEADERBOARD, member, True)
        member.joined_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        self.assertFalse(consent.given(consent.LEADERBOARD, member))
        self.assertEqual(await names(server), [])

    async def test_disabled_progression_is_an_error_not_an_empty_board(self):
        server = self.server
        server.runtime.status.return_value.running = False
        with self.assertRaises(LookupError):
            await board.read(server.runtime, server.guild)

    async def test_member_agrees_only_after_confirming(self):
        server = self.server
        actor = interaction(server)
        view = ui.ProgressionView(actor, {})
        self.assertEqual(view.website.label, "Show Me on the Website")
        await view.website.callback(actor)
        sent = actor.edit_original_response.await_args.kwargs
        self.assertIn("Everyone on the internet", sent["embed"].description)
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
