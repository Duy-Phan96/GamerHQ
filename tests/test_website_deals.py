"""Deals for the app: only running deals staff posted with /deals."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs.gocdkeys import GoCdKeysWatcher
from database import affiliate_deals, db
from services import curated_deal_service as curated
from services import website_deals

GUILD = SimpleNamespace(id=1)
NOW = 1_800_000_000
DAY = 86400


class WebsiteDealsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for path, value in (("database.db.DB_PATH", Path(directory.name) / "test.db"), ("config.GUILD_ID", 1)):
            patcher = patch(path, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()

    def add(self, ident, *, age=0, status="posted", message=10, guild=1, **data):
        data = {"partner": "instant-gaming", "title": ident, "current_price": "10.00", "regular_price": "40.00",
                "url": "https://www.instant-gaming.com/en/1/", "promotion_type": "DEAL", "adults_only": False, **data}
        with patch.object(affiliate_deals.time, "time", return_value=NOW - age):
            affiliate_deals.claim_curated(ident, guild, 2, 5, data)
        affiliate_deals.finish_curated(ident, status, message)

    def titles(self, now=NOW):
        return [deal["title"] for deal in website_deals.read(GUILD, now)["deals"]]

    def test_fields_without_ids(self):
        self.add("gocdkeys-import:1:abc", title="Mouse", category="Mouse & Keyboard", note="Today only",
                 ends_on="2027-01-31")
        body = website_deals.read(GUILD, NOW)
        deal = body["deals"][0]
        self.assertNotIn("gocdkeys-import", json.dumps(body))
        self.assertEqual(len(deal.pop("id")), 16)
        self.assertEqual(deal, {
            "title": "Mouse", "category": "Mouse & Keyboard", "partner": "Instant Gaming", "price": 10.0,
            "regularPrice": 40.0, "currency": "EUR", "discount": 75, "note": "Today only",
            "url": "https://www.instant-gaming.com/en/1/", "image": None, "postedAt": "2027-01-15T08:00:00Z",
            "endsAt": "2027-01-31T23:00:00Z"})

    def test_newest_first_and_old_records_are_games(self):
        self.add("old", age=100)
        self.add("new")
        self.assertEqual(self.titles(), ["new", "old"])
        self.assertEqual({deal["category"] for deal in website_deals.read(GUILD, NOW)["deals"]}, {"Games"})

    def test_imported_link_has_no_price(self):
        self.add("link", current_price=None, regular_price=None, partner="gocdkeys", url="https://gocdkeys.com/x")
        deal = website_deals.read(GUILD, NOW)["deals"][0]
        self.assertEqual((deal["price"], deal["regularPrice"], deal["discount"]), (None, None, None))

    def test_left_out(self):
        self.add("giveaway", promotion_type="GIVEAWAY")
        self.add("amazon", partner="amazon", url="https://www.amazon.de/dp/1")
        self.add("amazon as other", partner="other", url="https://amzn.to/1")
        self.add("uncertain", status="uncertain")
        self.add("other server", guild=2)
        self.assertEqual(self.titles(), [])

    def test_adult_deals_and_deals_without_a_decision_stay_in_discord(self):
        self.add("18+", adults_only=True)
        self.add("before the mark", adults_only=None)
        self.add("fine")
        self.assertEqual(self.titles(), ["fine"])

    def test_ends_after_the_last_day_or_two_weeks(self):
        self.add("no date", age=13 * DAY)
        self.add("dated", age=30 * DAY, ends_on="2027-01-15")
        self.assertEqual(self.titles(), ["no date", "dated"])
        end = curated.ends_at(date(2027, 1, 15).isoformat())
        self.assertEqual(self.titles(end - 1), ["no date", "dated"])
        self.assertEqual(self.titles(end), ["no date"])
        self.assertEqual(self.titles(NOW + DAY), [])

    async def test_deleted_post_leaves_the_app(self):
        self.add("one", message=10)
        self.add("two", message=11)
        self.add("three", message=12)
        cog = GoCdKeysWatcher(SimpleNamespace(get_guild=lambda _: None))
        cog.service = SimpleNamespace(handle_delete=AsyncMock())
        await cog.on_raw_message_delete(SimpleNamespace(guild_id=1, channel_id=2, message_id=10))
        await cog.on_raw_bulk_message_delete(SimpleNamespace(guild_id=1, channel_id=2, message_ids={11}))
        await cog.on_raw_message_delete(SimpleNamespace(guild_id=9, channel_id=2, message_id=12))
        self.assertEqual(self.titles(), ["three"])


if __name__ == "__main__":
    unittest.main()
