"""The website API is read-only, authenticated and returns only public fields."""
import json
import time
import asyncio
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web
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
        self.guild = SimpleNamespace(id=GUILD, get_member=lambda _: None, get_role=lambda _: None)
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
        self.assertEqual(set(item), {"title", "game", "languages", "startsAt", "players", "capacity",
                                     "recurring", "official", "streamer", "minutes", "repeat"})
        self.assertEqual((item["title"], item["players"], item["capacity"]), ("public night", 2, 8))
        self.assertTrue(item["startsAt"].endswith("Z"))
        for private in ("private night", "111222333", "777888999", "event-a", str(GUILD)):
            self.assertNotIn(private, text)

    async def test_events_say_how_long_they_last_and_how_they_repeat(self):
        self.assertEqual(public_api.event_calendar._repeat({"kind": "once", "weekdays": []}), None)
        data = snapshot()
        data["events"][0]["config"].update(kind="recurring", weekdays=[0, 4], timezone="Europe/Berlin", lastDate="2027-03-29")
        data["occurrences"][0]["configSnapshot"] = {"durationMinutes": 90}
        self.runtime.call_management.return_value = data
        item = (await (await self.get("/public/v1/events")).json())["events"][0]
        self.assertEqual((item["minutes"], item["repeat"]), (
            90, {"weekdays": [0, 4], "timezone": "Europe/Berlin", "lastDate": "2027-03-29"}))
        data["events"][0]["config"]["lastDate"] = ""
        self.assertIsNone(public_api.event_calendar.sessions(data)[0].repeat["lastDate"])

    async def test_events_show_their_languages(self):
        with patch.object(public_api.event_languages, "resolve", return_value=("en", "de")) as resolve:
            payload = await (await self.get("/public/v1/events")).json()
        self.assertEqual(payload["events"][0]["languages"], ["en", "de"])
        resolve.assert_called_once_with(GUILD, "event-a", "111222333", True)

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
                {"name": "Odd", "tags_json": "broken", "role_id": 987655}]
        with (patch.object(public_api.db, "get_selector_games", return_value=rows),
              patch.object(public_api.website_games.role_service, "preference_roles", return_value={}),
              patch.object(self.guild, "members", [], create=True)):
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


