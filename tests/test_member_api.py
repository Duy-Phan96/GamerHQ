"""A signed-in member can change only their own profile, through the Discord services."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from aiohttp.test_utils import TestClient, TestServer

import test_role_settings as fixtures
from database import db
from database import member_profiles as store
from hosts.gamerhq import member_api, public_api
from services import contact_switch, member_messages, role_service, staff_access, website_consent, website_leaderboard

SECRET = "p" * 40
CLIENT = "555000555"


class MemberApiTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.RoleSettingsTests.setUp

    async def asyncSetUp(self):
        await fixtures.RoleSettingsTests.asyncSetUp(self)
        self.member.display_name = "Fixture"
        self.member.display_avatar = SimpleNamespace(url="https://example.invalid/a.png")
        self.member.joined_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.member.pending = False
        self.member.is_timed_out = MagicMock(return_value=False)
        self.verified = AsyncMock(return_value=self.member.id)
        self.sync_card = AsyncMock()
        for target, name, value in ((public_api, "verified_user_id", self.verified),
                                    (member_api.directory, "sync_card", self.sync_card)):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.client = await self.open_client(member_writes=True)

    async def open_client(self, **switches):
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None)
        client = TestClient(TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=MagicMock(), guild_id=self.guild.id, secret=SECRET, client_id=CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def call(self, method, path, body=None, client=None, secret=SECRET):
        return await (client or self.client).request(method, f"/public/v1/me/{path}", json=body, headers={
            "Authorization": f"Bearer {secret}", public_api.SIGN_IN_HEADER: "member-token"})

    async def put(self, path, body, status=200):
        response = await self.call("PUT", path, body)
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    def holds(self, key):
        return role_service.preference_role(self.guild, "base", key) in self.member.roles

    async def test_profile_routes_are_off_without_their_own_switch(self):
        client = await self.open_client()
        for method, path in [("GET", "profile")] + [("PUT", name) for name in member_api.WRITES]:
            self.assertEqual((await self.call(method, path, {}, client)).status, 404)

    async def test_private_messages_list_only_what_the_server_offers(self):
        async def switches():
            return {item["key"]: item["on"] for item in (await (await self.call("GET", "messages")).json())["messages"]}
        self.assertEqual(await switches(), {})
        await self.put("messages", {"key": "new-events", "on": True}, 409)
        await self.put("messages", {"key": "other", "on": True}, 400)
        await self.put("messages", {"key": "new-events", "on": "yes"}, 400)
        member_messages.offer(self.guild.id, "new-events", True)
        contact_switch.set_available(self.guild.id, True)
        self.assertEqual(await switches(), {"new-events": False})
        await self.put("messages", {"key": "say-hi", "on": True}, 409)
        with patch("services.streamer_area.is_streamer", return_value=True):
            self.assertEqual(await switches(), {"new-events": False, "let-follow": False})
        thawed = patch.object(contact_switch, "MEMBER_CARDS", True)
        thawed.start()
        self.addCleanup(thawed.stop)
        self.assertEqual(await switches(), {"new-events": False, "say-hi": True, "let-follow": False})
        for key, on in (("new-events", True), ("say-hi", False), ("let-follow", True)):
            self.assertEqual(await self.put("messages", {"key": key, "on": on}), {"saved": True})
        self.assertEqual(await switches(), {"new-events": True, "say-hi": False, "let-follow": True})
        self.sync_card.assert_awaited_once()
        await self.put("messages", {"key": "new-events", "on": False})
        self.assertEqual(member_messages.count(self.guild.id, "new-events"), 0)

    async def test_website_secret_and_member_sign_in_are_both_required(self):
        self.assertEqual((await self.call("PUT", "games", {}, secret="wrong")).status, 401)
        self.verified.assert_not_awaited()
        self.verified.return_value = None
        self.assertEqual((await self.put("games", {"add": [], "remove": []}, 403))["code"], "sign_in_required")

    async def test_discord_rules_for_buttons_also_apply_here(self):
        body = {"add": ["pc"], "remove": []}
        self.member.pending = True
        self.assertEqual((await self.put("options", body, 403))["code"], "rules_first")
        self.member.pending = False
        self.member.is_timed_out.return_value = True
        self.assertEqual((await self.put("options", body, 403))["code"], "timed_out")
        self.guild.fetch_member.side_effect = discord.NotFound(MagicMock(status=404), "")
        self.assertEqual((await self.put("options", body, 403))["code"], "not_a_member")
        self.member.add_roles.assert_not_awaited()

    async def test_reads_use_the_member_list_and_changes_ask_discord(self):
        for _ in range(2):
            self.assertEqual((await self.call("GET", "profile")).status, 200)
        self.guild.fetch_member.assert_not_awaited()
        self.verified.assert_awaited_once()
        with patch.object(member_api.time, "monotonic", return_value=member_api.time.monotonic()) as clock:
            await self.put("options", {"add": ["pc"], "remove": []})
            self.assertEqual(self.verified.await_count, 2)
            self.guild.fetch_member.assert_awaited()
            # Right after a change the member list can still be behind.
            self.guild.fetch_member.reset_mock()
            await self.call("GET", "profile")
            self.assertEqual(self.guild.fetch_member.await_count, 1)
            clock.return_value += member_api.SETTLE_SECONDS
            await self.call("GET", "profile")
            self.assertEqual(self.guild.fetch_member.await_count, 1)

    async def test_reads_follow_the_same_rules_and_find_new_members(self):
        self.member.is_timed_out.return_value = True
        self.assertEqual((await self.call("GET", "profile")).status, 403)
        self.member.is_timed_out.return_value = False
        with patch.object(self.guild, "get_member", return_value=None):
            self.assertEqual((await self.call("GET", "profile")).status, 200)
            self.guild.fetch_member.side_effect = discord.NotFound(MagicMock(status=404), "")
            self.assertEqual((await (await self.call("GET", "profile")).json())["code"], "not_a_member")

    async def test_games_and_options_round_trip(self):
        game = str(self.game["id"])
        await self.put("games", {"add": [game], "remove": []})
        await self.put("options", {"add": ["pc", "hobby-music"], "remove": []})
        profile = await (await self.call("GET", "profile")).json()
        self.assertEqual([(g["id"], g["selected"]) for g in profile["games"]], [(game, True)])
        self.assertEqual({o["key"] for g in profile["groups"] for o in g["options"] if o["selected"]},
                         {"pc", "hobby-music"})
        self.assertNotIn(str(self.game["role_id"]), str(profile))
        await self.put("games", {"add": [], "remove": [game]})
        await self.put("options", {"add": [], "remove": ["pc"]})
        self.assertFalse(self.holds("pc"))
        self.assertNotIn(self.guild.get_role(self.game["role_id"]), self.member.roles)

    async def test_profile_reads_roles_and_games_once(self):
        """One lookup per option kept the whole bot waiting (about 0.2 s)."""
        with patch("services.operation_context.count") as count:
            self.assertEqual((await self.call("GET", "profile")).status, 200)
        self.assertLessEqual(sum(call.args[0] == "db_queries" for call in count.call_args_list), 10)

    async def test_profile_offers_exactly_the_options_that_can_be_chosen(self):
        def one_by_one():
            found = {}
            for key in role_service._expected_base_keys():
                try:
                    found[key] = role_service.preference_role(self.guild, "base", key)
                except ValueError:
                    pass
            return found
        complete = one_by_one()
        self.assertEqual(role_service.preference_roles(self.guild), complete)
        with db.connect() as conn:
            conn.execute("DELETE FROM managed_roles WHERE role_key='pc'")
            conn.execute("UPDATE games SET role_id=? WHERE id=?", (complete["xbox"].id, self.game["id"]))
            conn.execute("UPDATE managed_roles SET role_kind='lfg' WHERE role_key='nintendo'")
        db.set_setting(staff_access.key(self.guild), str(complete["mobile"].id))
        complete["hobby-music"].permissions = discord.Permissions(administrator=True)
        self.guild.roles.remove(complete["giveaways"])
        left = complete.keys() - {"pc", "xbox", "nintendo", "mobile", "hobby-music", "giveaways"}
        self.assertEqual(role_service.preference_roles(self.guild), one_by_one())
        self.assertEqual(role_service.preference_roles(self.guild).keys(), left)
        profile = await (await self.call("GET", "profile")).json()
        self.assertEqual({o["key"] for g in profile["groups"] for o in g["options"]}, left)

    async def test_new_age_or_gender_replaces_the_previous_one(self):
        await self.put("options", {"add": ["age-18-20", "gender-female"], "remove": []})
        await self.put("options", {"add": ["age-21-22"], "remove": []})
        self.assertEqual((self.holds("age-18-20"), self.holds("age-21-22"), self.holds("gender-female")),
                         (False, True, True))
        await self.put("options", {"add": ["age-18-20", "age-23-24"], "remove": []}, 409)

    async def test_many_choices_are_one_discord_change_that_keeps_other_roles(self):
        async def edit(*, roles, reason):
            self.member.roles[:] = roles
        self.member.edit = AsyncMock(side_effect=edit)
        self.member.roles.extend([self.guild.default_role, self.guild.custom])
        await self.put("options", {"add": ["pc"], "remove": []})
        self.member.edit.assert_not_awaited()
        self.member.add_roles.reset_mock()
        await self.put("options", {"add": ["nintendo", "playstation", "age-18-20"], "remove": ["pc"]})
        self.member.edit.assert_awaited_once()
        self.member.add_roles.assert_not_awaited()
        self.member.remove_roles.assert_not_awaited()
        self.assertEqual([self.holds(key) for key in ("nintendo", "playstation", "age-18-20", "pc")],
                         [True, True, True, False])
        self.assertIn(self.guild.custom, self.member.roles)
        self.assertNotIn(self.guild.default_role, self.member.roles)

    async def test_refused_single_change_falls_back_to_one_role_at_a_time(self):
        self.member.edit = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "no"))
        await self.put("options", {"add": ["pc", "nintendo", "playstation"], "remove": []})
        self.member.add_roles.assert_awaited_once()
        self.assertTrue(self.holds("pc") and self.holds("nintendo") and self.holds("playstation"))

    async def test_unknown_roles_and_games_change_nothing(self):
        staff = str(self.guild.custom.id)
        for path, add in (("options", ["pc", staff]), ("options", ["pc", "staff"]),
                          ("games", [str(self.game["id"]), staff]), ("games", ["999999"])):
            with self.subTest(path=path, add=add):
                await self.put(path, {"add": add, "remove": []}, 409)
        self.member.add_roles.assert_not_awaited()

    async def test_malformed_bodies_are_refused(self):
        for path, body in (("games", []), ("games", {"add": [1], "remove": []}), ("games", {"add": ["1"]}),
                           ("options", {"add": ["pc"], "remove": ["pc"]}), ("texts", {"about": "x"}),
                           ("options", {"add": ["x"] * 300, "remove": []}),
                           ("texts", {"about": "x" * 20_000, "interests": "", "lookingFor": ""}),
                           ("leaderboard", {"visible": "yes"}), ("leaderboard", {"visible": True, "member": "43"})):
            with self.subTest(path=path):
                await self.put(path, body, 400)

    async def test_texts_are_saved_and_refresh_the_member_card(self):
        await self.put("texts", {"about": "Hello\r\nthere", "interests": "", "lookingFor": "Mates"})
        self.assertEqual(store.get(self.guild.id, self.member.id)["about"], "Hello\nthere")
        self.sync_card.assert_awaited_once_with(self.guild, self.member.id)
        texts = (await (await self.call("GET", "profile")).json())["texts"]
        self.assertEqual((texts["about"]["value"], texts["lookingFor"]), ("Hello\nthere", {"value": "Mates", "limit": 200}))
        answer = await self.put("texts", {"about": "x" * 401, "interests": "", "lookingFor": ""}, 400)
        self.assertEqual(answer["code"], "too_long")
        self.sync_card.side_effect = ValueError("card")
        with self.assertLogs(member_api.log, "WARNING"):
            await self.put("texts", {"about": "Kept", "interests": "", "lookingFor": ""})
        self.assertEqual(store.get(self.guild.id, self.member.id)["about"], "Kept")

    async def test_leaderboard_route_shares_the_public_list(self):
        row = website_leaderboard.Row(self.member.id, "Fixture", "Bronze", 4, 987654)
        with patch.object(website_leaderboard, "standings", AsyncMock(return_value=(row,))) as built:
            response = await self.call("GET", "leaderboard")
            self.assertEqual(await response.json(), {"visible": True, "place": 1, "entries": [
                {"place": 1, "name": "Fixture", "rank": "Bronze", "level": 4, "isMe": True}]})
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            await self.put("card", {"visible": False})  # Works without a member card, too.
            hidden = await (await self.call("GET", "leaderboard")).json()
            self.assertEqual(hidden, {"visible": False, "place": None, "entries": []})
            public = await self.client.get("/public/v1/leaderboard", headers={"Authorization": f"Bearer {SECRET}"})
            self.assertEqual(await public.json(), {"entries": []})
            built.assert_awaited_once()

    async def test_leaderboard_consent_is_the_members_own(self):
        await self.put("leaderboard", {"visible": True})
        self.assertTrue(website_consent.given(website_consent.LEADERBOARD, self.member))
        await self.put("leaderboard", {"visible": False})
        self.assertFalse(website_consent.given(website_consent.LEADERBOARD, self.member))

    async def test_changes_per_minute_are_limited(self):
        with patch.object(member_api, "WRITES_PER_MINUTE", 2), \
                patch.object(member_api.time, "monotonic", return_value=600.0):
            for status in (200, 200, 429):
                await self.put("leaderboard", {"visible": False}, status)

    async def test_failures_hide_details(self):
        failing = patch.object(self.guild, "get_member", side_effect=RuntimeError("secret detail"))
        with failing, self.assertLogs(public_api.log, "WARNING"):
            response = await self.call("GET", "profile")
        self.assertEqual(response.status, 503)
        self.assertNotIn("secret detail", await response.text())


if __name__ == "__main__":
    unittest.main()
