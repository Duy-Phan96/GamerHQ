"""Read-only feature self-test: parsing, rank verification, isolation and reporting."""
from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import feature_selftest as selftest
from services.progression_ranks import Rank

BRONZE, SILVER, GOLD = 501, 502, 503
LADDER = (Rank(1, BRONZE, "Bronze"), Rank(2, SILVER, "Silver"), Rank(3, GOLD, "Gold"))


def member(member_id, *roles, bot=False):
    return SimpleNamespace(id=member_id, bot=bot, roles=[SimpleNamespace(id=r) for r in roles])


def guild(*members):
    by_id = {m.id: m for m in members}
    return SimpleNamespace(id=1, get_member=by_id.get, me=SimpleNamespace(id=99))


def bot(levels):
    async def call(**kwargs):
        return {"level": levels[kwargs["actor_id"]], "totalXp": 100 * levels[kwargs["actor_id"]]}
    runtime = SimpleNamespace(call_management=AsyncMock(side_effect=call))
    return SimpleNamespace(skill_runtime=runtime)


class Storage(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "t.db")
        self.patch.start()
        db.init_db()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()


class ParseTests(Storage):
    def test_ids_parse_dedupe_and_store(self):
        ids = selftest.parse_member_ids("123456789012345678, <@223456789012345678>\n123456789012345678")
        self.assertEqual(ids, (123456789012345678, 223456789012345678))
        selftest.set_test_member_ids(1, ids)
        self.assertEqual(selftest.test_member_ids(1), ids)
        self.assertEqual(selftest.test_member_ids(2), ())

    def test_rejects_names_short_values_and_too_many(self):
        for raw in ("duy", "12345", ",".join(str(10**17 + i) for i in range(6))):
            with self.assertRaises(ValueError):
                selftest.parse_member_ids(raw)
        self.assertEqual(selftest.parse_member_ids(""), ())

    def test_lock_versions_come_from_released_wheels_only(self):
        versions = selftest.expected_versions()
        self.assertRegex(versions["gamerhq-skill-xp-progression"], r"^\d+\.\d+\.\d+$")
        self.assertNotIn("gamerhq-skill-recurring-posts", versions)  # archive pin, no version


class MemberRankTests(Storage):
    async def check(self, members, levels, ladder=LADDER):
        selftest.set_test_member_ids(1, [m.id for m in members] + [404])
        checks = []
        add = lambda *row: checks.append(selftest.Check(*row))
        with patch("services.progression_member_ui.supports_member_progression", return_value=True):
            await selftest._members(bot(levels), guild(*members), add, ladder)
        return checks

    async def test_correct_and_wrong_rank_and_missing_member(self):
        good = member(10**17 + 1, GOLD)
        stale = member(10**17 + 2, BRONZE, SILVER)
        checks = await self.check([good, stale], {good.id: 3, stale.id: 2})
        self.assertEqual([c.state for c in checks], ["PASS", "FAIL", "FAIL"])
        self.assertIn("rank Gold correct", checks[0].detail)
        self.assertIn("expected rank Silver, holds Bronze, Silver", checks[1].detail)
        self.assertIn("Not a member", checks[2].detail)

    async def test_bot_account_is_rejected_and_read_is_member_scoped(self):
        robot = member(10**17 + 3, bot=True)
        human = member(10**17 + 4)
        test_bot = bot({human.id: 0})
        selftest.set_test_member_ids(1, [robot.id, human.id])
        checks = []
        with patch("services.progression_member_ui.supports_member_progression", return_value=True):
            await selftest._members(test_bot, guild(robot, human), lambda *r: checks.append(selftest.Check(*r)), LADDER)
        self.assertEqual([c.state for c in checks], ["FAIL", "PASS"])
        self.assertIn("no rank yet", checks[1].detail)
        kwargs = test_bot.skill_runtime.call_management.await_args.kwargs
        self.assertEqual((kwargs["actor_id"], kwargs["contract_id"]), (human.id, "progression.member-status.v1"))

    async def test_without_accounts_is_skipped(self):
        checks = []
        await selftest._members(bot({}), guild(), lambda *r: checks.append(selftest.Check(*r)), LADDER)
        self.assertEqual(checks[0].state, "SKIP")