class MemberProgressTests(unittest.IsolatedAsyncioTestCase):
    CLIENT = "555000555"

    async def asyncSetUp(self):
        self.answer = (200, {"application": {"id": self.CLIENT}, "user": {"id": "777"}})
        self.tokens = []

        async def discord(request):
            self.tokens.append(request.headers["Authorization"])
            return web.json_response(self.answer[1], status=self.answer[0])
        app = web.Application()
        app.router.add_get("/me", discord)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        url = patch.object(public_api, "DISCORD_IDENTITY_URL", str(server.make_url("/me")))
        url.start()
        self.addCleanup(url.stop)
        supported = patch.object(public_api.progression_member_ui, "supports_member_progression", return_value=True)
        supported.start()
        self.addCleanup(supported.stop)

        members = {777: SimpleNamespace(id=777, bot=False)}
        guild = SimpleNamespace(id=GUILD, get_member=members.get)
        self.bot = SimpleNamespace(get_guild=lambda ident: guild if ident == GUILD else None)
        self.runtime = MagicMock()
        self.runtime.status = AsyncMock(return_value=SimpleNamespace(installed=True, enabled=True, running=True))
        self.runtime.call_management = AsyncMock(side_effect=self.manage)
        self.client = await self.start(self.CLIENT)

    async def start(self, client_id):
        client = TestClient(TestServer(public_api.create_public_api_app(
            bot=self.bot, skill_runtime=self.runtime, guild_id=GUILD, secret=SECRET, client_id=client_id)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def manage(self, *, contract_id, **_):
        if contract_id == public_api.progression_ranks.GET_CONFIG_API:
            return {"config": {"rewards": [
                {"id": f"rank-{name.lower()}", "name": name, "enabled": True,
                 "trigger": {"type": "level", "level": level}, "grants": [{"type": "role", "roleId": str(role)}]}
                for name, level, role in (("Bronze", 1, 901), ("Silver", 5, 902))]}}
        return {"level": 3, "totalXp": 700, "currentLevelXp": 50, "xpToNextLevel": 300, "memberId": "777",
                "sourceXp": {"voice": 500, "newSource": 150, "other": 50, "chat": 0},
                "achievementDetails": [{"id": "x", "emoji": "<:a:999>", "name": "First Steps", "occurrences": 2}]}

    async def me(self, client=None, token="member-token", secret=SECRET):
        return await (client or self.client).get("/public/v1/me", headers={
            "Authorization": f"Bearer {secret}", public_api.SIGN_IN_HEADER: token})

    async def test_member_reads_only_their_own_progress(self):
        response = await self.me()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(await response.json(), {
            "member": True, "level": 3, "totalXp": 700, "levelXp": 50, "levelXpNeeded": 300,
            "rank": {"name": "Bronze", "level": 1}, "nextRank": {"name": "Silver", "level": 5},
            "sources": [{"label": "🎙️ Voice", "xp": 500}, {"label": "✨ Other", "xp": 200}],
            "achievements": [{"name": "First Steps", "times": 2}]})
        self.assertEqual(self.tokens, ["Bearer member-token"])
        actors = [call.kwargs.get("actor_id") for call in self.runtime.call_management.await_args_list
                  if call.kwargs["contract_id"] == public_api.progression_member_ui.STATUS]
        self.assertEqual(actors, [777])

    async def test_unverified_sign_ins_are_refused(self):
        user = {"id": "777"}
        for answer in ((401, {}), (200, {"application": {"id": "666"}, "user": user}),
                       (200, {"application": {"id": self.CLIENT}})):
            self.answer = answer
            with self.subTest(answer):
                self.assertEqual((await self.me()).status, 403)
        self.assertEqual((await self.me(token="")).status, 403)
        self.runtime.call_management.assert_not_awaited()

    async def test_one_page_view_asks_discord_once_per_sign_in(self):
        answers = await asyncio.gather(*(self.me() for _ in range(5)))
        self.assertEqual([answer.status for answer in answers], [200] * 5)
        await self.me()
        self.assertEqual(self.tokens, ["Bearer member-token"])
        self.answer[1]["user"]["id"] = "888"
        self.assertEqual(await (await self.me(token="other-token")).json(), {"member": False})
        self.assertEqual((await (await self.me()).json())["level"], 3)

    async def test_refused_and_failed_sign_ins_are_asked_again(self):
        good, self.answer = self.answer, (401, {})
        self.assertEqual((await self.me()).status, 403)
        self.answer = (500, {})
        with self.assertLogs(public_api.log, "WARNING"):
            self.assertEqual((await self.me()).status, 503)
        self.answer = good
        self.assertEqual((await self.me()).status, 200)
        self.assertEqual(len(self.tokens), 3)

    async def test_sign_in_is_forgotten_after_a_minute_or_when_a_change_finds_it_ended(self):
        sign_ins = public_api.SignIns(self.CLIENT)
        good = self.answer
        with patch.object(public_api.time, "monotonic", return_value=1000.0) as clock:
            self.assertEqual(await sign_ins.user_id("member-token"), 777)
            self.assertNotIn("member-token", repr(sign_ins.known))
            self.answer = (401, {})
            self.assertEqual(await sign_ins.user_id("member-token"), 777)
            clock.return_value += public_api.SIGN_IN_SECONDS
            self.assertIsNone(await sign_ins.user_id("member-token"))
            self.answer = good
            self.assertEqual(await sign_ins.user_id("member-token"), 777)
            self.answer = (401, {})
            self.assertIsNone(await sign_ins.user_id("member-token", fresh=True))
            self.assertIsNone(await sign_ins.user_id("member-token"))
        self.assertEqual((sign_ins.known, sign_ins.asking), ({}, {}))

    async def test_a_visitor_who_leaves_does_not_cancel_the_others(self):
        sign_ins = public_api.SignIns(self.CLIENT)
        first = asyncio.create_task(sign_ins.user_id("member-token"))
        second = asyncio.create_task(sign_ins.user_id("member-token"))
        await asyncio.sleep(0)
        first.cancel()
        self.assertEqual(await second, 777)
        self.assertEqual(self.tokens, ["Bearer member-token"])

    async def test_website_secret_is_checked_before_discord_is_asked(self):
        self.assertEqual((await self.me(secret="wrong")).status, 401)
        self.assertEqual(self.tokens, [])

    async def test_people_outside_the_server_get_no_data(self):
        self.answer[1]["user"]["id"] = "888"
        self.assertEqual(await (await self.me()).json(), {"member": False})
        self.runtime.call_management.assert_not_awaited()

    async def test_discord_or_progression_outage_is_unavailable(self):
        self.answer = (500, {})
        with self.assertLogs(public_api.log, "WARNING"):
            self.assertEqual((await self.me()).status, 503)
        self.answer = (200, {"application": {"id": self.CLIENT}, "user": {"id": "777"}})
        self.runtime.status.return_value.running = False
        with self.assertLogs(public_api.log, "WARNING") as logs:
            self.assertEqual((await self.me()).status, 503)
        self.assertNotIn("member-token", "".join(logs.output))

    async def test_route_is_off_without_a_client_id(self):
        self.assertEqual((await self.me(await self.start(""))).status, 404)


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
        for values in ({"GAMERHQ_PUBLIC_API_SECRET": "short"}, {"GAMERHQ_PUBLIC_API_CLIENT_ID": "my-app"},
                       {**web, "GAMERHQ_WEB_API_SECRET": SECRET},
                       {**web, "GAMERHQ_PUBLIC_API_PORT": config.GAMERHQ_WEB_API_PORT}):
            with self.subTest(values), self.assertRaises(config.ConfigurationError):
                self.check(**values)


if __name__ == "__main__":
    unittest.main()
