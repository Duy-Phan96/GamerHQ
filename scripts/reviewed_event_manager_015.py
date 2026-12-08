"""Exact RC14 Event Manager inventory transition for the owner-only update.

This helper does not deploy or authorize a deployment. The unchanged Host-only
comparison remains fail-closed in tools.production_reviewed_update.
"""
import json
import sys
from pathlib import Path


def expected_inventory(version):
    entries = {
        "awin-affiliate": ["gamerhq-skill-awin-affiliate", "0.9.3", "gamerhq_skill_awin_affiliate:create_skill"],
        "event-manager": ["gamerhq-skill-event-manager", version, "gamerhq_skill_event_manager:create_skill"],
        "progression": ["gamerhq-skill-xp-progression", "0.2.0", "gamerhq_skill_xp_progression:create_skill"],
        "recurring-posts": ["gamerhq-skill-recurring-posts", "1.2.3", "gamerhq_skill_recurring_posts:create_skill"],
    }
    return {"entries": entries, "packages": {**{row[0]: row[1] for row in entries.values()},
            "gamerhq-skill-sdk": "0.3.2"}}


def compare(old, new, values, running, configured):
    if old != expected_inventory("0.1.4") or new != expected_inventory("0.1.5"):
        raise ValueError("Unexpected package or entry point transition.")
    if any(key not in running or running[key] != value for key, value in values.items()):
        raise ValueError("Production configuration differs from the active container.")
    required = configured(values)
    if "event-manager" not in required or not all(key in new["entries"] for key in required):
        raise ValueError("Expected configured Skill unavailable.")


def main():
    # The reviewed, unchanged Host checker is extracted into the private
    # working directory by the owner-invoked script; no environment logging.
    from check import compose_environment, configured
    try:
        if len(sys.argv) != 4:
            raise ValueError("Expected three private inventory/config inputs.")
        old, new, env = (json.loads(Path(path).read_text()) for path in sys.argv[1:])
        compare(old, new, compose_environment(json.load(sys.stdin)),
                dict(entry.split("=", 1) for entry in env), configured)
        print("EXACT_EVENT_MANAGER_015_TRANSITION_PASS")
        return 0
    except Exception:
        print("Reviewed Skill transition rejected; inspect private evidence.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
