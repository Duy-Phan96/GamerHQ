"""The own month on the website: only numbers the stored records prove."""
import json
from datetime import datetime, timezone

import test_bot_posts as fixtures
from database import db
from services import website_month

ME, OTHER = 5, 6


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


class MonthTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_domain_authority VALUES(1,'event-manager','event-manager','','',1)")

    def store(self, key, value, *, when, skill="progression", guild=1):
        with db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO skill_storage VALUES(?,?,?,?,?)", (guild, skill, key, json.dumps(value), when))

    def voice(self, *times, member=ME, guild=1):
        for when in times:
            self.store(f"receipt.v1:{member}:activity:v{when}", {"source": "voice", "occurredAt": when}, when=when, guild=guild)

    def journal(self, when, *xp, member=ME, rows=None):
        day = datetime.fromtimestamp(when, timezone.utc).strftime("%Y%m%d")
        self.store(f"xp-journal.v1:{member}:{day}",
                   rows or [{"source": "voice", "xp": value, "awardedAt": when} for value in xp], when=when)

    def member(self, xp, minutes=0, member=ME):
        self.store(f"member.v1:{member}", {"totalXp": xp, "metrics": {"voiceMinutes": minutes}}, when=1)

    def session(self, ident, start, players=("5", "7"), status="completed"):
        self.store(f"occurrence.v2:{ident}", {"eventId": ident, "startAt": start, "status": status,
                                              "participants": list(players)}, when=start + 3600, skill="event-manager")

    def read(self, month, *, member=ME, window=10):
        return website_month.read(1, member, month, window=window)

    def test_months_follow_berlin_time(self):
        # 23:30 UTC on 31 December is already January in Berlin.
        late, new = at("2026-12-31T22:59:59"), at("2026-12-31T23:30:00")
        self.voice(at("2026-12-20T10:00:00"), late, new)
        self.voice(late, member=OTHER)
        self.voice(late, guild=2)
        self.journal(late, 5)
        self.journal(new, 7)  # the same day in UTC: one journal record
        self.journal(new, rows=[{"xp": 7, "awardedAt": new}, {"xp": 5, "awardedAt": late}])
        self.member(12, 30)
        self.session("old", late)
        self.session("new", new)
        self.assertEqual(self.read("2026-12"), {"month": "2026-12", "voiceMinutes": 20, "events": 1, "xp": 5})
        self.assertEqual(self.read("2027-01"), {"month": "2027-01", "voiceMinutes": 10, "events": 1, "xp": 7})

    def test_nothing_done_is_zero_but_before_the_records_it_is_unknown(self):
        self.voice(at("2026-12-17T10:00:00"), member=OTHER)
        self.session("first", at("2026-12-10T10:00:00"), ("7", "8"))
        self.assertEqual(self.read("2026-12"), {"month": "2026-12", "voiceMinutes": 0, "events": 0, "xp": 0})
        self.assertEqual(self.read("2026-11"), {"month": "2026-11", "voiceMinutes": None, "events": None, "xp": None})

    def test_events_took_place_with_somebody_else(self):
        for index, (players, status) in enumerate([(("5", "7"), "completed"), (("5",), "completed"), (("7", "8"), "completed"),
                                                   (("5", "7"), "cancelled"), (("5", "7"), "active")]):
            self.session(str(index), at("2026-12-20T10:00:00"), players, status)
        self.assertEqual(self.read("2026-12")["events"], 1)
        with db.connect() as conn:
            conn.execute("DELETE FROM skill_domain_authority")
        self.assertIsNone(self.read("2026-12")["events"])

    def test_voice_is_unknown_when_windows_do_not_add_up(self):
        when = at("2026-12-20T10:00:00")
        self.voice(when)
        self.member(0, 10)
        self.assertEqual(self.read("2026-12")["voiceMinutes"], 10)
        self.assertIsNone(self.read("2026-12", window=15)["voiceMinutes"])
        self.assertIsNone(self.read("2026-12", window=None)["voiceMinutes"])
        self.member(0, 40)  # time from before the receipts
        self.assertIsNone(self.read("2026-12")["voiceMinutes"])

    def test_older_xp_counts_only_if_xp_began_in_the_same_month(self):
        self.voice(at("2026-12-17T10:00:00"), member=OTHER)
        self.journal(at("2026-12-18T10:00:00"), 20)
        self.journal(at("2027-01-05T10:00:00"), 30)
        self.member(150)  # 100 XP from before the journal
        self.assertEqual([self.read(month)["xp"] for month in ("2026-12", "2027-01")], [120, 30])
        self.voice(at("2026-11-17T10:00:00"), member=OTHER)
        self.assertEqual([self.read(month)["xp"] for month in ("2026-11", "2026-12", "2027-01")], [None, None, 30])

    def test_xp_of_a_day_with_a_full_journal_is_unknown(self):
        when = at("2027-01-05T10:00:00")
        self.voice(at("2026-12-17T10:00:00"), member=OTHER)
        self.journal(at("2026-12-18T10:00:00"), 1, member=OTHER)
        self.journal(when, rows=[{"xp": 1, "awardedAt": when}] * website_month.JOURNAL_FULL)
        self.member(700)
        self.assertEqual([self.read(month)["xp"] for month in ("2026-12", "2027-01", "2027-02")], [None, None, 0])

    def test_only_real_months_that_have_begun(self):
        now = at("2026-12-31T23:30:00")
        for month in ("2026-12", "2027-01"):
            self.assertTrue(website_month.valid(month, now=now))
        for month in (None, "", "2027-02", "2026-13", "2026-1", "2026-12-01", "2026-12\n", "²026-12", "0001-01"):
            self.assertFalse(website_month.valid(month, now=now), month)
