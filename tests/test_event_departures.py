"""Members who left the server leave their events too (owner 2026-12-24)."""
import asyncio
import importlib.util
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import pytest

from database import db
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import event_departures
from test_skill_managed_resources import fixture as resources  # noqa: F401

SOON = int(time.time()) + 86400


def event(ident="chill", *, owner="7", members=("7", "20"), kind="recurring", **changes):
    return {"id": ident, "status": "active", "ownerId": owner, "members": list(members), "revision": 3,
            "config": {"kind": kind, "durationMinutes": 60}, **changes}


def session(ident="chill", participants=("7", "20"), start=SOON, status="scheduled"):
    return {"eventId": ident, "startAt": start, "status": status, "participants": list(participants)}


def not_found(code):
    return discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), {"code": code, "message": "x"})


def run(snapshot, *, present=(7,), fetch=None, leave=None):
    """Returns (removed count, management calls that change something, fetch mock)."""
    guild = SimpleNamespace(id=1, unavailable=False, fetch_member=AsyncMock(side_effect=fetch or not_found(10007)),
                            get_member=lambda ident: object() if ident in present else None)
    calls = []

    async def management(*, contract_id, payload, actor_id=None, **_):
        operation = contract_id.split(".")[1]
        if operation == "get":
            return {"state": next(item for item in snapshot["events"] if item["id"] == payload["eventId"])}
        calls.append((operation, payload["eventId"], actor_id))
        return (leave or {"message": "ok"}) if operation == "leave-membership" else {}

    runtime = SimpleNamespace(call_management=management)
    with patch.object(event_departures, "read_snapshot", AsyncMock(return_value=snapshot)):
        removed = asyncio.run(event_departures.sync(runtime, guild))
    return removed, calls, guild.fetch_member


def test_departed_member_leaves_every_event():
    snapshot = {"events": [event(), event("once", members=("7",), kind="once")],
                "occurrences": [session(), session("once")]}
    removed, calls, _ = run(snapshot)
    assert removed == 2
    assert calls == [("leave-membership", "chill", 20), ("reconcile", "chill", None),
                     ("leave-membership", "once", 20), ("reconcile", "once", None)]


def test_members_on_the_server_cost_no_discord_request():
    removed, calls, fetch = run({"events": [event()], "occurrences": [session()]}, present=(7, 20))
    assert (removed, calls) == (0, [])
    fetch.assert_not_awaited()


def test_missing_cache_entry_alone_is_no_departure():
    async def still_here(_):
        return object()
    assert run({"events": [event()], "occurrences": [session()]}, fetch=still_here)[:2] == (0, [])


def test_other_discord_answers_never_remove_anyone():
    for error in (not_found(10004), discord.HTTPException(SimpleNamespace(status=500, reason="x"), "x")):
        with pytest.raises(discord.HTTPException):
            run({"events": [event()], "occurrences": [session()]}, fetch=error)


def test_departed_host_keeps_the_event_for_staff():
    removed, calls, fetch = run({"events": [event(members=("7",))], "occurrences": [session(participants=("7",))]}, present=())
    assert (removed, calls) == (0, [])
    fetch.assert_not_awaited()


def test_finished_events_and_last_players_are_left_alone():
    snapshot = {"events": [event("past", kind="once"), event("gone", status="deleted"),
                           event("ownerless", owner=None, members=("20",))],
                "occurrences": [session("past", start=SOON - 10 * 86400), session("gone"),
                                session("ownerless", ("20",))]}
    assert event_departures.participations(snapshot) == {}


def test_refused_change_is_retried_later():
    removed, calls, _ = run({"events": [event()], "occurrences": [session()]},
                            leave={"error": "Membership changed.", "code": "conflict"})
    assert removed == 0 and [call[0] for call in calls] == ["leave-membership"]


@pytest.mark.skipif(importlib.util.find_spec("gamerhq_skill_event_manager") is None,
                    reason="Install the approved private Skill artifact for combined acceptance.")
def test_real_event_manager_removes_a_departed_player(resources):  # noqa: F811
    async def scenario():
        guild = resources.guild
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        await runtime.install_skill(guild_id=1, skill_id="event-manager")

        async def call(operation, payload, actor=50):
            return await runtime.call_management(guild_id=1, skill_id="event-manager",
                contract_id=f"event-manager.{operation}.v1", payload=payload, actor_id=actor)

        try:
            draft = (await call("describe", {}))["defaultDraft"]
            draft.update(name="Chill", kind="recurring", weekdays=[0], visibility="public", members="50",
                         voiceEnabled=False, chatEnabled=False, requestId="chill")
            created = (await call("create", draft))["event"]
            await runtime.enable_skill(guild_id=1, skill_id="event-manager")
            await call("attendance", {"eventId": created["id"], "action": "join"}, actor=60)
            assert "60" in event_departures.participations(await call("list", {}))
            guild.unavailable = False
            guild.get_member = lambda ident: object() if ident == 50 else None
            fetch = guild.fetch_member

            async def fetch_member(ident):
                if ident == 60:
                    raise not_found(10007)
                return await fetch(ident)

            guild.fetch_member = fetch_member
            assert await event_departures.sync(runtime, guild) == 1
            after = await call("list", {})
            assert after["events"][0]["members"] == ["50"]
            assert after["events"][0]["status"] == "active"
            assert after["occurrences"] and all(row["participants"] == ["50"] for row in after["occurrences"])
            assert await event_departures.sync(runtime, guild) == 0
        finally:
            await runtime.close()
    asyncio.run(scenario())
