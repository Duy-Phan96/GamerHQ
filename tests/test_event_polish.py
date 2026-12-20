"""Events V2 polish: fixed voice place, reminder links, local time and event announcements."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import bot_posts, event_announcements, event_reminders, event_voice_place
from services import public_event_cards as cards

ITEM = {"eventId": "raid", "name": "Meet & Greet", "startAt": 2000000000, "voiceEnabled": False}


def voice(ident=555, guild_id=1):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id, channel.name, channel.guild = ident, "Chill Lounge", SimpleNamespace(id=guild_id)
    return channel


class VoicePlaceTests(unittest.TestCase):
    def setUp(self):
        db.init_db()
        db.set_setting(event_voice_place.key(1, "raid"), "")

    def test_round_trip_and_only_existing_voice_channels_resolve(self):
        self.assertIsNone(event_voice_place.get(1, "raid"))
        event_voice_place.set_place(1, "raid", 555)
        self.assertEqual(event_voice_place.get(1, "raid"), 555)
        place = voice()
        guild = SimpleNamespace(id=1, get_channel=lambda ident: place if ident == 555 else None)
        self.assertIs(event_voice_place.resolve(guild, "raid"), place)
        text = MagicMock(spec=discord.TextChannel)
        self.assertIsNone(event_voice_place.resolve(SimpleNamespace(id=1, get_channel=lambda _: text), "raid"))
        event_voice_place.set_place(1, "raid", None)
        self.assertIsNone(event_voice_place.resolve(guild, "raid"))


class ReminderMessageTests(unittest.TestCase):
    guild = SimpleNamespace(id=1)

    def test_fixed_voice_place_adds_join_voice_link(self):
        text, view = event_reminders.message_content(ITEM, self.guild, None, voice(), None)
        self.assertIn("Chill Lounge", text)
        self.assertIn("your local time", text)
        self.assertEqual([(b.label, b.url) for b in view.children],
                         [("Join Voice", "https://discord.com/channels/1/555")])

    def test_public_event_without_private_chat_links_its_card(self):
        url = "https://discord.com/channels/1/7/8"
        text, view = event_reminders.message_content({**ITEM, "voiceEnabled": True}, self.guild, None, None, url)
        self.assertIn("Join Event Voice", text)
        self.assertEqual([(b.label, b.url) for b in view.children], [("Open Event", url)])

    def test_personal_dm_says_how_to_turn_reminders_off(self):
        url = "https://discord.com/channels/1/7/8"
        text, _ = event_reminders.message_content(ITEM, self.guild, None, None, url, personal=True)
        self.assertIn("DM Reminder", text)
        self.assertIn("My Options", text)
        chat, _ = event_reminders.message_content(ITEM, self.guild, None, None, url)
        self.assertNotIn("DM Reminder", chat)

    def test_without_any_destination_keeps_my_events_hint(self):
        text, view = event_reminders.message_content(ITEM, self.guild, None)
        self.assertIn("My Events", text)
        self.assertIsNone(view)


class PublicCardTests(unittest.TestCase):
    def card(self, **extra):
        return cards.PublicCard("raid", "Meet & Greet", "", "Chat and party games", "10", 2000000000, 0, 20,
                                True, official=True, **extra)

    def test_card_shows_description_relative_time_and_voice_place(self):
        embed = cards.render(1, self.card(voice_channel_id=555))
        self.assertEqual(embed.description, "Chat and party games")
        fields = {field.name: field.value for field in embed.fields}
        self.assertIn("<t:2000000000:R>", fields["Date"])
        self.assertEqual(fields["Voice"], "🔊 <#555>")
        view = cards.controls(1, self.card(voice_channel_id=555))
        self.assertIsNone(view.children[-1].url)  # player-only, checked on click
        self.assertEqual(view.children[-1].custom_id, f"gamerhq:lfg-card:voice:{cards.card_token(1, 'raid')}:2000000000")

    def test_card_without_place_keeps_controls(self):
        view = cards.controls(1, self.card())
        self.assertEqual([item.label for item in view.children], ["Join", "Leave", "Details", "Share"])


class AnnouncementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.state = {"id": "raid", "status": "active", "ownerId": "10", "nextSession": {"startAt": 2000000000},
                      "config": {"name": "Meet & Greet", "visibility": "public", "kind": "recurring",
                                 "description": "Get to know each other @everyone"}}
        self.pid = event_announcements.post_id(1, "raid", 2000000000)
        for key in (f"bot_post:1:{self.pid}", f"bot_post_event:1:{self.pid}", event_voice_place.key(1, "raid")):
            db.set_setting(key, "")
        with db.connect() as conn:
            conn.execute("DELETE FROM settings WHERE key=?", (f"bot_post:1:{self.pid}",))

    def test_text_parses_as_editable_post_for_community_events(self):
        body = event_announcements.text(None, self.state, 2000000000, voice(), "https://discord.com/channels/1/7/8")
        post = bot_posts.parse(body, self.pid)
        self.assertEqual(post.channel, "event-announcements")
        self.assertEqual(post.title, "📣 Meet & Greet")
        self.assertIn("<t:2000000000:F>", post.community)
        self.assertIn("<#555>", post.community)
        self.assertIn("every week", post.community)
        self.assertNotIn("@everyone", post.community)

    async def test_announce_offers_one_owner_preview_and_send_uses_it(self):
        guild = SimpleNamespace(id=1, owner_id=10, get_channel=lambda _: None, channels=[], text_channels=[])
        log = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(jump_url="https://discord.com/x")))
        interaction = SimpleNamespace(guild=guild, followup=SimpleNamespace(send=AsyncMock()))
        with patch("services.event_announcements.ensure_channel", AsyncMock()), \
                patch("services.bot_posts.target_channel", return_value=object()), \
                patch("services.server_log_service.channel", return_value=log), \
                patch("services.event_reminders.public_card_url", return_value=None):
            await event_announcements.announce(interaction, self.state)
            await event_announcements.announce(interaction, self.state)
        log.send.assert_awaited_once()
        self.assertIsInstance(log.send.await_args.kwargs["view"], bot_posts.PostReviewView)
        self.assertEqual(bot_posts.state(1, self.pid), "offered")
        self.assertEqual(bot_posts.load_for(1, self.pid).title, "📣 Meet & Greet")
        self.assertIn("already prepared", interaction.followup.send.await_args.args[0])

    async def test_private_event_cannot_be_announced(self):
        self.state["config"]["visibility"] = "private"
        with self.assertRaisesRegex(ValueError, "public"):
            await event_announcements.announce(SimpleNamespace(guild=SimpleNamespace(id=1)), self.state)



class AnnouncementChannelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        db.set_setting(event_announcements.channel_key(7), "")
        db.set_setting("managed_category:7:events", "300")
        self.everyone, self.me = object(), object()
        self.parent = MagicMock(spec=discord.CategoryChannel)
        self.parent.id, self.parent.overwrites = 300, {}
        created = MagicMock(spec=discord.TextChannel)
        created.id, created.name, created.category_id = 401, "📣・event-announcements", 300
        self.parent.create_text_channel = AsyncMock(return_value=created)
        self.created = created
        self.text = []
        channels = {300: self.parent, 401: created}
        self.guild = SimpleNamespace(id=7, default_role=self.everyone, me=self.me, text_channels=self.text,
                                     get_channel=lambda ident: channels.get(ident) if ident in self.live() else None)

    def live(self):
        return {300} | {c.id for c in self.text}

    async def test_creates_read_only_channel_once_then_reuses_stored_id(self):
        found = await event_announcements.ensure_channel(self.guild)
        self.assertIs(found, self.created)
        args = self.parent.create_text_channel.await_args
        rights = args.kwargs["overwrites"]
        self.assertFalse(rights[self.everyone].send_messages)
        self.assertTrue(rights[self.everyone].view_channel)
        self.assertTrue(rights[self.me].send_messages)
        self.text.append(self.created)
        self.assertIs(await event_announcements.ensure_channel(self.guild), self.created)
        self.parent.create_text_channel.assert_awaited_once()

    async def test_adopts_existing_channel_in_events_and_refuses_duplicates(self):
        existing = MagicMock(spec=discord.TextChannel)
        existing.id, existing.name, existing.category_id = 402, "event-announcements", 300
        self.text.append(existing)
        self.assertIs(await event_announcements.ensure_channel(self.guild), existing)
        self.parent.create_text_channel.assert_not_awaited()
        db.set_setting(event_announcements.channel_key(7), "")
        self.text.append(existing)
        with self.assertRaisesRegex(ValueError, "Several"):
            await event_announcements.ensure_channel(self.guild)


if __name__ == "__main__":
    unittest.main()


class PublicCardDetailsAndVoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        db.set_setting(event_voice_place.key(1, "raid"), "")
        self.state = {"id": "raid", "status": "active", "ownerId": "10", "members": ["10"], "summary": "Every Monday at 19:00",
                      "config": {"name": "Meet & Greet", "visibility": "public", "maxPlayers": 20,
                                 "description": "Chat and party games", "voiceEnabled": False}}
        self.result = {"state": self.state, "history": {"occurrences": [
            {"startAt": 2000000000, "participants": ["10", "30"], "status": "scheduled"}]}}

    def interaction(self, user):
        member = SimpleNamespace(id=user, guild_permissions=SimpleNamespace(administrator=False, manage_guild=False),
                                 roles=[])
        guild = SimpleNamespace(id=1, owner_id=1, get_channel=lambda _: None)
        return SimpleNamespace(user=member, guild=guild, followup=SimpleNamespace(send=AsyncMock()))

    async def test_join_voice_requires_joining_first(self):
        from cogs import event_manager
        interaction = self.interaction(99)
        with patch("cogs.event_manager.call", AsyncMock(return_value=self.result)), \
                patch("cogs.event_manager.can_manage", return_value=False), \
                patch("cogs.event_manager.join_event_voice", AsyncMock()) as join:
            await event_manager.public_card_voice(interaction, "raid", 2000000000)
        self.assertIn("Join the event first", interaction.followup.send.await_args.args[0])
        join.assert_not_awaited()

    async def test_player_gets_the_voice(self):
        from cogs import event_manager
        interaction = self.interaction(30)
        with patch("cogs.event_manager.call", AsyncMock(return_value=self.result)), \
                patch("cogs.event_manager.can_manage", return_value=False), \
                patch("cogs.event_manager.join_event_voice", AsyncMock()) as join:
            await event_manager.public_card_voice(interaction, "raid", 2000000000)
        join.assert_awaited_once()

    async def test_details_tell_about_the_event_and_options_only_for_players(self):
        from cogs import event_manager
        for user, has_options in ((30, True), (99, False)):
            interaction = self.interaction(user)
            with patch("cogs.event_manager.call", AsyncMock(return_value=self.result)), \
                    patch("cogs.event_manager.can_manage", return_value=False):
                await event_manager.send_event_details(None, interaction, "raid", 2000000000)
            kwargs = interaction.followup.send.await_args.kwargs
            embed = kwargs["embed"]
            self.assertEqual(embed.description, "Chat and party games")
            fields = {f.name: f.value for f in embed.fields}
            self.assertIn("<@30>", fields["Players (2/20)"])
            self.assertEqual(fields["Schedule"], "Every Monday at 19:00")
            self.assertEqual(fields["Type"], "📅 One-time event")
            self.assertEqual(kwargs["view"].manage.disabled, not has_options)


class GameLinkAndDmToggleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        from services import event_game_link
        self.link = event_game_link
        for key in (event_game_link.key(1, "raid"), event_game_link.post_key(1, "raid"),
                    event_reminders.dm_key(1, "10")):
            db.set_setting(key, "")

    def test_only_library_game_roles_are_accepted(self):
        game = {"id": 5, "name": "Valorant", "role_id": 700, "channel_id": 800}
        with patch("database.db.get_all_games", return_value=[game]):
            self.assertEqual(self.link.game_for_role(700)["name"], "Valorant")
            self.assertIsNone(self.link.game_for_role(701))

    def test_game_text_matches_library_game_by_name_or_alias(self):
        games = [{"id": 5, "name": "Valorant", "role_id": 700, "channel_id": 800, "aliases_json": '["valo"]'},
                 {"id": 6, "name": "Age of Empires", "role_id": 701, "channel_id": 801, "aliases_json": "[]"},
                 {"id": 7, "name": "Age of Wonders", "role_id": 702, "channel_id": 802, "aliases_json": "[]"},
                 {"id": 8, "name": "No Role Game", "role_id": None, "channel_id": None, "aliases_json": "[]"}]
        with patch("database.db.get_all_games", return_value=games):
            self.assertEqual(self.link.match_game("valorant ")["id"], 5)
            self.assertEqual(self.link.match_game("Valo")["id"], 5)
            self.assertEqual(self.link.match_game("empires")["id"], 6)
            self.assertIsNone(self.link.match_game("Age of"))  # ambiguous
            self.assertIsNone(self.link.match_game("No Role Game"))
            self.assertIsNone(self.link.match_game("Chess"))

    async def test_card_copy_in_game_channel_once_per_session_and_retired(self):
        game = {"id": 5, "name": "Valorant", "role_id": 700, "channel_id": 800}
        self.link.set_role(1, "raid", 700)
        sent = SimpleNamespace(id=900, author=SimpleNamespace(id=999), delete=AsyncMock())
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 800
        channel.send = AsyncMock(return_value=sent)
        channel.fetch_message = AsyncMock(return_value=sent)
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True, embed_links=True)
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=999), get_channel=lambda ident: channel if ident == 800 else None)
        card = SimpleNamespace(event_id="raid", start_at=2000000000)
        with patch("database.db.get_all_games", return_value=[game]):
            await self.link.sync(guild, card, discord.Embed(title="x"), "https://discord.com/channels/1/2/3")
            await self.link.sync(guild, card, discord.Embed(title="x"), "https://discord.com/channels/1/2/3")
            channel.send.assert_awaited_once()
            await self.link.retire(guild, "raid")
        sent.delete.assert_awaited_once()

    async def test_members_can_turn_reminder_dms_off(self):
        self.assertTrue(event_reminders.dm_enabled(1, "10"))
        event_reminders.set_dm_enabled(1, "10", False)
        self.assertFalse(event_reminders.dm_enabled(1, "10"))
        runtime = MagicMock()
        runtime.call_management = AsyncMock(return_value={"reminders": [{**ITEM, "eventRevision": 1, "occurrenceRevision": 1,
            "sendBefore": ITEM["startAt"], "card": None, "targets": ["10", "11"]}]})
        runtime.registry.contains.return_value = True
        runtime.state.is_enabled = AsyncMock(return_value=True)
        runtime.manager.is_running.return_value = True
        exposed = [SimpleNamespace(id=c) for c in event_reminders.CONTRACTS]
        runtime.registry.get.return_value.manifest.management_apis.exposes = exposed
        guild = SimpleNamespace(id=1, unavailable=False, get_channel=lambda _: None)
        with patch.object(event_reminders, "owns_events", return_value=True), \
                patch.object(event_reminders, "verified_card", AsyncMock(return_value=None)), \
                patch.object(event_reminders, "dispatch", AsyncMock(return_value=True)) as dispatch, \
                patch.object(event_reminders.time, "time", return_value=ITEM["startAt"] - 30):
            await event_reminders.sync(runtime, guild)
        self.assertEqual([call.args[3] for call in dispatch.await_args_list], ["11"])
        event_reminders.set_dm_enabled(1, "10", True)
