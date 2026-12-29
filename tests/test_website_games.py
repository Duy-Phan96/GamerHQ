"""Player numbers per game for the website: totals only, and only for games with enough players."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import test_bot_posts as fixtures
from database import db
from hosts.gamerhq import public_api
from services import role_service


class GameNumbersTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        self.game_ids, self.platforms = iter(range(9000, 9100)), {}
        self.people = {ident: SimpleNamespace(id=ident, bot=True, roles=[]) for ident in range(5000, 5009)}
        self.bots = list(self.people.values())
        self.guild.members = self.people.values()  # Follows every member added later.
        with db.connect() as conn:
            conn.execute("DELETE FROM games")
        mapping = patch.object(role_service, "preference_roles", side_effect=lambda guild: self.platforms)
        mapping.start()
        self.addCleanup(mapping.stop)

    def role(self, role_id, members):
        role = SimpleNamespace(id=role_id)
        for ident in members:
            self.people.setdefault(ident, SimpleNamespace(id=ident, bot=False, roles=[])).roles.append(role)
        for bot in self.bots:
            bot.roles.append(role)
        return role

    def game(self, name, members):
        role_id = next(self.game_ids)
        self.role(role_id, members)
        with db.connect() as conn:
            conn.execute("INSERT INTO games(name,emoji,display_group,active,selectable,role_id) "
                         "VALUES(?,'x','A',1,1,?)", (name, role_id))

    async def read(self):
        return {game["name"]: game for game in (await public_api.games(None, self.guild))["games"]}

    async def test_numbers_without_bots_highest_first(self):
        self.game("Minecraft", range(100, 110))
        self.game("Overwatch 2", range(100, 108))
        self.game("Tetris", range(107, 110))
        self.game("Rare", range(100, 102))
        self.platforms = {"pc": self.role(8001, range(100, 104)), "xbox": self.role(8002, range(100, 106)),
                          "mobile": self.role(8003, (100, 101, 900, 901))}
        found = await self.read()
        self.assertEqual({key: found["Minecraft"][key] for key in ("players", "platforms", "alsoPlay")}, {
            "players": 10,
            "platforms": [{"name": "Xbox", "players": 6}, {"name": "PC", "players": 4}],
            "alsoPlay": [{"name": "Overwatch 2", "players": 8}, {"name": "Tetris", "players": 3}]})
        self.assertNotIn("9000", json.dumps(found))

    async def test_no_field_below_eight_players(self):
        self.game("Seven", range(7))
        self.game("Eight", range(8))
        found = await self.read()
        self.assertEqual(set(found["Seven"]), {"name", "tags"})
        self.assertEqual(found["Eight"]["players"], 8)
        self.assertEqual(found["Eight"]["platforms"], [])

    async def test_at_most_five_other_games(self):
        for index in range(7):
            self.game(f"Game {index}", range(8 + index))
        also = (await self.read())["Game 6"]["alsoPlay"]
        self.assertEqual([item["name"] for item in also], [f"Game {index}" for index in (5, 4, 3, 2, 1)])

    async def test_a_game_named_like_a_platform_is_counted_on_its_own(self):
        self.game("Mobile", range(8))
        self.platforms = {"mobile": self.role(8001, range(3))}
        self.assertEqual({key: (await self.read())["Mobile"][key] for key in ("players", "platforms", "alsoPlay")},
                         {"players": 8, "platforms": [{"name": "Mobile", "players": 3}], "alsoPlay": []})
