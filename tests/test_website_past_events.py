"""Past public events for the website: only sessions that took place, no names or IDs."""
import json
import time

import test_bot_posts as fixtures
from database import db
from hosts.gamerhq import public_api
from services import event_languages

NOW = int(time.time())
DAY = 86400


class PastEventsTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_domain_authority VALUES(1,'event-manager','event-manager','','',1)")

    def store(self, key, value, *, at=NOW, guild=1):
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_storage VALUES(?,?,?,?,?)", (guild, "event-manager", key, json.dumps(value), at))

    def session(self, ident, *, status="completed", ended=NOW - DAY, players=("7001", "8001"), snapshot=None, guild=1,
                event=None, **config):
        config = {"name": ident, "game": "Minecraft", "visibility": "public", "maxPlayers": 8, "kind": "recurring",
                  "durationMinutes": 60, **config}
        self.store(f"event.v2:{ident}", {"id": ident, "ownerId": "7001", "status": "active", "config": config,
                                         **(event or {})}, at=1, guild=guild)
        self.store(f"occurrence.v2:{ident}:{ended}", {
            "eventId": ident, "startAt": ended - 3600, "status": status, "participants": list(players),
            "configSnapshot": {**config, **(snapshot or {})}}, guild=guild)

    async def read(self):
        return await public_api.past_events(None, self.guild)

    async def titles(self):
        return [event["title"] for event in (await self.read())["events"]]

    async def test_an_entry_has_the_fields_of_the_event_list_and_nothing_private(self):
        self.session("Friday", ended=NOW - DAY, event={"official": True})
        event_languages.set_languages(1, "Friday", ["en"])
        body = await self.read()
        self.assertEqual(body, {"available": True, "days": 60, "events": [{
            "title": "Friday", "game": "Minecraft", "languages": ["en"], "startsAt": public_api._iso(NOW - DAY - 3600),
            "players": 2, "capacity": 8, "recurring": True, "official": True, "streamer": False}]})
        self.assertNotIn("7001", json.dumps(body))

    async def test_newest_first_within_sixty_days(self):
        self.session("older", ended=NOW - 59 * DAY)
        self.session("newer", ended=NOW - 60)
        self.session("too old", ended=NOW - 61 * DAY)
        self.session("elsewhere", guild=2)
        self.assertEqual(await self.titles(), ["newer", "older"])

    async def test_only_sessions_that_took_place_with_someone_besides_the_host(self):
        self.session("cancelled", status="cancelled")
        self.session("running", status="active")
        self.session("host only", players=("7001",))
        self.session("nobody", players=())
        self.session("guests only", players=("8001",))
        self.assertEqual(await self.titles(), ["guests only"])

    async def test_private_events_stay_private(self):
        self.session("private", visibility="private")
        self.session("private then", snapshot={"visibility": "private"})
        self.session("private now", visibility="private", snapshot={"visibility": "public"})
        self.assertEqual(await self.titles(), [])

    async def test_retired_events_stay_but_deleted_ones_go(self):
        self.session("retired", kind="once", event={"status": "deleted", "deletionReason": "retention_expired"})
        for reason in ("manual_delete", "manual_delete_legacy", "empty_event", None):
            self.session(f"deleted {reason}", event={"status": "deleted", "deletionReason": reason})
        self.assertEqual(await self.titles(), ["retired"])

    async def test_a_session_keeps_what_it_was_then(self):
        self.session("Now", snapshot={"name": "Then", "game": "Osu!", "maxPlayers": 4})
        event = (await self.read())["events"][0]
        self.assertEqual((event["title"], event["game"], event["capacity"]), ("Then", "Osu!", 4))

    async def test_imported_events_show_no_game_number(self):
        self.session("imported", game="12", event={"legacy": {"id": 3}})
        self.assertIsNone((await self.read())["events"][0]["game"])

    async def test_unavailable_without_the_event_manager(self):
        self.session("Friday")
        with db.connect() as conn:
            conn.execute("DELETE FROM skill_domain_authority")
        self.assertEqual(await self.read(), {"available": False, "days": 60, "events": []})
