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
        self.roles, self.platforms = {}, {}
        self.guild.get_role.side_effect = self.roles.get
        with db.connect() as conn:
            conn.execute("DELETE FROM games")

        def platform(guild, kind, key):
            if key not in self.platforms:
                raise ValueError("Role mapping missing.")
            return self.platforms[key]
        mapping = patch.object(role_service, "preference_role", side_effect=platform)
        mapping.start()
        self.addCleanup(mapping.stop)

    def role(self, *members):
        bots = [SimpleNamespace(id=5000 + index, bot=True) for index in range(9)]
        return SimpleNamespace(members=[SimpleNamespace(id=ident, bot=False) for ident in members] + bots)

    def game(self, name, members):
        role_id = 9000 + len(self.roles)
        self.roles[role_id] = self.role(*members)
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
        self.platforms = {"pc": self.role(*range(100, 104)), "xbox": self.role(*range(100, 106)),
                          "mobile": self.role(100, 101, 900, 901)}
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
