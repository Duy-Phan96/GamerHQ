import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import discord

from cogs import progression_admin as admin
from services import progression_role_policy as policy


class ProgressionAdminTests(unittest.TestCase):
    def test_metric_and_external_conditions_are_explicit(self):
        self.assertEqual(admin.achievement_condition("metric_at_least", "voiceMinutes", "300", ""),
            ({"type":"metric_at_least","metric":"voiceMinutes","threshold":300}, False))
        condition, repeat = admin.achievement_condition("metric_at_least","eventsHosted","10","5")
        self.assertTrue(repeat)
        self.assertEqual(condition["repeatEvery"], 5)
        self.assertEqual(admin.achievement_condition("external_signal","community","finished","no"),
            ({"type":"external_signal","provider":"community","signal":"finished"},False))
        for args in (("metric_at_least","unknown","1",""),("metric_at_least","voiceMinutes","0",""),
                     ("external_signal","community","finished","maybe")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                admin.achievement_condition(*args)

    def test_review_includes_exact_changes_without_mutating_config(self):
        before = {"revision":1,"xpSources":{"voice":{"xp":5,"dailyCap":180}},"rewards":[]}
        after = deepcopy(before)
        after["xpSources"]["voice"]["xp"] = 6
        after["rewards"].append({"id":"level-five","name":"@everyone","enabled":False,
            "trigger":{"type":"level","level":5},"grants":[{"type":"role","roleId":123}]})
        text = admin.review_text(before, after, "Configuration")
        self.assertIn("6", text)
        self.assertIn("level-five", text)
        self.assertIn("123", text)
        self.assertNotIn("@everyone", text)
        self.assertEqual(before["rewards"], [])
        with self.assertRaises(ValueError):
            admin.review_text(before, {"revision":1,"rewards":[{"id":"large","name":"x"*3000}]}, "Too large")

    @patch.object(policy.db, "get_all_games", return_value=[])
    @patch.object(policy.db, "get_managed_roles", return_value=[])
    @patch.object(policy, "assignable", return_value=True)
    @patch.object(policy.db, "get_setting", return_value=None)
    @patch.object(policy.tenants, "require_guild")
    def test_cosmetic_role_rejects_mappings_and_channel_permissions(self, scope, setting, assignable, roles, games):
        role = SimpleNamespace(id=123)
        channel = MagicMock()
        channel.overwrites_for.return_value = discord.PermissionOverwrite()
        guild = SimpleNamespace(id=1, get_role=lambda ident: role, channels=[channel])
        self.assertIs(admin.require_cosmetic_role(guild, 123), role)
        channel.overwrites_for.return_value = discord.PermissionOverwrite(view_channel=True)
        with self.assertRaisesRegex(ValueError, "channel permissions"):
            admin.require_cosmetic_role(guild, 123)
        channel.overwrites_for.return_value = discord.PermissionOverwrite()
        roles.return_value = [{"role_id":123}]
        with self.assertRaisesRegex(ValueError, "Managed"):
            admin.require_cosmetic_role(guild, 123)
        roles.return_value = []
        games.return_value = [{"role_id":123}]
        with self.assertRaisesRegex(ValueError, "Game roles"):
            admin.require_cosmetic_role(guild, 123)

    @patch.object(policy.db, "get_all_games", return_value=[])
    @patch.object(policy.db, "get_managed_roles", return_value=[])
    @patch.object(policy.db, "get_setting", return_value=None)
    @patch.object(policy.tenants, "require_guild")
    def test_phase4_team_role_mapping_is_reserved_even_when_permissionless(self, scope, setting, roles, games):
        guild = SimpleNamespace(id=1)
        role = SimpleNamespace(id=123)
        team = SimpleNamespace(MOD="moderator", EVENT="event",
            tickets=SimpleNamespace(TEAM_APPLICATIONS={"moderator": (), "event": (), "commentator": (), "future-position": ()}),
            mapping=lambda guild, kind: {"role_id":123} if kind=="event" else None)
        with patch.object(policy, "import_module", return_value=team):
            with self.assertRaisesRegex(ValueError, "team roles"):
                policy.require_unreserved_role(guild, role)
            self.assertEqual(policy.require_unreserved_role(guild, SimpleNamespace(id=456)).id, 456)
            for position in ("commentator", "future-position"):
                team.mapping = lambda guild, kind: {"role_id":123} if kind == position else None
                with self.assertRaisesRegex(ValueError, "team roles"):
                    policy.require_unreserved_role(guild, role)
            team.mapping = lambda guild, kind: {"role_id":"invalid"}
            with self.assertRaisesRegex(ValueError, "could not be verified"):
                policy.require_unreserved_role(guild, role)
            team.tickets.TEAM_APPLICATIONS = {"commentator": ()}
            with self.assertRaisesRegex(ValueError, "registry could not be verified"):
                policy.require_unreserved_role(guild, role)
        with patch.object(policy, "import_module",
                side_effect=ModuleNotFoundError(name="services.team_recruitment_roles")):
            self.assertIs(policy.require_unreserved_role(guild, role), role)
        with patch.object(policy, "import_module", side_effect=ModuleNotFoundError(name="other_dependency")):
            with self.assertRaises(ModuleNotFoundError):
                policy.require_unreserved_role(guild, role)

    @patch.object(admin, "require_cosmetic_role")
    def test_disabling_unsafe_role_never_blocks_recovery(self, check):
        before = {"rewards":[{"id":"existing","trigger":{"type":"level","level":5},
            "grants":[{"type":"role","roleId":123}],"enabled":True}]}
        after = deepcopy(before)
        admin.validate_changed_reward_roles(None,before,after)
        after["rewards"][0]["enabled"] = False
        admin.validate_changed_reward_roles(None,before,after)
        check.assert_not_called()
        admin.validate_changed_reward_roles(None,after,before)
        check.assert_called_once_with(None,123)
