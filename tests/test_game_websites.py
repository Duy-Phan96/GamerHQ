"""The Game field of event cards links to the official website of the game."""
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cogs.event_manager import details_embed
from services import game_websites
from services.event_game_link import GENERAL_CHOICES
from services.public_event_cards import PublicCard, render


def game_field(embed):
    return next(field.value for field in embed.fields if field.name == "Game")


def card(game):
    return PublicCard("e", "Community Night", game, "", "123", 1_800_000_000, 1, 5, False)


class GameWebsiteTests(unittest.TestCase):
    def test_every_website_is_a_plain_https_link(self):
        websites = game_websites.WEBSITES
        for name, url in websites.items():
            self.assertRegex(url, r"^https://[A-Za-z0-9.-]+(/[^\s()<>\[\]]*)?$", name)
            self.assertNotRegex(url, re.compile("gamerhq", re.I), name)
        self.assertEqual(len({game_websites._norm(name) for name in websites}), len(websites))

    def test_library_games_have_a_website(self):
        games = json.loads(game_websites.SEED.read_text(encoding="utf-8"))["games"]
        missing = {game["name"] for game in games if not game_websites.website(game["name"])}
        self.assertEqual(missing, {"SUPERVIVE"})  # no official page found; add new games to WEBSITES
        # The live library keeps these series as one game that is not in the seed.
        self.assertEqual(game_websites.website("Age of Empires"), "https://www.ageofempires.com")
        self.assertEqual(game_websites.website("Warhammer 40,000"), "https://warhammer40000.com")

    def test_name_alias_and_spelling_find_the_website(self):
        poe2 = game_websites.website("Path of Exile 2")
        self.assertEqual(poe2, "https://pathofexile2.com")
        self.assertEqual(game_websites.website("  path of exile 2 "), poe2)
        self.assertEqual(game_websites.website("PoE2"), poe2)
        # The library keeps both under one entry, but they are two games with two websites.
        self.assertEqual(game_websites.website("Path of Exile"), "https://www.pathofexile.com")

    def test_board_game_arena_is_an_event_choice_and_links_to_its_start_page_only(self):
        self.assertIn("Board Game Arena", GENERAL_CHOICES)
        self.assertEqual(game_field(render(10, card("Board Game Arena"))),
                         "[Board Game Arena](https://boardgamearena.com)")

    def test_free_text_stays_plain_text(self):
        for text in ("", "Other Games", "Party & Chill", "Path of Exile 2 and chill", "Path", "🎮"):
            self.assertIsNone(game_websites.website(text), text)
            self.assertEqual(game_websites.linked(text, text), text)
        self.assertEqual(game_websites.linked("Path of Exile 2]", "Path of Exile 2]"), "Path of Exile 2]")

    def test_card_and_details_link_the_game(self):
        expected = "[Path of Exile 2](https://pathofexile2.com)"
        self.assertEqual(game_field(render(10, card("Path of Exile 2"))), expected)
        self.assertEqual(game_field(render(10, card("Party & Chill"))), "Party & Chill")
        state = {"id": "e", "ownerId": "123", "config": {"name": "Night", "game": "Path of Exile 2", "maxPlayers": 5}}
        with patch("services.event_cohosts.get", return_value=()), \
                patch("services.event_languages.for_state", return_value=()):
            embed = details_embed(SimpleNamespace(id=10), state, None, 1_800_000_000)
        self.assertEqual(game_field(embed), expected)


if __name__ == "__main__":
    unittest.main()
