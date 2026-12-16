"""Read-only feature self-test: parsing, rank verification, isolation and reporting."""
from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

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


class RunTests(Storage):
    async def test_crashing_areas_are_reported_not_raised_and_saved(self):
        g = SimpleNamespace(id=1, get_member=lambda _: None, me=None, get_channel=lambda _: None, get_role=lambda _: None)
        with patch("services.health_service.scan", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_skills", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_progression", AsyncMock(side_effect=RuntimeError)), \
             patch.object(selftest, "_guides"), patch.object(selftest, "_structure", AsyncMock()):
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
        self.assertTrue(text.startswith("✅ 2 passed · ⚠️ 0 warnings · ❌ 3 failed"))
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



class Role:
    def __init__(self, role_id, position, permissions=0):
        self.id, self.position = role_id, position
        self.permissions = SimpleNamespace(value=permissions)

    def __ge__(self, other):
        return self.position >= other.position


class StructureTests(Storage):
    async def run_structure(self, roles, ladder):
        from services import progression_structure as xp
        g = SimpleNamespace(id=1, me=SimpleNamespace(top_role=Role(1, 50)), default_role=object(),
                            get_channel=lambda _: None, get_role={r.id: r for r in roles}.get)
        for rank, role in zip(xp.RANKS, roles):
            db.set_setting(xp.role_key(g, rank), str(role.id))
        checks = []
        with patch("services.community_structure_service.core_channel", return_value=None):
            await selftest._structure(g, lambda *r: checks.append(selftest.Check(*r)), ladder, messages=False)
        return {c.name: c for c in checks}

    async def test_all_rank_roles_linked_and_safe(self):
        roles = [Role(100 + i, 10 + i) for i in range(8)]
        ladder = tuple(Rank(i + 1, r.id, str(i)) for i, r in enumerate(roles))
        checks = await self.run_structure(roles, ladder)
        self.assertEqual(checks["Rank roles"].state, "PASS")
        self.assertEqual(checks["#xp-progression"].state, "FAIL")
        self.assertEqual(checks["#membercards"].state, "FAIL")

    async def test_missing_dangerous_or_unlinked_rank_roles_fail(self):
        roles = [Role(100 + i, 10 + i) for i in range(6)]
        roles[0].permissions.value = 8          # administrator
        roles[1].position = 60                   # above the bot
        ladder = tuple(Rank(i + 1, r.id, str(i)) for i, r in enumerate(roles[:5]))  # Master not linked
        detail = (await self.run_structure(roles, ladder))["Rank roles"].detail
        self.assertIn("Missing: Grandmaster, Legend", detail)
        self.assertIn("Bronze, Silver, Master", detail)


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
