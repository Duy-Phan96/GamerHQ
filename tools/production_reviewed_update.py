"""Credential-safe checks for an owner-approved, immutable reviewed update.

Skill versions may only change as listed in the reviewed
``deploy/production/skill-upgrade.json`` of the approved main commit (exact
from → to versions, no removed Skills, same entry points). A new Skill has the
source version ``null`` and names its entry point under ``newSkills``. Without
that file the update is Host-only. The owner supplies a previously qualified image ID.
"""
import json
import re
import sys
from importlib import metadata
from pathlib import Path


def inventory():
    packages = {}
    for dist in metadata.distributions():
        name = str(dist.metadata["Name"]).lower().replace("_", "-")
        if name.startswith("gamerhq-skill-"):
            if name in packages:
                raise ValueError("Duplicate Skill distribution.")
            packages[name] = dist.version
    entries = {}
    for entry in metadata.entry_points(group="gamerhq.skills"):
        if entry.name in entries or entry.dist is None:
            raise ValueError("Ambiguous Skill entry point.")
        name = entry.dist.name.lower().replace("_", "-")
        if name not in packages:
            raise ValueError("Unreviewed Skill distribution.")
        entries[entry.name] = [name, packages[name], entry.value]
    return {"packages": packages, "entries": entries}


def configured(values):
    raw = values.get("GAMERHQ_EXTERNAL_SKILLS") or ""
    if not isinstance(raw, str):
        raise ValueError("Invalid external Skill configuration.")
    ids = tuple(part.strip() for part in raw.split(",") if part.strip())
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", part) for part in ids):
        raise ValueError("Invalid external Skill configuration.")
    return tuple(dict.fromkeys(("recurring-posts", "progression", "awin-affiliate", "translator", *ids)))


def compose_environment(config):
    service = config["services"]["gamerhq"]
    values = service["environment"]
    if (service.get("image") != "gamerhq-bot:local"
            or service.get("container_name") != "gamerhq-bot"
            or not isinstance(values, dict)
            or any(not isinstance(v, str) for v in values.values())
            or values.get("GAMERHQ_DB_PATH") != "/app/runtime/data/gamerhq.db"
            or any(value for key, value in values.items() if key.startswith("GAMERHQ_STAGING_"))):
        raise ValueError("Unverified Production Compose configuration.")
    return values


def expected_inventory(old, upgrade):
    """Old inventory with the reviewed upgrades applied; unchanged without one.

    A package already at its target version stays as it is, so a leftover
    upgrade file is harmless for later Host-only releases.
    """
    if not upgrade:
        return old
    upgrades = upgrade.get("upgrades") if isinstance(upgrade, dict) else None
    if not isinstance(upgrades, dict) or not upgrades:
        raise ValueError("Invalid reviewed Skill upgrade.")
    new_skills = upgrade.get("newSkills", {})
    added = {name for name, versions in upgrades.items() if isinstance(versions, list) and versions[:1] == [None]}
    if (not isinstance(new_skills, dict) or set(new_skills) != added
            or any(not isinstance(entry, list) or len(entry) != 2 or not all(isinstance(v, str) and v for v in entry)
                   for entry in new_skills.values())):
        raise ValueError("Invalid reviewed new Skill.")
    packages = dict(old["packages"])
    changed = {}
    for name, versions in upgrades.items():
        if (not isinstance(name, str) or not name.startswith("gamerhq-skill-")
                or not isinstance(versions, list) or len(versions) != 2
                or not isinstance(versions[1], str) or not versions[1]
                or not (name in added or isinstance(versions[0], str) and versions[0])):
            raise ValueError("Invalid reviewed Skill upgrade.")
        source, target = versions
        if packages.get(name) == source:
            packages[name] = changed[name] = target
        elif packages.get(name) != target:
            raise ValueError("Active Skill version is not the reviewed upgrade source.")
    entries = {key: [entry[0], changed.get(entry[0], entry[1]), entry[2]]
               for key, entry in old["entries"].items()}
    for name in added & set(changed):
        skill_id, target = new_skills[name]
        if skill_id in entries:
            raise ValueError("New Skill uses an existing entry point.")
        entries[skill_id] = [name, changed[name], target]
    return {"packages": packages, "entries": entries}


def compare(old, new, values, running, upgrade=None):
    if expected_inventory(old, upgrade) != new:
        raise ValueError("Skill distribution or entry point inventory changed.")
    if any(key not in running or running[key] != value for key, value in values.items()):
        raise ValueError("Production configuration differs from the active container.")
    if not all(key in new["entries"] for key in configured(values)):
        raise ValueError("A configured Skill is unavailable in the candidate.")


def rehearsal(values):
    from tools.production_preflight import check
    from skill_runtime.runtime.packages import discover_installed_skills
    from skill_runtime.devtools import validate_skill_implementation
    inv = inventory()
    for package in discover_installed_skills(configured(values)):
        report = validate_skill_implementation(package.skill)
        if report.version != inv["entries"][package.entry_point][1]:
            raise ValueError("Skill version and manifest disagree.")
    errors, _ = check(values, db_path="/rehearsal/work.db", backup_dir="/rehearsal")
    if errors:
        raise ValueError("Offline database/configuration rehearsal failed.")


def main():
    try:
        operation = sys.argv[1]
        if operation == "inventory":
            print(json.dumps(inventory(), sort_keys=True))
        elif operation == "compare":
            with Path(sys.argv[2]).open() as stream:
                old = json.load(stream)
            with Path(sys.argv[3]).open() as stream:
                new = json.load(stream)
            with Path(sys.argv[4]).open() as stream:
                running = dict(entry.split("=", 1) for entry in json.load(stream))
            upgrade = None
            if len(sys.argv) > 5:
                with Path(sys.argv[5]).open() as stream:
                    upgrade = json.load(stream)
            compare(old, new, compose_environment(json.load(sys.stdin)), running, upgrade)
            print("REVIEWED_SKILL_INVENTORY_PASS" if upgrade else "UNCHANGED_SKILL_INVENTORY_PASS")
        elif operation == "rehearsal":
            rehearsal(compose_environment(json.load(sys.stdin)))
            print("REVIEWED_IMAGE_REHEARSAL_PASS")
        else:
            raise ValueError("Unknown operation.")
        return 0
    except Exception:
        # Never render env values, untrusted package output or traceback here.
        print("Reviewed image validation failed; inspect private evidence.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
