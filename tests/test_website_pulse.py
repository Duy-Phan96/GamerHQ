"""Community numbers for the website: totals of the last 7 days, no names or IDs."""
import asyncio
import importlib.util
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import test_bot_posts as fixtures
from database import db
from hosts.gamerhq import public_api
from hosts.gamerhq.skill_host import KNOWN_CAPABILITIES, CapabilityPermissions, GamerHQSkillStorage
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import website_month
from test_skill_managed_resources import fixture as resources  # noqa: F401

NOW = int(time.time())
DAY = 86400


class PulseTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        self.voice = {"enabled": True, "windowMinutes": 10}
        self.state = SimpleNamespace(installed=True, enabled=True, running=True)
        self.runtime = MagicMock()
        self.runtime.status = AsyncMock(side_effect=lambda **_: self.state)
        self.runtime.call_management = AsyncMock(
            side_effect=lambda **_: {"config": {"xpSources": {"voice": self.voice}}})
        self.guild.members = []
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_domain_authority VALUES(1,'event-manager','event-manager','','',1)")

    def store(self, skill, key, value, *, at=NOW, guild=1):
        with db.connect() as conn:
            conn.execute("INSERT INTO skill_storage VALUES(?,?,?,?,?)", (guild, skill, key, json.dumps(value), at))

    def receipt(self, ident, source="voice", *, at=NOW - 60, guild=1):
        self.store("progression", f"receipt.v1:5:activity:{ident}", {"source": source, "occurredAt": at},
                   at=at, guild=guild)

    def session(self, ident, *, status="completed", ended=NOW - DAY, players=("7", "8"), visibility="public",
                event_status="active"):
        self.store("event-manager", f"event.v2:{ident}", {
            "id": ident, "ownerId": "7", "status": event_status,
            "config": {"visibility": visibility, "durationMinutes": 60}}, at=1)
        self.store("event-manager", f"occurrence.v2:{ident}:1", {
            "eventId": ident, "startAt": ended - 3600, "status": status, "participants": list(players)})

    async def read(self):
        return await public_api.pulse(self.runtime, self.guild)

    async def test_empty_server(self):
        self.assertEqual(await self.read(), {
            "days": 7, "voiceHours": 0, "achievements": 0, "events": 0, "games": []})

    async def test_voice_counts_full_hours_of_the_last_week(self):
        for ident in range(13):
            self.receipt(ident)
        self.receipt("chat", "chat")
        self.receipt("old", at=NOW - 8 * DAY)
        self.receipt("elsewhere", guild=2)
        self.assertEqual((await self.read())["voiceHours"], 2)

    async def test_voice_is_unknown_without_voice_xp_or_progression(self):
        self.receipt("a")
        self.voice = {"enabled": False}
        self.assertIsNone((await self.read())["voiceHours"])
        self.voice = {"enabled": True, "windowMinutes": 10}
        self.state.running = False
        self.assertIsNone((await self.read())["voiceHours"])

    async def test_achievements_count_unlocks_of_the_last_week(self):
        self.store("progression", "achievement-unlocks.v1:5", {"a": NOW - 60, "b": NOW - 9 * DAY})
        self.store("progression", "achievement-unlocks.v1:6", {"a": NOW - 6 * DAY})
        self.assertEqual((await self.read())["achievements"], 2)

    async def test_events_count_public_sessions_that_took_place(self):
        self.session("weekly")
        self.session("once", event_status="deleted")  # One-time events are retired after three days.
        self.session("cancelled", status="cancelled")
        self.session("running", status="active")
        self.session("private", visibility="private")
        self.session("host-only", players=("7",))
        self.session("old", ended=NOW - 8 * DAY)
        self.assertEqual((await self.read())["events"], 2)

    async def test_events_are_unknown_without_the_event_manager(self):
        with db.connect() as conn:
            conn.execute("DELETE FROM skill_domain_authority")
        self.assertIsNone((await self.read())["events"])

    async def test_top_five_games_without_bots_or_private_fields(self):
        with db.connect() as conn:
            conn.execute("DELETE FROM games")
            for index in range(7):
                conn.execute("INSERT INTO games(name,emoji,display_group,active,selectable,role_id) VALUES(?,'x','A',1,1,?)",
                             (f"Game {index}", 9000 + index))
        # Game 6 lost its role: Discord no longer lists it on any member. The bots hold every other one.
        self.guild.members = [SimpleNamespace(id=ident, bot=ident >= 5, roles=[
            SimpleNamespace(id=9000 + index) for index in range(6) if ident < index or ident >= 5]) for ident in range(9)]
        body = await self.read()
        self.assertEqual(body["games"], [{"name": f"Game {index}", "players": index} for index in (5, 4, 3, 2, 1)])
        self.assertNotIn("900", json.dumps(body))


