"""Interrupted Event Manager claims from an earlier process are cleared (2026-12-23)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import db
from services import event_claim_recovery as recovery

GUILD = 900


class ClaimRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.db"
        self.patch = patch.object(db, "DB_PATH", self.path)
        self.patch.start()
        db.init_db()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def put(self, key, value, skill="event-manager"):
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_storage VALUES(?,?,?,?,0)", (GUILD, skill, key, json.dumps(value)))

    def keys(self):
        with db.connect() as conn:
            return {(r["skill_id"], r["storage_key"]) for r in conn.execute("SELECT skill_id, storage_key FROM skill_storage")}

    def test_only_old_claims_from_an_earlier_process_are_removed(self):
        self.put("effect.v1:series-1", {"token": "a", "startedAt": 1_000})       # earlier process, old
        self.put("effect.v1:running", {"token": "b", "startedAt": 5_000})        # this process
        self.put("effect.v1:young", {"token": "c", "startedAt": 4_900})          # earlier process, too young
        self.put("effect.v1:broken", "not-a-claim")
        self.put("event.v2:series-1", {"status": "deleted", "startedAt": 1})     # event data untouched
        self.put("effect.v1:other", {"token": "d", "startedAt": 1_000}, skill="other-skill")
        cleared = recovery.clear_stale(GUILD, now=5_100, process_started=4_950)
        self.assertEqual(cleared, ["effect.v1:series-1"])
        self.assertEqual(self.keys(), {
            ("event-manager", "effect.v1:running"), ("event-manager", "effect.v1:young"),
            ("event-manager", "effect.v1:broken"), ("event-manager", "event.v2:series-1"),
            ("other-skill", "effect.v1:other")})

    def test_nothing_to_clear(self):
        self.assertEqual(recovery.clear_stale(GUILD, now=10_000, process_started=9_000), [])


if __name__ == "__main__":
    unittest.main()