class WebsiteTests(Storage):
    async def test_numbers_of_the_website_answers(self):
        row = {"minutes": 60, "recurring": True, "repeat": {"weekdays": [0]}}
        cards = {"streamers": [{"events": [{}]}, {"events": []}]}
        for extra, state in (({}, "PASS"), ({"repeat": None}, "FAIL"), ({"minutes": 0}, "FAIL")):
            checks = []
            with patch("hosts.gamerhq.public_api.events", AsyncMock(return_value={"available": True, "events": [{**row, **extra}]})), \
                 patch("hosts.gamerhq.public_api.streamers", AsyncMock(return_value=cards)), \
                 patch("services.website_pulse.voice_window", AsyncMock(return_value=10)), \
                 patch("services.website_month.recent_members", return_value=[5, 6]), \
                 patch("services.website_month.read", side_effect=[{"voiceMinutes": 0, "events": None, "xp": 3}] * 2), \
                 patch("services.website_past_events.sessions", return_value=None):
                await selftest._website(bot({}), guild(), lambda *r: checks.append(selftest.Check(*r)))
            self.assertEqual([check.state for check in checks], [state, "PASS", "PASS", "SKIP"])
            self.assertEqual(checks[1].detail, "2 shown, 1 with a next event.")
            self.assertEqual(checks[2].detail, "Known for 2 recently active member(s): voice 2, events 0, XP 2.")


