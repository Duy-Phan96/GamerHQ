"""The own Dailies and XP history on the website."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_member_api as fixtures
from database import dailies as store
from hosts.gamerhq import public_api
from services import progression_dailies, progression_member_ui, website_month

ROWS = [{"xp": 5, "awardedAt": 1_798_000_000, "source": "voice"}, {"xp": 10, "awardedAt": 1_797_999_000, "source": "new"},
        {"xp": 0, "awardedAt": 1_797_998_000, "source": "chat"}, {"xp": "?", "awardedAt": None}]


class MemberProgressTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    asyncSetUp = fixtures.MemberApiTests.asyncSetUp
    call = fixtures.MemberApiTests.call

    async def open_client(self, **switches):
        async def management(**call):
            self.calls.append(call)
            if call["contract_id"] == progression_member_ui.HISTORY:
                return {"page": call["payload"]["page"], "hasMore": call["payload"]["page"] == 0, "entries": ROWS}
            return {"config": {"xpSources": {"dailies": {"enabled": self.dailies_on}}}}
        self.calls, self.dailies_on = [], True
        self.state = SimpleNamespace(installed=True, enabled=True, running=True)
        runtime = SimpleNamespace(status=AsyncMock(side_effect=lambda **_: self.state), call_management=management)
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None, skill_runtime=runtime)
        for name in ("supports_member_progression", "supports_full_history"):
            supported = patch.object(progression_member_ui, name, return_value=True)
            supported.start()
            self.addCleanup(supported.stop)
        client = fixtures.TestClient(fixtures.TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=runtime, guild_id=self.guild.id, secret=fixtures.SECRET,
            client_id=fixtures.CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def get(self, path, status=200):
        response = await self.call("GET", path)
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    async def test_own_dailies_of_today(self):
        day = progression_dailies.today()
        store.add_progress(self.guild.id, self.member.id, day, "messages", 1, 2, 1)
        store.add_progress(self.guild.id, self.member.id, day, "react", 1, 1, 1)
        store.add_progress(self.guild.id, self.member.id + 1, day, "voice", 20, 30, 1)
        body = await self.get("dailies")
        tasks = {task["key"]: task for task in body["tasks"]}
        self.assertEqual(tasks["messages"], {"key": "messages", "label": "Write 2 messages", "value": 1, "goal": 2,
                                             "unit": "", "done": False, "xp": 10})
        self.assertTrue(tasks["react"]["done"])
        self.assertEqual((tasks["voice"]["value"], tasks["voice"]["unit"]), (0, "min"))
        self.assertEqual(body["bonus"], {"xp": 10, "done": False})
        self.assertRegex(body["resetAt"], r"^\d{4}-\d\d-\d\dT2[23]:00:00Z$")

    async def test_no_tasks_while_dailies_are_off(self):
        self.dailies_on = False
        self.assertEqual(await self.get("dailies"), {"tasks": []})

    async def test_own_history_page_by_page(self):
        first = await self.get("xp-history")
        self.assertEqual(first, {"page": 0, "more": True, "entries": [
            {"at": "2026-12-23T04:26:40Z", "source": "🎙️ Voice", "xp": 5},
            {"at": "2026-12-23T04:10:00Z", "source": "✨ Other", "xp": 10}]})
        second = await self.get("xp-history?page=1")
        self.assertEqual((second["page"], second["more"]), (1, False))
        self.assertEqual({call["actor_id"] for call in self.calls}, {self.member.id})

    async def test_strange_pages_never_reach_the_skill(self):
        for page in ("-1", "x", "1.5", "²", "9999999"):
            self.assertEqual((await self.get(f"xp-history?page={page}", 400))["code"], "invalid")
        self.assertEqual(self.calls, [])

    async def test_own_month(self):
        now = int(datetime(2026, 12, 31, 12, tzinfo=timezone.utc).timestamp())
        answer = {"month": "2026-12", "voiceMinutes": None, "events": 0, "xp": 5}
        with patch.object(website_month, "read", return_value=answer) as read, \
                patch.object(website_month.time, "time", return_value=now):
            self.assertEqual(await self.get("month?month=2026-12"), answer)
            for query in ("", "?month=2027-01", "?month=x", "?page=2026-12"):
                self.assertEqual((await self.get("month" + query, 400))["code"], "invalid")
        read.assert_called_once_with(self.guild.id, self.member.id, "2026-12", window=None)

    async def test_unavailable_while_progression_is_off(self):
        self.state.enabled = False
        for path in ("dailies", "xp-history"):
            await self.get(path, 503)
