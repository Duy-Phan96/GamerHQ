"""Owner feedback 2026-12-20: co-hosts, @name mentions, editing a sent post, legacy streamer channels."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import bot_posts, event_announcements, event_cohosts
from services import public_event_cards as cards


class CohostTests(unittest.TestCase):
    def setUp(self):
        db.init_db()
        db.set_setting(event_cohosts.key(1, "meet"), "")

    def test_round_trip_limit_and_mentions(self):
        self.assertEqual(event_cohosts.get(1, "meet"), [])
        event_cohosts.set_hosts(1, "meet", [20, 20, 30, 40, 50])
        self.assertEqual(event_cohosts.get(1, "meet"), [20, 30, 40])
        self.assertEqual(event_cohosts.mentions("10", [10, 20]), ["<@10>", "<@20>"])
        db.set_setting(event_cohosts.key(1, "meet"), "not json")
        self.assertEqual(event_cohosts.get(1, "meet"), [])

    def test_card_and_announcement_name_all_hosts(self):
        card = cards.PublicCard("meet", "Meet & Greet", "", "Hi", "10", 2000000000, 0, 20, True, cohost_ids=(20,))
        field = next(f for f in cards.render(1, card).fields if f.name == "Hosts")
        self.assertEqual(field.value, "<@10>, <@20>")
        single = cards.PublicCard("meet", "Meet & Greet", "", "Hi", "10", 2000000000, 0, 20, True)
        self.assertIn("Organizer", [f.name for f in cards.render(1, single).fields])
        event_cohosts.set_hosts(1, "meet", [20])
        state = {"id": "meet", "ownerId": "10", "config": {"name": "Meet & Greet", "kind": "recurring"}}
        body = event_announcements.text(SimpleNamespace(id=1), state, 2000000000)
        self.assertIn("**Hosts:** <@10>, <@20>", body)


def member(ident, name, display=None, bot=False):
    return SimpleNamespace(id=ident, name=name, global_name=None, display_name=display or name, nick=None, bot=bot)


class MentionTests(unittest.TestCase):
    def test_unique_names_become_mentions(self):
        guild = SimpleNamespace(members=[member(1, "davepacho__", "Dave"), member(2, "kamex"),
                                         member(3, "sam"), member(4, "Sam2", "sam"), member(5, "bot", bot=True)])
        text = bot_posts.user_mentions(guild, "With @Dave and @kamex, not @sam or @everyone or mail@x.de")
        self.assertEqual(text, "With <@1> and <@2>, not @sam or @everyone or mail@x.de")


class SentPostEditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.pid = "event-1-meet-2000000000"
        body = "---\nchannel: event-announcements\n---\n# 📣 Meet\n\nHi @Dave"
        db.set_setting(f"bot_post_event:1:{self.pid}", body)
        db.set_setting(f"bot_post:1:{self.pid}", "sent:777")
        db.set_setting(f"bot_post_override:1:{self.pid}", "")
        self.posted = SimpleNamespace(edit=AsyncMock(), jump_url="https://discord.com/x")
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.mention = "<#9>"
        self.channel.fetch_message = AsyncMock(return_value=self.posted)
        self.guild = SimpleNamespace(id=1, owner_id=71, me=SimpleNamespace(id=999), members=[member(5, "dave")],
                                     get_channel=lambda _: None, channels=[], text_channels=[])

    def interaction(self, user_id=71):
        embed = discord.Embed()
        embed.set_footer(text=f"GamerHQ post · {self.pid}")
        return SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=user_id),
                               message=SimpleNamespace(author=self.guild.me, embeds=[embed]),
                               response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(),
                                                        send_modal=AsyncMock()))

    async def test_owner_edits_the_posted_message_in_place(self):
        opened = self.interaction()
        await bot_posts.SentPostView().edit_sent.callback(opened)
        modal = opened.response.send_modal.await_args.args[0]
        self.assertTrue(modal.sent)
        modal.title_input._value, modal.community._value, modal.technical._value = "📣 Meet", "With @dave", ""
        done = self.interaction()
        with patch("services.bot_posts.target_channel", return_value=self.channel):
            await modal.on_submit(done)
        self.channel.fetch_message.assert_awaited_once_with(777)
        embed = self.posted.edit.await_args.kwargs["embeds"][0]
        self.assertEqual(embed.description, "With <@5>")
        self.assertIsInstance(done.response.edit_message.await_args.kwargs["view"], bot_posts.SentPostView)
        stranger = self.interaction(user_id=72)
        await bot_posts.SentPostView().edit_sent.callback(stranger)
        self.assertIn("Only the server owner", stranger.response.send_message.await_args.args[0])

    async def test_unsent_post_has_no_edit_posted(self):
        db.set_setting(f"bot_post:1:{self.pid}", "offered")
        opened = self.interaction()
        await bot_posts.SentPostView().edit_sent.callback(opened)
        opened.response.send_modal.assert_not_awaited()


class LegacyStreamerChannelTests(unittest.TestCase):
    def test_deleted_beta_channels_are_forgotten_while_beta_is_off(self):
        from services import streamer_hub_service as hub
        db.init_db()
        db.set_setting("managed_channel:1:stream-updates", "501")
        db.set_setting("managed_channel:1:choose-streamers", "502")
        db.set_setting("managed_channel:1:streamer-guide", "503")
        guild = SimpleNamespace(id=1, get_channel=lambda ident: object() if ident == 502 else None)
        with patch("services.managed_message_service.records", return_value=[]), \
                patch.object(hub.config, "STREAMER_HUB_ENABLED", False):
            self.assertEqual(hub.forget_deleted_channels(guild), ["stream-updates"])
        self.assertEqual(db.get_setting("managed_channel:1:stream-updates"), "")
        self.assertEqual(db.get_setting("managed_channel:1:choose-streamers"), "502")
        self.assertEqual(db.get_setting("managed_channel:1:streamer-guide"), "503")
        with patch.object(hub.config, "STREAMER_HUB_ENABLED", True):
            db.set_setting("managed_channel:1:stream-updates", "501")
            self.assertEqual(hub.forget_deleted_channels(guild), [])