class RunTests(Storage):
    async def test_crashing_areas_are_reported_not_raised_and_saved(self):
        g = SimpleNamespace(id=1, get_member=lambda _: None, me=None, get_channel=lambda _: None, get_role=lambda _: None,
                            roles=[])
        with patch("services.health_service.scan", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_skills", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_progression", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_guides"):
            checks = await selftest.run(g, SimpleNamespace(skill_runtime=None))
        states = {(c.area, c.name): c.state for c in checks}
        self.assertEqual(states[("Server", "Server Check")], "FAIL")
        self.assertEqual(states[("Skills", "Self-test")], "FAIL")
        self.assertEqual(states[("Progression", "Self-test")], "FAIL")
        self.assertEqual(states[("Test accounts", "Configured")], "SKIP")
        target = Path(self.tmp.name) / "selftest" / "last.json"
        selftest.save(checks, target)
        saved = json.loads(target.read_text())
        self.assertEqual(saved["counts"]["FAIL"], 3)
        text = selftest.report(checks)
        self.assertTrue(text.startswith("✅ 6 passed · ⚠️ 1 warnings · ❌ 3 failed"))
        self.assertLess(text.index("❌"), text.index("✅ **"))

    async def test_after_deploy_posts_once_per_version(self):
        sent = MagicMock()
        g = SimpleNamespace(id=1)
        checks = [selftest.Check("Runtime", "Version", "PASS", "x")]
        with patch.object(selftest, "run", AsyncMock(return_value=checks)), patch.object(selftest, "save"), \
             patch("services.server_log_service.channel", return_value=SimpleNamespace(send=AsyncMock(side_effect=sent))), \
             patch("cogs.server_management.OpenManagementView"):
            await selftest.after_deploy(g, None)
            await selftest.after_deploy(g, None)
        self.assertEqual(sent.call_count, 1)
        self.assertEqual(sent.call_args.kwargs["embed"].title, "🧪 Self-Test passed")



class SkillReasonTests(Storage):
    async def test_a_degraded_skill_names_only_its_waiting_areas(self):
        with db.connect() as connection:
            for guild_id, key, state in ((1, "event:a", {"synchronizationPending": True}),
                                         (1, "event:b", {"channelId": 5}), (2, "event:c", {"retiring": True})):
                connection.execute("INSERT INTO skill_managed_resources (guild_id, skill_id, resource_key, kind, state_json) "
                                   "VALUES (?, 'event-manager', ?, 'text', ?)", (guild_id, key, json.dumps(state)))
        status = SimpleNamespace(skill_id="event-manager", installed=True, enabled=True, running=True,
                                 health="degraded", version="1", source_distribution="x")
        client = SimpleNamespace(skill_runtime=SimpleNamespace(statuses=AsyncMock(return_value=[status])))
        checks = []
        await selftest._skills(client, guild(), lambda *r: checks.append(selftest.Check(*r)))
        check = next(c for c in checks if c.name == "event-manager")
        self.assertEqual(check.state, "FAIL")
        self.assertTrue(check.detail.endswith("waiting: event:a (synchronizationPending)"), check.detail)


class StartupOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_checks_run_once_and_only_after_the_skills_are_restored(self):
        import bot as host
        steps = []

        def step(name):
            async def call(*_, **__):
                steps.append(name)
            return call
        runtime = SimpleNamespace(start_scheduler=AsyncMock(), restore_guild=step("restore"),
                                  registry=SimpleNamespace(ids=lambda: ("progression",)))
        client = SimpleNamespace(user="bot", skill_runtime=runtime, guilds=[SimpleNamespace(id=1)],
                                 operational_log_started=set(), get_cog=lambda _: None)
        with patch.object(host, "bot", client), patch.object(host.db, "get_area_games", return_value=[]), \
             patch("services.server_log_service.startup", step("startup")), \
             patch("services.server_log_service.startup_checks", step("checks")):
            await host.on_ready()
            await host.on_ready()
        self.assertEqual(steps, ["startup", "restore", "checks", "restore"])


class FeatureChannelTests(Storage):
    KEY = "counting_message:1"

    def server(self, *, exists=True, allowed=True, fetch=None):
        channel = MagicMock(spec=discord.TextChannel)
        channel.name = "counting"
        channel.permissions_for.return_value = discord.Permissions(
            view_channel=True, send_messages=allowed, read_message_history=True)
        channel.fetch_message = AsyncMock(side_effect=fetch)
        return SimpleNamespace(id=1, me=object(), roles=[], get_channel=lambda _: channel if exists else None)

    async def state(self, server):
        return (await selftest._board(server, "counting", self.KEY, messages=True))[0]

    async def test_unset_or_removed_channel_is_skipped(self):
        self.assertEqual(await self.state(self.server()), "SKIP")
        db.set_setting("managed_channel:1:counting", "5")
        db.set_setting("managed_channel_removed:1:counting", "1")
        self.assertEqual(await self.state(self.server()), "SKIP")

    async def test_missing_channel_permission_or_message_fails(self):
        db.set_setting("managed_channel:1:counting", "5")
        self.assertEqual(await self.state(self.server()), "FAIL")  # never posted
        db.set_setting(self.KEY, "9")
        self.assertEqual(await self.state(self.server()), "PASS")
        self.assertEqual(await self.state(self.server(exists=False)), "FAIL")
        self.assertEqual(await self.state(self.server(allowed=False)), "FAIL")
        gone = discord.NotFound(SimpleNamespace(status=404, reason=""), "")
        self.assertEqual(await self.state(self.server(fetch=gone)), "FAIL")
        busy = discord.HTTPException(SimpleNamespace(status=503, reason=""), "")
        self.assertEqual(await self.state(self.server(fetch=busy)), "WARN")

    async def test_every_feature_is_reported_and_counting_needs_message_text(self):
        db.set_setting("managed_channel:1:counting", "5")
        db.set_setting(self.KEY, "9")
        for readable, wanted in ((True, "PASS"), (False, "WARN")):
            checks = []
            client = SimpleNamespace(intents=SimpleNamespace(message_content=readable))
            await selftest._features(client, self.server(), lambda *r: checks.append(selftest.Check(*r)), messages=True)
            states = {c.name: c.state for c in checks}
            self.assertEqual(len(states), 9)
            self.assertEqual(states["Counting"], wanted)
            self.assertEqual(states["Monster Hunt"], "SKIP")


class SettlingTests(Storage):
    async def test_a_skill_that_recovers_after_the_start_is_not_reported(self):
        waiting = [selftest.Check("Skills", "event-manager", "FAIL", "degraded")]
        healthy = [selftest.Check("Skills", "event-manager", "PASS", "ok")]
        for results, runs, title in (([waiting, healthy], 2, "🧪 Self-Test passed"),
                                     ([waiting, waiting], 2, "🧪 Self-Test: 1 failed"),
                                     ([healthy], 1, "🧪 Self-Test passed")):
            with patch.object(selftest, "run", AsyncMock(side_effect=results)) as run, \
                 patch.object(selftest.asyncio, "sleep", AsyncMock()), patch.object(selftest, "save"), \
                 patch("services.server_log_service.emit", AsyncMock()) as emit:
                await selftest.after_deploy(SimpleNamespace(id=1), None)
            self.assertEqual(run.await_count, runs)
            self.assertEqual(emit.await_args.args[2], title)


class AccountsModalTests(Storage):
    async def test_only_owner_can_store_test_accounts(self):
        from cogs.server_management import SelfTestAccountsModal
        g = SimpleNamespace(id=1, owner_id=7)
        view = SimpleNamespace(guild=g, render=AsyncMock(return_value="report"))
        modal = SelfTestAccountsModal(view)
        modal.ids._value = "123456789012345678"
        response = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock())
        stranger = SimpleNamespace(guild=g, user=SimpleNamespace(id=8), response=response,
                                   client=None, edit_original_response=AsyncMock())
        await modal.on_submit(stranger)
        self.assertEqual(selftest.test_member_ids(1), ())
        owner = SimpleNamespace(guild=g, user=SimpleNamespace(id=7), response=response,
                                client=None, edit_original_response=AsyncMock())
        await modal.on_submit(owner)
        self.assertEqual(selftest.test_member_ids(1), (123456789012345678,))
        owner.edit_original_response.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
