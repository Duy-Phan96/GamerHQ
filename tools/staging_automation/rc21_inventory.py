"""RC21 exact package-inventory admission; offline and side-effect free.

Not a controller or an activation authorization. The RC21 controller must
also bind reviewed image identities, wheel bytes, restore and recovery gates.
Historical RC20 admission remains untouched.
"""
from .policy import Denied


def _expected(sdk_version, event_version):
    entries = {
        "awin-affiliate": ["gamerhq-skill-awin-affiliate", "0.9.3", "gamerhq_skill_awin_affiliate:create_skill"],
        "event-manager": ["gamerhq-skill-event-manager", event_version, "gamerhq_skill_event_manager:create_skill"],
        "progression": ["gamerhq-skill-xp-progression", "0.2.0", "gamerhq_skill_xp_progression:create_skill"],
        "recurring-posts": ["gamerhq-skill-recurring-posts", "1.2.3", "gamerhq_skill_recurring_posts:create_skill"],
    }
    packages = {row[0]: row[1] for row in entries.values()}
    packages["gamerhq-skill-sdk"] = sdk_version
    return {"entries": entries, "packages": packages}


def require_inventory_delta(before, after):
    """Reject every delta except RC20 SDK/Event Manager to RC21 SDK/Event Manager."""
    if (before != _expected("0.3.2", "0.1.6")
            or after != _expected("0.3.3", "0.1.7")):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
