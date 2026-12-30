"""Phase 5 qualification of real pinned Progression 0.3.0 and Host role boundary.

All Discord identities and state are synthetic. Load the installed public
package through its entry point, use real Host Runtime/SQLite/public contracts,
and fake only Discord I/O. No Skill-private imports or storage writes.
"""
import json
import tempfile
import unittest
from copy import deepcopy
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_onboarding as fixtures
from database import db, tenants
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import progression_team_role_guard as guard
from services import team_recruitment_roles as team
from services.server_service import ServerMessageError
from skill_runtime.contracts.errors import InvalidHostOperationError


class Phase5ProgressionRolePairTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        db_patch = patch.object(db, "DB_PATH", self.root / "pair.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        db.init_db()

        self.guild = fixtures.FakeGuild()
        self.guild.owner_id = 20
        self.owner = SimpleNamespace(id=20, guild=self.guild, bot=False, roles=[])
        self.member = SimpleNamespace(id=42, guild=self.guild, bot=False, roles=[])
        self.guild.members = [self.owner, self.member]
        self.organizer = self.guild.role(80001)
        self.reward = self.guild.role(80002)
        self.guild.roles.extend([self.organizer, self.reward])

        async def fetch_members(*, limit):
            self.assertIsNone(limit)
            yield SimpleNamespace(id=self.guild.me.id, guild=self.guild, roles=[])
            for member in self.guild.members:
                yield member

        self.guild.fetch_members = fetch_members

        async def add(role, **kwargs):
            self.member.roles.append(role)

        self.member.add_roles = AsyncMock(side_effect=add)
        self.member.remove_roles = AsyncMock()
        self.bot = SimpleNamespace(guilds=[self.guild],
            get_guild=lambda guild_id: next((g for g in self.bot.guilds if g.id == guild_id), None))
        self.runtime = GamerHQSkillRuntime(self.bot)
        self.addAsyncCleanup(self.runtime.close)
        self.assertEqual(metadata.version("gamerhq-skill-xp-progression"), "0.8.1")
        report = load_external_skill_packages(self.runtime, ("progression",))
        self.assertEqual(report.loaded, ("progression",))
        self.assertEqual(report.unavailable, ())
        self.assertEqual(self.runtime.source("progression"),
                         ("external", "gamerhq-skill-xp-progression"))
        await self.runtime.register_all()
        await self.runtime.install_skill(guild_id=self.guild.id, skill_id="progression")

    async def call(self, contract, payload=None):
        return await self.runtime.call_management(
            guild_id=self.guild.id, skill_id="progression",
            contract_id="progression." + contract + ".v1",
            payload={} if payload is None else payload,
        )

    async def config(self):
        return deepcopy((await self.call("get-config"))["config"])

    async def update(self, config, rewards):
        draft = deepcopy(config)
        draft["rewards"] = rewards
        return (await self.call("update-config", {
            "expectedRevision": config["revision"], "config": draft,
        }))["config"]

    @staticmethod
    def role_reward(role_id, *, enabled=True, kind="role", reward_id="test-reward"):
        return {
            "id": reward_id, "name": "Synthetic reward", "enabled": enabled,
            "trigger": {"type": "achievement", "achievementId": "first-game"},
            "grants": [{"type": kind, "roleId": role_id}],
        }

    async def test_real_installed_disabled_config_and_reciprocal_mapping(self):
        # The installed-but-disabled public read must not be mistaken for an
        # empty or missing configuration.
        self.assertFalse(await self.runtime.state.is_enabled(
            guild_id=self.guild.id, skill_id="progression"))
        initial = await self.config()
        configured = await self.update(initial, [
            self.role_reward(self.organizer.id, enabled=False, kind="channel_access")
        ])
        self.assertEqual(guard.reward_role_ids(await self.config()), {self.organizer.id})
        with self.assertRaisesRegex(ServerMessageError, "configured Progression reward"):
            await team.preview_mapping(self.guild, self.owner, team.EVENT,
                                       self.organizer.id, runtime=self.runtime)
        self.assertIsNone(team.mapping(self.guild, team.EVENT))

        safe = await self.update(configured, [self.role_reward(self.reward.id)])
        mapping = await team.preview_mapping(self.guild, self.owner, team.EVENT,
                                             self.organizer.id, runtime=self.runtime)
        await team.confirm_mapping(self.guild, self.owner, mapping, runtime=self.runtime)
        self.assertEqual(team.mapping(self.guild, team.EVENT)["role_id"], self.organizer.id)
        with self.assertRaisesRegex(ValueError, "Reviewed team roles"):
            await self.update(safe, [self.role_reward(self.organizer.id)])
        self.assertEqual(await self.config(), safe)
        self.member.add_roles.assert_not_awaited()

    async def test_games_already_in_the_profile_earn_first_game_once(self):
        from cogs.progression_activity import ProgressionActivity
        await self.runtime.enable_skill(guild_id=self.guild.id, skill_id="progression")
        cog = ProgressionActivity.__new__(ProgressionActivity)
        cog.bot = SimpleNamespace(skill_runtime=self.runtime)
        cog._config_cache, cog._games_cursor, cog._games_checked = {}, {}, set()
        with patch.object(db, "get_selectable_games", return_value=[{"role_id": self.reward.id}]):
            self.member.roles = [*self.member.roles, self.reward]
            for _restart in range(2):
                cog._games_checked = set()
                await cog._backfill_games(self.guild)
        status = await self.call("member-status", {"memberId": self.member.id})
        self.assertEqual((tuple(status["achievements"]), status["totalXp"]), (("first-game",), 25))

    async def test_real_award_blocks_legacy_collision_and_preserves_safe_reward(self):
        await self.runtime.enable_skill(guild_id=self.guild.id, skill_id="progression")
        configured = await self.update(await self.config(),
                                       [self.role_reward(self.organizer.id)])
        # Synthetic pre-patch Host mapping, deliberately inconsistent with
        # existing public configuration. Do not write Skill-private data.
        db.set_setting(team.key(self.guild, team.EVENT),
                       json.dumps({"role_id": self.organizer.id, "permissions": 0}))
        signal = {
            "memberId": self.member.id, "provider": "profile",
            "signal": "first_game_added", "dedupeKey": "synthetic-first-game",
            "occurredAt": 1700000000,
        }
        awarded = await self.call("record-signal", signal)
        self.assertEqual(awarded["totalXp"], 25)
        self.assertIn("test-reward", awarded["pendingRewardIds"])

        async def assert_blocked():
            status = await self.call("member-status", {"memberId": self.member.id})
            self.assertEqual(status["totalXp"], 25)
            self.assertEqual(tuple(status["pendingRewardIds"]), ("test-reward",))
            self.assertNotIn("test-reward", status["claimedRewards"])
            self.assertEqual(tuple(status["ownedRoleGrants"]), ())
            self.member.add_roles.assert_not_awaited()
            self.member.remove_roles.assert_not_awaited()
            self.assertIsNone(db.get_setting(guard.history_key(self.guild.id, self.organizer.id)))

        await assert_blocked()
        # Even a direct role removal must not cross the reciprocal boundary.
        context = await self.runtime.context(self.guild.id, "progression")
        with self.assertRaisesRegex(InvalidHostOperationError, "team roles"):
            await context.discord.remove_role(member_id=self.member.id, role_id=self.organizer.id)
        replay = await self.call("record-signal", signal)
        self.assertEqual(replay["reason"], "duplicate")
        await assert_blocked()

        # New Runtime, same database, registered public package, no private mutation.
        await self.runtime.close()
        self.runtime = GamerHQSkillRuntime(self.bot)
        self.addAsyncCleanup(self.runtime.close)
        self.assertEqual(load_external_skill_packages(self.runtime, ("progression",)).loaded,
                         ("progression",))
        await self.runtime.register_all()
        await self.runtime.enable_skill(guild_id=self.guild.id, skill_id="progression")
        replay = await self.call("record-signal", signal)
        self.assertEqual(replay["reason"], "duplicate")
        await assert_blocked()

        # Resolve config through public API, not by erasing the pending effect.
        # A distinct reward ID and independent member exercise safe fresh grant.
        await self.update(configured, [self.role_reward(self.reward.id, reward_id="safe-reward")])
        safe = SimpleNamespace(id=43, guild=self.guild, bot=False, roles=[],
                               remove_roles=AsyncMock())
        async def add_safe(role, **kwargs):
            safe.roles.append(role)
        safe.add_roles = AsyncMock(side_effect=add_safe)
        self.guild.members.append(safe)
        fresh_signal = {**signal, "memberId": safe.id, "dedupeKey": "synthetic-safe-first-game"}
        result = await self.call("record-signal", fresh_signal)
        self.assertEqual(result["totalXp"], 25)
        safe.add_roles.assert_awaited_once_with(self.reward, reason="Skill reward: progression")
        status = await self.call("member-status", {"memberId": safe.id})
        self.assertIn("safe-reward", status["claimedRewards"])
        self.assertIn(f"safe-reward:{self.reward.id}", status["ownedRoleGrants"])
        self.assertEqual(tuple(status["pendingRewardIds"]), ())
        self.assertEqual(db.get_setting(guard.history_key(self.guild.id, self.reward.id)), "1")
        self.assertEqual((await self.call("record-signal", fresh_signal))["reason"], "duplicate")
        safe.add_roles.assert_awaited_once()
        await assert_blocked()

    async def test_real_two_database_role_and_signal_isolation(self):
        store = tenants.GuildTenantStore(primary_guild=self.guild.id,
            primary_database=self.root / "pair.db", tenant_directory=self.root / "tenants",
            additional_guilds=(2,))
        self.assertTrue(store.provision(2))
        other = fixtures.FakeGuild()
        other.id = 2
        other_reward = other.role(self.organizer.id)
        other.roles.append(other_reward)
        member = SimpleNamespace(id=self.member.id, guild=other, bot=False, roles=[],
                                 remove_roles=AsyncMock())
        async def add(role, **kwargs):
            member.roles.append(role)
        member.add_roles = AsyncMock(side_effect=add)
        other.members = [member]
        self.bot.guilds.append(other)
        signal = {"memberId": self.member.id, "provider": "profile",
                  "signal": "first_game_added", "dedupeKey": "same-tenant-local-signal",
                  "occurredAt": 1700000000}
        with store.scope(self.guild.id):
            await self.runtime.enable_skill(guild_id=self.guild.id, skill_id="progression")
            await self.update(await self.config(), [self.role_reward(self.organizer.id)])
            db.set_setting(team.key(self.guild, team.EVENT),
                           json.dumps({"role_id": self.organizer.id, "permissions": 0}))
            self.assertEqual((await self.call("record-signal", signal))["totalXp"], 25)
            self.member.add_roles.assert_not_awaited()
            with self.assertRaises(PermissionError):
                await self.runtime.call_management(guild_id=2, skill_id="progression",
                    contract_id="progression.member-status.v1", payload={"memberId": member.id})
        async def other_call(contract, payload):
            return await self.runtime.call_management(guild_id=2, skill_id="progression",
                contract_id="progression." + contract + ".v1", payload=payload)
        with store.scope(2):
            await self.runtime.install_skill(guild_id=2, skill_id="progression")
            await self.runtime.enable_skill(guild_id=2, skill_id="progression")
            self.assertIsNone(team.mapping(other, team.EVENT))
            config = deepcopy((await other_call("get-config", {}))["config"])
            config["rewards"] = [self.role_reward(other_reward.id)]
            await other_call("update-config", {"config": config, "expectedRevision": config["revision"]})
            self.assertEqual((await other_call("member-status", {"memberId": member.id}))["totalXp"], 0)
            self.assertEqual((await other_call("record-signal", signal))["totalXp"], 25)
            member.add_roles.assert_awaited_once_with(other_reward, reason="Skill reward: progression")
            self.assertEqual(db.get_setting(guard.history_key(2, other_reward.id)), "1")
            await self.runtime.manager.stop_guild(guild_id=2)
        self.bot.guilds.remove(other)
        with store.scope(self.guild.id):
            status = await self.call("member-status", {"memberId": self.member.id})
            self.assertEqual(status["totalXp"], 25)
            self.assertEqual(tuple(status["pendingRewardIds"]), ("test-reward",))
            self.assertEqual(tuple(status["ownedRoleGrants"]), ())
            self.assertIsNone(db.get_setting(guard.history_key(self.guild.id, self.organizer.id)))
            self.member.add_roles.assert_not_awaited()
