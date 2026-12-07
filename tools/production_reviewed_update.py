"""Credential-safe checks for an owner-approved, immutable Host-only update.

Skill versions may not change here. A Skill upgrade needs its own migration
and package qualification. The owner supplies a previously qualified image ID.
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
    return tuple(dict.fromkeys(("recurring-posts", "progression", "awin-affiliate", *ids)))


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


def compare(old, new, values, running):
    if old != new:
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
            compare(old, new, compose_environment(json.load(sys.stdin)), running)
            print("UNCHANGED_SKILL_INVENTORY_PASS")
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
