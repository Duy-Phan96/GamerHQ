"""Discord scheduled-event mirror of public events (offline)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import discord_scheduled_events as mirror

NOW = 1_800_000_000


def event(event_id, *, visibility="public", status="active", description="Fun"):
    return {"id": event_id, "status": status, "ownerId": "60",
            "config": {"name": f"Night {event_id}", "kind": "recurring", "visibility": visibility,
                       "game": "Valorant", "description": description, "maxPlayers": 10, "durationMinutes": 90}}


def occ(event_id, start, status="scheduled"):
    return {"eventId": event_id, "startAt": start, "status": status, "participants": []}


def runtime(snapshot):
    value = MagicMock()
    value.registry.contains.return_value = True
    value.state.is_enabled = AsyncMock(return_value=True)
    value.manager.is_running.return_value = True
    value.call_management = AsyncMock(return_value=snapshot)
    return value


class ScheduledEventMirrorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db()
        self.created = []
        self.guild = SimpleNamespace(id=7170, me=SimpleNamespace(guild_permissions=discord.Permissions(manage_events=True)))
        self.guild.get_channel = lambda _id: None
        self.guild.get_scheduled_event = lambda _id: next((e for e in self.created if e.id == _id), None)
        self.guild.fetch_scheduled_event = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone"))

        async def create(**kwargs):
            scheduled = MagicMock()
            scheduled.id = 900 + len(self.created)
            scheduled.status = discord.EventStatus.scheduled
            scheduled.kwargs = kwargs
            scheduled.edit = AsyncMock()
            scheduled.delete = AsyncMock()
            self.created.append(scheduled)
            return scheduled
        self.guild.create_scheduled_event = AsyncMock(side_effect=create)
        for state in mirror.records(self.guild.id).values():
            mirror.save(self.guild.id, state["eventId"], None)

    def patches(self):
        return (patch("hosts.gamerhq.event_cutover.owns_events", return_value=True),
                patch("services.event_reminders.public_card_url", return_value="https://discord.com/channels/1/2/3"),
                patch("services.event_voice_place.resolve", return_value=None))

    def test_desired_takes_next_public_session(self):
        snapshot = {"events": [event("a"), event("p", visibility="private"), event("x", status="paused")],
                    "occurrences": [occ("a", NOW + 7 * 86400), occ("a", NOW + 3600), occ("a", NOW - 86400),
                                    occ("p", NOW + 60), occ("x", NOW + 60)]}
        wanted = mirror.desired(snapshot, now=NOW)
        self.assertEqual(list(wanted), ["a"])
        self.assertEqual(wanted["a"][1], NOW + 3600)

    def test_payload_external_with_card_link(self):
        data = mirror.payload(self.guild, event("a"), NOW, 90, card_url="https://discord.com/channels/1/2/3")
        self.assertEqual(data["location"], "https://discord.com/channels/1/2/3")
        self.assertEqual(data["end"] - data["start"], 90 * 60)
        self.assertIn("Valorant", data["description"])
        place = SimpleNamespace(id=55)
        self.assertEqual(mirror.payload(self.guild, event("a"), NOW, 90, place=place)["channel"], 55)

    async def test_no_permission_does_nothing(self):
        self.guild.me = SimpleNamespace(guild_permissions=discord.Permissions.none())
        value = runtime({"events": [], "occurrences": []})
        self.assertIsNone(await mirror.sync(value, self.guild, now=NOW))
        value.call_management.assert_not_awaited()

    async def test_creates_once_then_moves_and_removes(self):
        snapshot = {"events": [event("a")], "occurrences": [occ("a", NOW + 3600)]}
        a, b, c = self.patches()
        with a, b, c:
            self.assertEqual(await mirror.sync(runtime(snapshot), self.guild, now=NOW), 1)
            self.assertEqual(await mirror.sync(runtime(snapshot), self.guild, now=NOW), 0)
            self.assertEqual(len(self.created), 1)
            kwargs = self.created[0].kwargs
            self.assertEqual(kwargs["entity_type"], discord.EntityType.external)
            self.assertEqual(kwargs["privacy_level"], discord.PrivacyLevel.guild_only)
            # Session moved: the same Discord event is edited, not duplicated.
            moved = {"events": [event("a")], "occurrences": [occ("a", NOW + 7200)]}
            self.assertEqual(await mirror.sync(runtime(moved), self.guild, now=NOW), 1)
            self.created[0].edit.assert_awaited_once()
            self.assertEqual(len(self.created), 1)
            # Event made private: the mirrored Discord event is deleted.
            gone = {"events": [event("a", visibility="private")], "occurrences": [occ("a", NOW + 7200)]}
            self.assertEqual(await mirror.sync(runtime(gone), self.guild, now=NOW), 1)
            self.created[0].delete.assert_awaited_once()
        self.assertEqual(mirror.records(self.guild.id), {})

    async def test_session_in_progress_is_left_alone_and_past_never_created(self):
        snapshot = {"events": [event("a")], "occurrences": [occ("a", NOW - 600)]}
        a, b, c = self.patches()
        with a, b, c:
            self.assertEqual(await mirror.sync(runtime(snapshot), self.guild, now=NOW), 0)
        self.guild.create_scheduled_event.assert_not_awaited()

    async def test_deleted_in_discord_is_recreated(self):
        snapshot = {"events": [event("a")], "occurrences": [occ("a", NOW + 3600)]}
        mirror.save(self.guild.id, "a", {"eventId": "a", "id": "123", "digest": "old"})
        a, b, c = self.patches()
        with a, b, c:
            self.assertEqual(await mirror.sync(runtime(snapshot), self.guild, now=NOW), 1)
        self.assertEqual(len(self.created), 1)
        self.assertEqual(mirror.records(self.guild.id)["a"]["id"], "900")


if __name__ == "__main__":
    unittest.main()
