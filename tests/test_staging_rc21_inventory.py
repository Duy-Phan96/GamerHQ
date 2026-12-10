"""Offline synthetic RC21 inventory admission; no Docker or live state."""
from copy import deepcopy

import pytest

from tools.staging_automation.policy import Denied
from tools.staging_automation.rc21_inventory import require_inventory_delta


def inventory(sdk, event):
    return {
        "entries": {
            "awin-affiliate": ["gamerhq-skill-awin-affiliate", "0.9.3", "gamerhq_skill_awin_affiliate:create_skill"],
            "event-manager": ["gamerhq-skill-event-manager", event, "gamerhq_skill_event_manager:create_skill"],
            "progression": ["gamerhq-skill-xp-progression", "0.2.0", "gamerhq_skill_xp_progression:create_skill"],
            "recurring-posts": ["gamerhq-skill-recurring-posts", "1.2.3", "gamerhq_skill_recurring_posts:create_skill"],
        },
        "packages": {
            "gamerhq-skill-sdk": sdk, "gamerhq-skill-event-manager": event,
            "gamerhq-skill-awin-affiliate": "0.9.3",
            "gamerhq-skill-xp-progression": "0.2.0",
            "gamerhq-skill-recurring-posts": "1.2.3",
        },
    }


def pair():
    return inventory("0.3.2", "0.1.6"), inventory("0.3.3", "0.1.7")


def test_exact_pair_and_no_mutation():
    before, after = pair()
    original = deepcopy((before, after))
    require_inventory_delta(before, after)
    assert (before, after) == original


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("change", [
    "sdk", "event_entry_version", "event_package_version", "event_distribution",
    "event_entrypoint", "awin", "progression", "recurring", "extra_package",
    "missing_package", "extra_entry", "missing_entry", "extra_root",
    "missing_root", "empty", "wrong_type",
])
def test_reject_inventory_tampering(side, change):
    values = list(pair())
    value = values[side]
    if change == "sdk":
        value["packages"]["gamerhq-skill-sdk"] = "0.3.3" if side == 0 else "0.3.2"
    elif change == "event_entry_version":
        value["entries"]["event-manager"][1] = "0.0.0"
    elif change == "event_package_version":
        value["packages"]["gamerhq-skill-event-manager"] = "0.0.0"
    elif change == "event_distribution":
        value["entries"]["event-manager"][0] = "unexpected"
    elif change == "event_entrypoint":
        value["entries"]["event-manager"][2] = "unexpected:create_skill"
    elif change in ("awin", "progression", "recurring"):
        key = {"awin": "awin-affiliate", "progression": "progression", "recurring": "recurring-posts"}[change]
        row = value["entries"][key]
        row[1] = "9.9.9"
        value["packages"][row[0]] = "9.9.9"
    elif change == "extra_package":
        value["packages"]["unexpected"] = "1.0"
    elif change == "missing_package":
        del value["packages"]["gamerhq-skill-sdk"]
    elif change == "extra_entry":
        value["entries"]["unexpected"] = ["unexpected", "1.0", "unexpected:create_skill"]
    elif change == "missing_entry":
        del value["entries"]["progression"]
    elif change == "extra_root":
        value["unexpected"] = True
    elif change == "missing_root":
        del value["entries"]
    elif change == "empty":
        values[side] = {}
    elif change == "wrong_type":
        values[side] = []
    with pytest.raises(Denied) as exc:
        require_inventory_delta(*values)
    assert exc.value.code == "IMMUTABLE_RELEASE_CHANGED"


def test_reject_reversed_and_noop_pair():
    before, after = pair()
    for wrong in [(after, before), (before, before), (after, after)]:
        with pytest.raises(Denied):
            require_inventory_delta(*wrong)
