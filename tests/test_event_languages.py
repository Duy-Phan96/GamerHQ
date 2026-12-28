"""Languages and game on events and streamer cards (owner wish 2026-12-24), offline."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.event_editor import GameView, SkillEventEditor
from cogs.event_manager import details_embed
from database import db
from services import discord_scheduled_events, event_announcements, event_calendar, event_languages as languages
from services import public_event_cards as cards
from services import streamer_area, streamer_schedule

GUILD = 7241


def card(**kwargs):
    return cards.PublicCard("e", "Night", "Valorant", "", "60", 2_000_000_000, 0, 5, True, **kwargs)


class LanguageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        for key in (languages.key(GUILD, "e"), streamer_area.card_key(GUILD, 60)):
            db.set_setting(key, "")
        self.guild = SimpleNamespace(id=GUILD, get_channel=lambda _: None, get_member=lambda _: None)

    def test_list_fits_a_select_and_has_unique_flags(self):
        self.assertLessEqual(len(languages.LANGUAGES), 24)
        self.assertEqual(len({flag for flag, *_ in languages.LANGUAGES.values()}), len(languages.LANGUAGES))

    def test_parse_keeps_the_main_language_first(self):
        for text, expected in (("", ()), ("German", ("de",)), ("Deutsch, english", ("de", "en")), ("en/de", ("en", "de")),
                               ("🇩🇪🇬🇧", ("de", "en")), ("English und Tiếng Việt", ("en", "vi")),
                               ("English German", ("en", "de")), ("en, English", ("en",))):
            self.assertEqual(languages.parse(text), expected, text)
        for text in ("Klingon", "en, de, fr"):
            with self.assertRaises(ValueError):
                languages.parse(text)

    def test_own_choice_wins_over_streamer_card_and_none_is_remembered(self):
        db.set_setting(streamer_area.card_key(GUILD, 60), json.dumps({"languages": ["de"]}))
        self.assertEqual(languages.resolve(GUILD, "e", "60", True), ("de",))
        self.assertEqual(languages.resolve(GUILD, "e", "60", False), ())
        languages.set_languages(GUILD, "e", ["en", "de", "fr", "xx"])
        self.assertEqual(languages.resolve(GUILD, "e", "60", True), ("en", "de"))
        languages.set_languages(GUILD, "e", [])
        self.assertEqual(languages.resolve(GUILD, "e", "60", True), ())
        db.set_setting(languages.key(GUILD, "e"), "not json")
        self.assertIsNone(languages.get(GUILD, "e"))

    def test_every_view_shows_flags_and_game(self):
        languages.set_languages(GUILD, "e", ["en", "de"])
        state = {"id": "e", "ownerId": "60", "config": {"name": "Night", "game": "Valorant", "maxPlayers": 5}}
        shown = cards.with_voice_places(self.guild, {"e": card()})["e"]
        for embed in (cards.render(GUILD, shown), details_embed(self.guild, state, None, 2_000_000_000)):
            fields = {field.name: field.value for field in embed.fields}
            self.assertEqual((fields["Game"], fields["Language"]), ("[Valorant](https://playvalorant.com)", "🇬🇧 English · 🇩🇪 German"))
        self.assertIn("**Language:** 🇬🇧 English · 🇩🇪 German",
                      event_announcements.text(self.guild, state, 2_000_000_000))
        session = languages.attach(GUILD, event_calendar.Session("e", "Night", "Valorant", "60", 2_000_000_000, 0, 5, True))
        self.assertIn("🎮 Valorant · 🇬🇧 🇩🇪", event_calendar.entry(self.guild, session))
        self.assertIn("Night 🇬🇧 🇩🇪 (Valorant)", streamer_schedule.render(self.guild, [shown]))
        entry = discord_scheduled_events.payload(self.guild, state, 2_000_000_000, 60, languages=("en", "de"))
        self.assertEqual(entry["description"], "🎮 Valorant\n💬 🇬🇧 English · 🇩🇪 German")

    async def test_changed_language_edits_the_posted_card_once(self):
        channel, message = MagicMock(spec=discord.TextChannel), MagicMock()
        channel.id, message.id, message.edit = 9, 11, AsyncMock()
        channel.send = AsyncMock(return_value=message)
        cards.save(GUILD, "e", None)
        with patch.object(cards, "_message", AsyncMock(return_value=None)):
            await cards.publish(self.guild, channel, card())
        with patch.object(cards, "_message", AsyncMock(return_value=message)):
            for _ in range(2):
                await cards.publish(self.guild, channel, card(), cards.load(GUILD, "e"))
            message.edit.assert_not_awaited()
            for _ in range(2):
                await cards.publish(self.guild, channel, card(languages=("de",)), cards.load(GUILD, "e"))
        message.edit.assert_awaited_once()

    def interaction(self):
        return SimpleNamespace(user=SimpleNamespace(id=10), guild=SimpleNamespace(id=GUILD),
                               response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock(), defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    async def test_builder_asks_for_and_saves_languages(self):
        editor = SkillEventEditor(10, (), {"name": "Night"}, guild_id=GUILD)
        self.assertIn("**🎮 Game:** Not set", editor.content())
        self.assertIn("**💬 Language:** Not set", editor.content())
        page = GameView(editor)
        main, second = page.language_selects
        second._values = ["en"]
        early = self.interaction()
        await second.callback(early)
        early.response.send_message.assert_awaited_once()
        for select, value in ((main, "de"), (second, "en")):
            select._values = [value]
            await select.callback(self.interaction())
        self.assertIsNone(editor.languages)  # draft page until Apply
        await page.apply.callback(self.interaction())
        self.assertIn("🇩🇪 German · 🇬🇧 English", editor.content())
        editor.reviewed = json.dumps(editor.draft, sort_keys=True)
        with patch("cogs.event_manager.call", AsyncMock(return_value={"event": {"id": "e"}})) as api:
            await editor.save(self.interaction())
        self.assertNotIn("languages", api.await_args_list[0].args[2])  # the Skill never sees them
        self.assertEqual(languages.get(GUILD, "e"), ("de", "en"))
        main._values = ["none"]
        page = GameView(SkillEventEditor(10, (), {"name": "Night"}, event_id=None, guild_id=GUILD))
        page.language_selects[0]._values = ["none"]
        await page.language_selects[0].callback(self.interaction())
        self.assertEqual(page.languages, ())

    async def test_choosing_a_game_updates_its_channel_link(self):
        editor = SkillEventEditor(10, (), {"name": "Night", "game": "Old"}, guild_id=GUILD)
        editor.game_role = 5
        with patch.object(db, "get_all_games", return_value=[{"name": "Valorant", "role_id": 77}]):
            page = GameView(editor)
            select = page.selector
            select._values = [next(o.value for o in select.options if o.label == "Valorant")]
            await select.callback(self.interaction())
            await page.apply.callback(self.interaction())
        self.assertEqual((editor.draft["game"], editor.game_role), ("Valorant", 77))

    def library(self):
        games = [{"name": f"Game {n:03}", "role_id": 1000 + n} for n in range(143)]
        return [*games, {"name": "Path of Exile 2", "role_id": 77, "aliases_json": '["Path of Exile", "PoE"]'}]

    async def test_every_library_game_can_be_reached(self):
        editor = SkillEventEditor(10, (), {"name": "Night", "game": "Typed Game"}, guild_id=GUILD)
        with patch.object(db, "get_all_games", return_value=self.library()):
            page = GameView(editor)
            seen = set()
            while True:
                labels = [option.label for option in page.selector.options]
                self.assertLessEqual(len(labels), 25)
                self.assertEqual(labels[:4], ["No game", "Other Games", "Party & Chill", "Typed Game"])
                self.assertLess(len(page.content()), 2000)
                seen.update(labels[4:])
                if page.next.disabled:
                    break
                await page.next.callback(self.interaction())
            self.assertEqual(seen, {game["name"] for game in self.library()})
            page.selector._values = [next(o.value for o in page.selector.options if o.label == "Path of Exile 2")]
            await page.selector.callback(self.interaction())
            await page.apply.callback(self.interaction())
            self.assertEqual((editor.draft["game"], editor.game_role), ("Path of Exile 2", 77))
            self.assertIn("Path of Exile 2", GameView(editor).shown_games())  # reopens on its page

    async def test_search_finds_a_game_by_alias_and_general_choices_have_no_channel(self):
        editor = SkillEventEditor(10, (), {"name": "Night"}, guild_id=GUILD)
        editor.game_role = 5
        with patch.object(db, "get_all_games", return_value=self.library()):
            page = GameView(editor)
            await page.search(self.interaction(), "path of exile")
            self.assertEqual(page.shown_games(), ["Path of Exile 2"])
            missing = self.interaction()
            await page.search(missing, "Unknown")
            missing.response.send_message.assert_awaited_once()
            self.assertEqual(page.shown_games(), ["Path of Exile 2"])
            await page.search(self.interaction(), "")
            self.assertEqual(len(page.found), 144)
            page.selector._values = ["2"]
            await page.selector.callback(self.interaction())
            await page.apply.callback(self.interaction())
        self.assertEqual((editor.draft["game"], editor.game_role), ("Party & Chill", None))

    async def test_streamer_card_languages(self):
        data = streamer_area.card_payload("https://twitch.tv/x", "Valorant", "Wed", "Hi", "Deutsch, English")
        self.assertEqual(data["languages"], ["de", "en"])
        member = SimpleNamespace(id=60, display_name="S")
        fields = {f.name: f.value for f in streamer_area.render_card(member, data)[0].fields}
        self.assertEqual(fields["Language"], "🇩🇪 German · 🇬🇧 English")
        old = {key: value for key, value in data.items() if key != "languages"}
        self.assertNotIn("Language", [f.name for f in streamer_area.render_card(member, old)[0].fields])
        modal = streamer_area.StreamerCardModal(GUILD, 60, data)
        self.assertEqual(modal.languages.default, "German, English")
        self.assertEqual(len(modal.children), 5)
