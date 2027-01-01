"""Signed-in members browse member cards on the website and can hide their own."""
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import test_member_api as fixtures
from database import member_profiles as store
from hosts.gamerhq import member_cards, public_api
from services import profile_directory_service as directory
from services import looking_alerts, looking_now, steam_games, website_consent


class MemberCardTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.MemberApiTests.setUp
    call = fixtures.MemberApiTests.call
    put = fixtures.MemberApiTests.put

    async def asyncSetUp(self):
        self.ladder = AsyncMock(return_value=())
        self.progress = AsyncMock(return_value={"level": 7, "totalXp": 9200, "achievements": [{"name": "First Steps", "times": 1}]})
        for target, name, value in ((member_cards.progression_ranks, "load_ladder", self.ladder),
                                    (public_api, "progress", self.progress)):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        await fixtures.MemberApiTests.asyncSetUp(self)
        self.other = SimpleNamespace(
            id=88, guild=self.guild, bot=False, display_name="Luna", joined_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            roles=[self.guild.get_role(int(self.game["role_id"]))])
        people = {member.id: member for member in (self.member, self.other)}
        self.guild.get_member = people.get
        self.people = people
        for member, message in ((self.member, 7001), (self.other, 7002)):
            record = store.ensure(self.guild.id, member.id, directory.membership_epoch(member))
            record = store.save_text(record, about=f"About {member.id}", interests="", looking_for="Mates")
            store.finish_publish(store.start_publish(record, 500, "digest"), message)

    async def open_client(self, **switches):
        bot = SimpleNamespace(get_guild=lambda ident: self.guild if ident == self.guild.id else None, skill_runtime=None)
        client = fixtures.TestClient(fixtures.TestServer(public_api.create_public_api_app(
            bot=bot, skill_runtime=MagicMock(), guild_id=self.guild.id, secret=fixtures.SECRET,
            client_id=fixtures.CLIENT, **switches)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def get(self, path="members", status=200):
        response = await self.call("GET", path)
        self.assertEqual(response.status, status, await response.text())
        return await response.json()

    async def test_list_shows_posted_cards_without_member_ids(self):
        role = self.other.roles[0]
        self.ladder.return_value = (member_cards.progression_ranks.Rank(1, role.id, "Bronze"),)
        body = await self.get()
        self.assertEqual((body["visible"], body["own"]), (True, "7001"))
        self.assertEqual([card["name"] for card in body["cards"]], ["Fixture", "Luna"])
        self.assertEqual(body["cards"][1], {"id": "7002", "name": "Luna", "rank": "Bronze",
                                            "games": ["Example Game"], "platforms": [], "lookingFor": "Mates", "now": None})

    async def test_one_card_adds_level_and_achievements_but_no_xp(self):
        card = await self.get("members/7002")
        self.assertEqual((card["about"], card["level"], card["achievements"]),
                         ("About 88", 7, [{"name": "First Steps", "times": 1}]))
        self.assertEqual(self.progress.await_args.args[3], self.other.id)
        self.assertNotIn("totalXp", card)
        self.progress.side_effect = LookupError("off")
        self.assertIsNone((await self.get("members/7002"))["level"])
        self.assertEqual((await self.get("members/9999", 404))["code"], "gone")

    async def test_a_hidden_card_disappears_at_once_and_can_return(self):
        await self.get()
        await self.put("card", {"visible": False})
        body = await self.get()
        self.assertEqual((body["visible"], [card["name"] for card in body["cards"]]), (False, ["Luna"]))
        await self.get("members/7001", 404)
        await self.put("card", {"visible": True})
        self.assertEqual(len((await self.get())["cards"]), 2)
        await self.put("card", {"visible": "no"}, 400)

    async def test_looking_for_players_ends_by_itself(self):
        game = str(self.game["id"])
        await self.put("looking", {"game": game, "hours": 2}, 409)  # not one of the member's games
        self.member.roles.extend(self.other.roles)
        await self.put("looking", {"game": game, "hours": 3}, 400)
        await self.put("looking", {"game": game, "hours": 2})
        body = await self.get()
        self.assertEqual(body["games"], [{"id": game, "name": "Example Game", "discord": False}])
        self.assertEqual(body["cards"][0]["now"]["game"], "Example Game")
        self.assertIsNone(body["cards"][1]["now"])
        later = time.time() + 2 * 3600 + 1
        with patch.object(looking_now.time, "time", return_value=later):
            self.assertIsNone((await self.get())["cards"][0]["now"])  # even from the kept list
            self.assertEqual(looking_now.current(self.guild), {})
        await self.put("looking", {"game": None, "hours": None})
        self.assertIsNone((await self.get())["cards"][0]["now"])
        await self.put("looking", {"game": game, "hours": 1})
        self.member.joined_at = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.assertEqual(looking_now.current(self.guild), {})

    async def test_a_search_goes_to_discord_only_when_the_website_asks_for_it(self):
        self.member.roles.extend(self.other.roles)
        body = {"game": str(self.game["id"]), "hours": 1}
        await self.put("looking", body)
        self.assertEqual(looking_now.current(self.guild, discord_only=True), {})
        await self.put("looking", {**body, "discord": "yes"}, 400)
        await self.put("looking", {**body, "discord": True})
        self.assertEqual(list(looking_now.current(self.guild, discord_only=True)), [self.member.id])
        await self.put("looking", {"game": None, "hours": None})
        self.assertEqual(looking_now.current(self.guild), {})

    async def test_own_search_is_readable_and_an_informed_one_needs_a_visible_card(self):
        self.member.roles.extend(self.other.roles)
        body = {"game": str(self.game["id"]), "hours": 1, "informed": True}
        await self.put("card", {"visible": False})
        self.assertEqual((await self.put("looking", body, 409))["code"], "no_card")
        self.assertIsNone((await self.get())["looking"])
        await self.put("looking", {**body, "informed": 1}, 400)
        await self.put("looking", {**body, "informed": False})
        own = (await self.get())["looking"]
        self.assertEqual((own["id"], own["game"], own["discord"]), (body["game"], "Example Game", False))
        await self.put("card", {"visible": True})
        await self.put("looking", body)

    async def test_games_from_steam_can_be_searched_and_chosen_without_a_role(self):
        ours = self.game["name"]
        with patch.object(steam_games, "_get", AsyncMock(return_value={"items": [
                {"type": "app", "id": 5, "name": "Shift At Midnight"}, {"type": "app", "id": 6, "name": ours}]})):
            found = await self.get("steam-games?search=shift")
            self.assertEqual((await self.get("steam-games"))["games"], [])
        self.assertEqual(found["games"], [{"id": "steam:5", "name": "Shift At Midnight", "url": "https://store.steampowered.com/app/5"}])
        body = {"game": "steam:5", "hours": 1, "discord": True}
        with patch.object(steam_games, "name", AsyncMock(return_value="Shift At Midnight")) as name:
            await self.put("looking", {**body, "informed": True}, 400)
            await self.put("looking", {**body, "hours": 3}, 400)
            await self.put("looking", {**body, "game": "steam:5x"}, 409)
            name.assert_not_awaited()
            await self.put("looking", {**body, "informed": False})
            for wrong in (None, ours):
                name.return_value = wrong
                self.assertEqual((await self.put("looking", body, 409))["code"], "no_game")
            name.side_effect = steam_games.Unavailable
            self.assertEqual((await self.put("looking", body, 503))["code"], "steam_unavailable")
        shown = await self.get()
        self.assertEqual(shown["steam"], {"discord": False})
        self.assertEqual((shown["looking"]["id"], shown["looking"]["game"], shown["looking"]["discord"]),
                         ("steam:5", "Shift At Midnight", False))
        self.assertEqual(shown["cards"][0]["now"], {key: shown["looking"][key] for key in ("game", "until", "url")})
        self.assertEqual(list(looking_now.current(self.guild, discord_only=True)), [self.member.id])
        with patch.object(steam_games, "_get", AsyncMock(side_effect=steam_games.Unavailable)):
            self.assertEqual((await self.get("steam-games?search=shift", 503))["code"], "steam_unavailable")

    async def test_phones_register_only_when_messages_are_set_up(self):
        body = {"token": "fixture:abc", "on": True, "language": "de", "platform": "android"}
        self.assertFalse((await self.get())["alerts"])
        self.assertEqual((await self.put("looking-alerts", body, 409))["code"], "not_offered")
        await self.put("looking-alerts", {**body, "on": False})
        self.member.roles.extend(self.other.roles)
        search = {"game": str(self.game["id"]), "hours": 1}
        with patch.object(looking_alerts, "available", return_value=True), \
                patch.object(looking_alerts, "started") as started:
            self.assertTrue((await self.get())["alerts"])
            for wrong in ({**body, "token": ""}, {**body, "token": "x" * 4097}, {**body, "on": 1}, {**body, "language": None},
                          {**body, "platform": "ios"}, {"token": "fixture:abc", "on": True, "language": "de"}):
                await self.put("looking-alerts", wrong, 400)
            await self.put("looking-alerts", body)
            await self.put("looking", search)
            started.assert_not_called()
            await self.put("looking", {**search, "informed": True})
            self.assertEqual(started.call_args.args[3], "7001")
        self.assertEqual(looking_alerts._load(self.guild.id)[str(self.member.id)]["fixture:abc"]["language"], "de")
        await self.put("looking-alerts", {**body, "on": False})
        self.assertEqual(looking_alerts._load(self.guild.id), {})

    async def test_members_who_left_or_rejoined_are_missing(self):
        self.other.joined_at = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.assertEqual([card["id"] for card in (await self.get())["cards"]], ["7001"])
        await self.get("members/7002", 404)

    async def test_only_signed_in_members_see_cards(self):
        self.verified.return_value = None
        self.assertEqual((await self.get(status=403))["code"], "sign_in_required")
        self.verified.return_value = self.member.id
        self.member.pending = True
        self.assertEqual((await self.get("members/7002", 403))["code"], "rules_first")
        client = await self.open_client()
        self.assertEqual((await self.call("GET", "members", client=client)).status, 404)

    async def test_leaving_the_server_deletes_the_choice(self):
        website_consent.set_consent(website_consent.CARD_HIDDEN, self.member, True)
        website_consent.forget(self.guild.id, self.member.id)
        self.assertFalse(website_consent.given(website_consent.CARD_HIDDEN, self.member))


if __name__ == "__main__":
    unittest.main()
