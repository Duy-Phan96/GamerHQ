"""News for website and app: only sent announcements, without IDs or member names."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import test_bot_posts as fixtures
from database import db
from hosts.gamerhq import public_api
from services import bot_posts, website_news

WHEN = datetime(2026, 12, 24, 19, 0, tzinfo=timezone.utc)


class NewsTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        self.guild.default_role = SimpleNamespace(id=1)
        self.guild.get_role.side_effect = {8: SimpleNamespace(name="Legend")}.get
        self.channel = self.text_channel(42, "announcements")
        self.channel.name = "announcements"
        self.messages = []

        async def history(*, limit):
            for message in self.messages[:limit]:
                yield message
        self.channel.history = history

    def post(self, ident, state, *, text="Hello", author=999, edited=None):
        db.set_setting(f"bot_post:1:{state}", f"sent:{ident}")
        self.messages.append(SimpleNamespace(
            id=ident, author=SimpleNamespace(id=author), created_at=WHEN, edited_at=edited,
            embeds=[SimpleNamespace(title=f"Post {ident}", description=text)]))

    async def test_only_sent_bot_posts_in_discord_order(self):
        self.post(3, "post-launch", edited=WHEN)
        self.post(2, "release-1.0")
        self.post(9, "post-foreign", author=5)
        self.messages.append(SimpleNamespace(id=77, author=SimpleNamespace(id=999), embeds=[object()]))
        db.set_setting("bot_post:1:release-2.0", "offered")
        db.set_setting("bot_post:1:release-0.9", "sent:55")  # Deleted in Discord.
        db.set_setting("bot_post:12:release-other", "sent:77")  # Another server.
        body = await public_api.news(None, self.guild)
        self.assertEqual(body, {"news": [
            {"id": "post-launch", "title": "Post 3", "text": "Hello", "publishedAt": "2026-12-24T19:00:00Z",
             "editedAt": "2026-12-24T19:00:00Z"},
            {"id": "release-1.0", "title": "Post 2", "text": "Hello", "publishedAt": "2026-12-24T19:00:00Z",
             "editedAt": None}]})

    async def test_newest_twenty(self):
        for ident in range(200, 170, -1):
            self.post(ident, f"post-{ident}")
        items = await website_news.read(self.guild)
        self.assertEqual((len(items), items[0]["id"]), (20, "post-200"))

    async def test_nothing_while_the_channel_is_private_or_nothing_was_sent(self):
        self.assertEqual(await website_news.read(self.guild), [])
        self.post(3, "post-launch")
        self.channel.permissions_for.side_effect = lambda who: SimpleNamespace(
            view_channel=who is self.guild.me, send_messages=True, embed_links=True)
        self.assertEqual(await website_news.read(self.guild), [])

    async def test_missing_channel_is_an_outage_not_an_empty_list(self):
        self.post(3, "post-launch")
        self.channels.clear()
        with self.assertRaises(LookupError):
            await website_news.read(self.guild)

    def test_leftover_placeholders_name_the_channel_of_today(self):
        self.guild.text_channels = []
        events = self.text_channel(50, "public-events")
        events.name = "🎉・events"
        archived = self.text_channel(51, "event-announcements")
        archived.name = "archived-event-announcements"
        hidden = self.text_channel(52, "streamer-lounge")
        hidden.name = "staff-name"
        hidden.permissions_for.return_value = SimpleNamespace(view_channel=False)
        text = "{event-announcements} {public-events} {streamer-guide} {create-event} {Not a channel}"
        self.assertEqual(website_news.plain(self.guild, text),
                         "#🎉・events #🎉・events #streamer-lounge #suggest-event {Not a channel}")

    def test_archived_channels_show_their_replacement_once(self):
        self.guild.text_channels = []
        self.text_channel(50, "public-events").name = "🎉・events"
        self.text_channel(53, "streamer-cards").name = "streamer-cards"
        for ident, name in ((51, "archived-event-announcements"), (52, "archived-streamer-events"), (54, "archived-staff")):
            archived = self.text_channel(ident, f"old-{ident}")
            archived.name = name
            archived.permissions_for.return_value = SimpleNamespace(view_channel=False)
        self.assertEqual(
            website_news.plain(self.guild, "Look at <#51> or <#54>.\n\n🆕 **New channels:** <#51> · <#53> · <#52>\n"
                               + bot_posts.NEW_CHANNELS_HINT),
            "Look at #🎉・events or a channel.\n\n🆕 **New channels:** #🎉・events · #streamer-cards")

    def test_text_has_no_ids_and_no_member_names(self):
        private = self.text_channel(43, "staff")
        private.name = "staff-chat"
        private.permissions_for.return_value = SimpleNamespace(view_channel=False)
        text = website_news.plain(self.guild, (
            "**Hi** <:a:123456> <@555> and <@!556>, read <#42>, <#43>, <#44>. <@&8> <@&9>\n"
            "-# <t:1798398000:F> [open](https://discord.com/channels/1/2/3) https://discord.com/channels/1/2/3\n"
            "[site](https://gamerhq.app)\n" + bot_posts.NEW_CHANNELS_HINT))
        self.assertEqual(text, (
            "**Hi** a member and a member, read #announcements, a channel, a channel. @Legend a role\n"
            "27 Dec 2026, 19:00 UTC open Discord\n[site](https://gamerhq.app)"))


if __name__ == "__main__":
    unittest.main()
