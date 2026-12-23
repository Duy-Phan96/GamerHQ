"""The website API is read-only, authenticated and returns only public fields."""
import json
import time
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp.test_utils import TestClient, TestServer

import config
from hosts.gamerhq import public_api

SECRET = "p" * 40
GUILD = 4242


def snapshot():
    start = int(time.time()) + 3600

    def event(ident, visibility):
        return {"id": ident, "status": "active", "official": True, "ownerId": "111222333",
                "config": {"name": f"{visibility} night", "game": "Minecraft", "visibility": visibility,
                           "maxPlayers": 8, "kind": "weekly", "durationMinutes": 60}}

    def session(ident):
        return {"eventId": ident, "status": "scheduled", "startAt": start,
                "participants": ["777888999", "777888998"]}
    return {"events": [event("event-a", "public"), event("event-b", "private")],
            "occurrences": [session("event-a"), session("event-b")]}


class PublicApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guild = SimpleNamespace(id=GUILD, get_member=lambda _: None)
        self.bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == GUILD else None)
        self.runtime = MagicMock()
        self.runtime.registry.contains.return_value = True
        self.runtime.state.is_enabled = AsyncMock(return_value=True)
        self.runtime.manager.is_running.return_value = True
        self.runtime.call_management = AsyncMock(return_value=snapshot())
        owns = patch("hosts.gamerhq.event_cutover.owns_events", return_value=True)
        owns.start()
        self.addCleanup(owns.stop)
        self.client = TestClient(TestServer(self.app()))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def app(self):
        return public_api.create_public_api_app(
            bot=self.bot, skill_runtime=self.runtime, guild_id=GUILD, secret=SECRET)

    async def get(self, path, token=SECRET):
        return await self.client.get(path, headers={"Authorization": f"Bearer {token}"})

    async def test_authentication_is_required(self):
        self.assertEqual((await self.client.get("/public/v1/events")).status, 401)
        self.assertEqual((await self.get("/public/v1/events", "wrong")).status, 401)
        self.assertEqual((await self.get("/public/v1/events", "wröng")).status, 401)
        self.runtime.call_management.assert_not_awaited()

    async def test_only_get_routes_exist(self):
        for route in self.client.server.app.router.routes():
            self.assertIn(route.method, {"GET", "HEAD"})
        response = await self.client.post("/public/v1/events", headers={"Authorization": f"Bearer {SECRET}"})
        self.assertEqual(response.status, 405)

    async def test_events_expose_only_public_fields_of_public_events(self):
        response = await self.get("/public/v1/events")
        self.assertEqual(response.status, 200)
        text = await response.text()
        payload = json.loads(text)
        self.assertTrue(payload["available"])
        self.assertEqual(len(payload["events"]), 1)
        item = payload["events"][0]
        self.assertEqual(set(item), {"title", "game", "startsAt", "players", "capacity",
                                     "recurring", "official", "streamer"})
        self.assertEqual((item["title"], item["players"], item["capacity"]), ("public night", 2, 8))
        self.assertTrue(item["startsAt"].endswith("Z"))
        for private in ("private night", "111222333", "777888999", "event-a", str(GUILD)):
            self.assertNotIn(private, text)

    async def test_events_report_when_the_event_manager_is_off(self):
        self.runtime.registry.contains.return_value = False
        payload = await (await self.get("/public/v1/events")).json()
        self.assertEqual((payload["available"], payload["events"]), (False, []))

    async def test_answers_are_cached(self):
        for _ in range(3):
            await self.get("/public/v1/events")
        self.runtime.call_management.assert_awaited_once()

    async def test_failures_are_not_cached_and_hide_details(self):
        self.runtime.call_management.side_effect = [RuntimeError("secret detail"), snapshot()]
        with self.assertLogs(public_api.log, "WARNING"):
            response = await self.get("/public/v1/events")
        self.assertEqual(response.status, 503)
        self.assertNotIn("secret detail", await response.text())
        self.assertEqual((await self.get("/public/v1/events")).status, 200)

    async def test_games_return_names_and_tags_only(self):
        rows = [{"name": "Minecraft", "tags_json": '["Sandbox"]', "role_id": 987654, "channel_id": 876543},
                {"name": "Odd", "tags_json": "broken"}]
        with patch.object(public_api.db, "get_selector_games", return_value=rows):
            payload = await (await self.get("/public/v1/games")).json()
        self.assertEqual(payload, {"games": [{"name": "Minecraft", "tags": ["Sandbox"]}, {"name": "Odd", "tags": []}]})

    async def test_reads_are_bound_to_the_configured_guild(self):
        bound = []

        @contextmanager
        def scope(guild_id):
            bound.append(guild_id)
            yield
        self.bot.guild_routes = SimpleNamespace(accepting=True, scope=scope)
        self.assertEqual((await self.get("/public/v1/events")).status, 200)
        self.assertEqual(bound, [GUILD])

    async def test_server_starts_and_closes(self):
        server = public_api.GamerHQPublicApiServer(
            bot=self.bot, skill_runtime=self.runtime, guild_id=GUILD, secret=SECRET, port=0)
        await server.start()
        await server.close()
        await server.close()


class PublicApiConfigTests(unittest.TestCase):
    def check(self, **values):
        base = {"TOKEN": "x", "GUILD_ID": 1, "STREAMER_HUB_ENABLED": False, "GAMERHQ_WEB_API_ENABLED": False,
                "GAMERHQ_WEB_API_SECRET": "", "GAMERHQ_PUBLIC_API_ENABLED": True,
                "GAMERHQ_PUBLIC_API_SECRET": SECRET}
        with patch.multiple(config, **{**base, **values}):
            config.validate_startup()

    def test_disabled_by_default_and_valid_when_configured(self):
        self.assertFalse(config.GAMERHQ_PUBLIC_API_ENABLED)
        self.check()

    def test_weak_or_shared_settings_are_refused(self):
        web = {"GAMERHQ_WEB_API_ENABLED": True, "GAMERHQ_WEB_API_SECRET": "w" * 32}
        for values in ({"GAMERHQ_PUBLIC_API_SECRET": "short"},
                       {**web, "GAMERHQ_WEB_API_SECRET": SECRET},
                       {**web, "GAMERHQ_PUBLIC_API_PORT": config.GAMERHQ_WEB_API_PORT}):
            with self.subTest(values), self.assertRaises(config.ConfigurationError):
                self.check(**values)


if __name__ == "__main__":
    unittest.main()