@pytest.mark.skipif(any(importlib.util.find_spec(name) is None for name in (
    "gamerhq_skill_event_manager", "gamerhq_skill_xp_progression")),
    reason="Install the approved private Skill artifacts for combined acceptance.")
def test_real_skills_store_what_the_numbers_are_counted_from(resources):  # noqa: F811
    """A Skill upgrade that changes its stored records must fail here, not on the website."""
    from gamerhq_skill_event_manager import service as event_service
    clock = SimpleNamespace(now=NOW - 20 * DAY)

    async def scenario():
        guild = resources.guild
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        with db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO skill_domain_authority "
                         "VALUES(1,'event-manager','event-manager','','',1)")
        runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager", "progression"))
        await runtime.register_all()

        async def call(skill, contract, payload, actor=None):
            return await runtime.call_management(
                guild_id=1, skill_id=skill, contract_id=contract, payload=payload, actor_id=actor)

        try:
            for skill in ("event-manager", "progression"):
                await runtime.install_skill(guild_id=1, skill_id=skill)
                await runtime.enable_skill(guild_id=1, skill_id=skill)
            draft = (await call("event-manager", "event-manager.describe.v1", {}, 50))["defaultDraft"]
            # In the past, because the Skills also read the real clock.
            first = time.strftime("%Y-%m-%d", time.gmtime(NOW - 18 * DAY))
            draft.update(name="Chill", maxPlayers=50, kind="recurring", startDate=first, weekdays=[0], visibility="public", members="50",
                         voiceEnabled=False, chatEnabled=False, requestId="chill")
            event = (await call("event-manager", "event-manager.create.v1", draft, 50))["event"]
            await call("event-manager", "event-manager.attendance.v1", {"eventId": event["id"], "action": "join"}, 60)
            rows = (await call("event-manager", "event-manager.list.v1", {}))["occurrences"]
            start = min(row["startAt"] for row in rows)
            service = event_service.EventService(GamerHQSkillStorage(
                guild_id=1, skill_id="event-manager", permissions=CapabilityPermissions(KNOWN_CAPABILITIES)))
            for clock.now, status in ((start + 60, "active"), (start + DAY, "completed")):
                row = await service.storage.get(f"occurrence.v2:{event['id']}:{start}")
                await service.transition(event["id"], start, status, revision=row["revision"])
            for index in range(30):  # 5 hours: also unlocks Voice Rookie.
                end = (clock.now // 60 - 10 * (30 - index)) * 60
                await call("progression", "progression.record-activity.v1", {
                    "memberId": 60, "source": "voice", "units": 1, "windowStartAt": end - 600, "windowEndAt": end,
                    "occurredAt": end, "dedupeKey": f"voice:1:60:{end}"})
            months = [website_month.read(1, 60, month, window=10)
                      for month in sorted({website_month.month_of(moment) for moment in (start, clock.now - 18000, clock.now)})]
            total = (await call("progression", "progression.member-status.v1", {"memberId": 60}))["totalXp"]
            return await public_api.pulse(runtime, guild), await public_api.past_events(runtime, guild), months, total
        finally:
            await runtime.close()

    with patch("time.time", lambda: clock.now):
        body, past, months, total = asyncio.run(scenario())
    assert (body["voiceHours"], body["events"]) == (5, 1)
    assert body["achievements"] >= 1
    # A month before the first voice window is unknown, all others add up to the member's totals.
    assert sum(item["voiceMinutes"] or 0 for item in months) == 300
    assert sum(item["events"] for item in months) == 1
    assert sum(item["xp"] or 0 for item in months) == total > 0
    assert past["available"] and len(past["events"]) == 1
    session = past["events"][0]
    assert (session["title"], session["players"], session["capacity"], session["recurring"]) == ("Chill", 2, 50, True)
