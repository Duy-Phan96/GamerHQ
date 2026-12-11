"""RC22 qualification of real pinned Progression 0.2.0 and Host role boundary.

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
from database import db
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import progression_team_role_guard as guard
from services import team_recruitment_roles as team
from services.server_service import ServerMessageError
from skill_runtime.contracts.errors import InvalidHostOperationError
from skill_runtime.runtime.management_router import SkillManagementError


class RC22ProgressionRolePairTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_patch = patch.object(db, "DB_PATH", Path(temp.name) / "pair.db")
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
        self.runtime = GamerHQSkillRuntime(SimpleNamespace(
            guilds=[self.guild],
            get_guild=lambda guild_id: self.guild if guild_id == self.guild.id else None,
        ))
        self.addAsyncCleanup(self.runtime.close)
        self.assertEqual(metadata.version("gamerhq-skill-xp-progression"), "0.2.0")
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
    def role_reward(role_id, *, enabled=True, kind="role"):
        return {
            "id": "test-reward", "name": "Synthetic reward", "enabled": enabled,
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
        with self.assertRaises(SkillManagementError) as rejected:
            await self.call("record-signal", signal)
        self.assertIsInstance(rejected.exception.__cause__, InvalidHostOperationError)
        self.member.add_roles.assert_not_awaited()
        self.member.remove_roles.assert_not_awaited()
        self.assertEqual((await self.call("member-status", {"memberId": self.member.id}))["totalXp"], 0)

        # Resolve the synthetic conflict through the existing public config API.
        await self.update(configured, [self.role_reward(self.reward.id)])
        awarded = await self.call("record-signal", signal)
        self.assertEqual(awarded["totalXp"], 25)
        self.member.add_roles.assert_awaited_once_with(self.reward, reason="Skill reward: progression")
        self.assertEqual(self.member.roles, [self.reward])
        self.assertEqual(db.get_setting(guard.history_key(self.guild.id, self.reward.id)), "1")
        self.assertIsNone(db.get_setting(guard.history_key(self.guild.id, self.organizer.id)))
        repeated = await self.call("record-signal", signal)
        self.assertEqual(repeated["reason"], "duplicate")
        self.member.add_roles.assert_awaited_once()
