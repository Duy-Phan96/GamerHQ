import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SkillSdkPackagingTests(unittest.TestCase):
    def test_pyproject_packages_only_portable_skill_runtime(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        project = data["project"]
        self.assertEqual(project["name"], "gamerhq-skill-sdk")
        self.assertEqual(project["version"], "0.3.3")
        self.assertEqual(project["requires-python"], ">=3.12")

        finder = data["tool"]["setuptools"]["packages"]["find"]
        self.assertEqual(finder["include"], ["skill_runtime", "skill_runtime.*"])
        excluded = set(finder["exclude"])
        self.assertTrue({"hosts*", "skills*", "database*", "cogs*", "services*"}.issubset(excluded))

    def test_optional_management_authority_preserves_existing_context(self):
        from dataclasses import fields
        from skill_runtime import ManagementActorAuthorityPort, SkillContext
        from skill_runtime.contracts import ManagementActorAuthorityPort as Contract
        self.assertIs(ManagementActorAuthorityPort, Contract)
        field = next(item for item in fields(SkillContext) if item.name == "management_authority")
        self.assertIsNone(field.default)
        self.assertEqual(fields(SkillContext)[-1].name, "management_authority")
        context = SkillContext(1, "example", *([None] * 10))
        self.assertIsNone(context.management_authority)

    def test_external_template_uses_stable_entry_point_group(self):
        data = tomllib.loads(
            (ROOT / "examples" / "external-skill-template" / "pyproject.toml").read_text(encoding="utf-8")
        )
        entry_points = data["project"]["entry-points"]["gamerhq.skills"]
        self.assertEqual(entry_points["example-skill"], "gamerhq_skill_example:create_skill")


if __name__ == "__main__":
    unittest.main()
