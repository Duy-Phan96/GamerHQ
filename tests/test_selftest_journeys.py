"""Staging Self-Test journeys: Staging only, cleaned up, failures reported."""
import asyncio
import importlib.util
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from database import db
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import feature_selftest, selftest_journeys as journeys
from test_skill_managed_resources import fixture as resources  # noqa: F401


def journey_checks(bot, *members, ids=(50,), outcome="ok"):
    guild = SimpleNamespace(id=1, get_member={member.id: member for member in members}.get)
    checks = []
    run = AsyncMock(side_effect=outcome if isinstance(outcome, Exception) else None, return_value=outcome)
    with patch.object(feature_selftest, "test_member_ids", return_value=ids), \
            patch.object(journeys, "event_journey", run):
        asyncio.run(feature_selftest._journeys(bot, guild, lambda *check: checks.append(check)))
    return checks, run


PERSON = SimpleNamespace(id=50, bot=False)
STAGING = SimpleNamespace(guild_routes=object())


def test_production_never_runs_a_journey():
    for bot in (SimpleNamespace(), SimpleNamespace(guild_routes=None)):
        checks, run = journey_checks(bot, PERSON)
        assert checks == []
        run.assert_not_awaited()


def test_staging_needs_a_human_test_account_on_the_server():
    for members in ((), (SimpleNamespace(id=50, bot=True),)):
        checks, run = journey_checks(STAGING, *members)
        assert checks[0][2] == feature_selftest.SKIP
        run.assert_not_awaited()


def test_result_and_failure_are_reported():
    assert journey_checks(STAGING, PERSON)[0][0][2:] == (feature_selftest.PASS, "ok")
    state, detail = journey_checks(STAGING, PERSON, outcome=AssertionError("Sessions: expected 3, got 2"))[0][0][2:]
    assert state == feature_selftest.FAIL and "expected 3, got 2" in detail


@pytest.mark.skipif(importlib.util.find_spec("gamerhq_skill_event_manager") is None,
                    reason="Install the approved private Skill artifact for combined acceptance.")
def test_real_event_manager_leaves_nothing_behind(resources):  # noqa: F811
    async def scenario():
        guild = resources.guild
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        bot.skill_runtime = runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        await runtime.install_skill(guild_id=1, skill_id="event-manager")
        await runtime.enable_skill(guild_id=1, skill_id="event-manager")
        try:
            assert "3 sessions" in await journeys.event_journey(bot, guild, 50)
            # An interrupted run is cleaned up by the next one.
            with patch.object(journeys, "_expect", side_effect=AssertionError("stop")), \
                    patch.object(journeys, "_remove", AsyncMock()):
                with pytest.raises(AssertionError):
                    await journeys.event_journey(bot, guild, 50)
            assert len(await journeys._leftovers(bot, guild, 50)) == 1
            await journeys.event_journey(bot, guild, 50)
            assert await journeys._leftovers(bot, guild, 50) == []
        finally:
            await runtime.close()
    asyncio.run(scenario())
