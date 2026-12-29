"""The RC14 exception is narrowly pinned; the old Host-only guard is unchanged."""
import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest

from tools.production_reviewed_update import configured as current_configured, compare as host_compare

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reviewed_event_manager_015", ROOT / "scripts/reviewed_event_manager_015.py")
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)


def configured(values):
    """This finished transition knows only the Skills bundled at its time."""
    return tuple(skill for skill in current_configured(values) if skill != "translator")


def test_exact_pair_and_existing_configuration_only():
    old, new = upgrade.expected_inventory("0.1.4"), upgrade.expected_inventory("0.1.5")
    values = {"GAMERHQ_EXTERNAL_SKILLS": "event-manager", "DISCORD_TOKEN": "synthetic"}
    upgrade.compare(old, new, values, dict(values, PATH="/usr/bin"), configured)
    with pytest.raises(ValueError):
        host_compare(old, new, values, values)
    for wrong in ("0.1.4", "0.1.6"):
        with pytest.raises(ValueError):
            upgrade.compare(old, upgrade.expected_inventory(wrong), values, values, configured)
    with pytest.raises(ValueError):
        upgrade.compare(old, new, values, dict(values, DISCORD_TOKEN="different"), configured)
    with pytest.raises(ValueError):
        upgrade.compare(old, new, {}, {}, configured)


@pytest.mark.parametrize("change", ["sdk", "other", "entry", "extra", "removed"])
def test_any_unrelated_package_change_rejected(change):
    old, new = upgrade.expected_inventory("0.1.4"), upgrade.expected_inventory("0.1.5")
    if change == "sdk":
        new["packages"]["gamerhq-skill-sdk"] = "0.3.3"
    elif change == "other":
        new["packages"]["gamerhq-skill-awin-affiliate"] = "0.9.4"
    elif change == "entry":
        new["entries"]["event-manager"][2] = "unexpected:create_skill"
    elif change == "extra":
        new["packages"]["unexpected"] = "1.0"
    else:
        del new["entries"]["progression"]
    values = {"GAMERHQ_EXTERNAL_SKILLS": "event-manager"}
    with pytest.raises(ValueError):
        upgrade.compare(old, new, values, values, configured)


def test_exact_arguments_and_shell_syntax():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("Bash unavailable")
    path = ROOT / "scripts/update-reviewed-event-manager-015.sh"
    subprocess.run([bash, "-n", str(path)], check=True)
    for args in ([], ["f" * 40, "sha256:" + "1" * 64, "APPROVE RC14 PRODUCTION EVENT MANAGER UPGRADE"],
                 ["f" * 40, "sha256:1b2d097fcef2763caf5242f4310ea63aee8966a271f535c9ff49fb0ce6e14293"]):
        result = subprocess.run([bash, str(path), *args], capture_output=True, text=True)
        assert result.returncode == 2 and "Usage:" in result.stderr
