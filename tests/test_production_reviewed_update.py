"""Offline tests of the immutable Host-only update validation contract."""
import pytest
from tools.production_reviewed_update import compare, compose_environment, configured


def inventory():
    return {"packages": {"gamerhq-skill-sdk": "0.3.2"},
            "entries": {key: ["synthetic", "1.0", "synthetic:factory"] for key in
                        ("recurring-posts", "progression", "awin-affiliate", "event-manager")}}


def values():
    return {"GAMERHQ_EXTERNAL_SKILLS": "event-manager",
            "GAMERHQ_DB_PATH": "/app/runtime/data/gamerhq.db",
            "DISCORD_TOKEN": "dummy"}


def test_host_update_preserves_all_packages_and_configured_skills():
    old, new, env = inventory(), inventory(), values()
    compare(old, new, env, dict(env, PATH="/usr/bin"))
    new["packages"]["gamerhq-skill-sdk"] = "0.3.3"
    with pytest.raises(ValueError, match="inventory changed"):
        compare(old, new, env, env)
    new = inventory()
    del new["entries"]["event-manager"]
    with pytest.raises(ValueError):
        compare(new, new, env, env)
    with pytest.raises(ValueError, match="configuration differs"):
        compare(old, old, env, dict(env, DISCORD_TOKEN="different"))


def test_compose_rejects_staging_and_other_image():
    service = {"image": "gamerhq-bot:local", "container_name": "gamerhq-bot", "environment": values()}
    config = {"services": {"gamerhq": service}}
    assert compose_environment(config) == values()
    service["environment"]["GAMERHQ_STAGING_TENANT_PILOT"] = "1"
    with pytest.raises(ValueError):
        compose_environment(config)
    service["environment"].pop("GAMERHQ_STAGING_TENANT_PILOT")
    service["image"] = "different:latest"
    with pytest.raises(ValueError):
        compose_environment(config)


@pytest.mark.parametrize("value", ["event-manager,event-manager", "Bad", "event-manager;other"])
def test_invalid_external_configuration(value):
    with pytest.raises(ValueError):
        configured({"GAMERHQ_EXTERNAL_SKILLS": value})


def test_reviewed_script_bash_syntax_and_requires_exact_arguments():
    import shutil
    import subprocess
    from pathlib import Path
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    path = Path(__file__).resolve().parents[1] / "scripts" / "update-reviewed-image.sh"
    subprocess.run([bash, "-n", str(path)], check=True)
    for args in ([], ["main", "latest"], ["f" * 40, "gamerhq-bot:local"]):
        result = subprocess.run([bash, str(path), *args], capture_output=True, text=True)
        assert result.returncode == 2
        assert "Usage:" in result.stderr


@pytest.mark.parametrize("update, reported, line", [
    (0, 536870912, "REVIEWED_MEMORY_LIMIT_SET"),
    (1, 0, "REVIEWED_MEMORY_LIMIT_NOT_SET"),
    (0, 0, "REVIEWED_MEMORY_LIMIT_NOT_SET"),
])
def test_memory_limit_follows_the_health_checks_and_never_fails_the_release(update, reported, line):
    import shutil
    import subprocess
    from pathlib import Path
    from tools.production_release import PUBLIC_LINE
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    root = Path(__file__).resolve().parents[1]
    text = (root / "scripts/update-reviewed-image.sh").read_text()
    start = text.index("if docker update")
    assert text.index("tools.container_health") < start < text.index("REVIEWED_IMAGE_ACTIVE")
    block = text[start:text.index("\nfi\n", start) + 4]
    fake = f"set -euo pipefail\ndocker() {{ if [[ $1 == update ]]; then return {update}; fi; echo {reported}; }}\n"
    result = subprocess.run([bash, "-c", fake + block + "echo CONTINUED"], capture_output=True, text=True)
    assert result.returncode == 0 and "CONTINUED" in result.stdout
    printed = result.stdout + result.stderr
    assert line + " " in printed and PUBLIC_LINE.match(line)
    # A limit in compose.yaml would stop approved releases: BASE_CHANGED_MANUAL_RELEASE.
    assert "mem_limit" not in (root / "compose.yaml").read_text()


def upgrade_inventory(em="0.1.12", progression="0.3.0"):
    return {"packages": {"gamerhq-skill-sdk": "0.3.3", "gamerhq-skill-event-manager": em,
                         "gamerhq-skill-xp-progression": progression},
            "entries": {"event-manager": ["gamerhq-skill-event-manager", em, "em:create_skill"],
                        "progression": ["gamerhq-skill-xp-progression", progression, "xp:create_skill"]}}


UPGRADE = {"upgrades": {"gamerhq-skill-event-manager": ["0.1.12", "0.1.13"],
                        "gamerhq-skill-xp-progression": ["0.3.0", "0.5.0"]}}


def test_reviewed_skill_upgrade_allows_exactly_the_listed_versions():
    from tools.production_reviewed_update import expected_inventory
    old, new = upgrade_inventory(), upgrade_inventory("0.1.13", "0.5.0")
    assert expected_inventory(old, UPGRADE) == new
    assert expected_inventory(old, None) == old
    # Leftover file after the upgrade: Host-only releases stay unchanged.
    assert expected_inventory(new, UPGRADE) == new
    env = {"GAMERHQ_DB_PATH": "/app/runtime/data/gamerhq.db"}
    with pytest.raises(ValueError, match="inventory changed"):
        compare(old, new, env, env)
    with pytest.raises(ValueError, match="inventory changed"):
        compare(old, upgrade_inventory("0.1.14", "0.5.0"), env, env, UPGRADE)
    sdk = upgrade_inventory("0.1.13", "0.5.0")
    sdk["packages"]["gamerhq-skill-sdk"] = "0.3.4"
    with pytest.raises(ValueError, match="inventory changed"):
        compare(old, sdk, env, env, UPGRADE)
    with pytest.raises(ValueError, match="upgrade source"):
        expected_inventory(upgrade_inventory("0.1.11"), UPGRADE)
    for bad in ({"upgrades": {}}, {"upgrades": {"other": ["1", "2"]}},
                {"upgrades": {"gamerhq-skill-x": ["1"]}}):
        with pytest.raises(ValueError):
            expected_inventory(old, bad)


def test_committed_upgrade_file_matches_the_skill_lock():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "deploy/production/skill-upgrade.json").read_text())
    lock = (root / "requirements-skills.lock").read_text()
    target = data["upgrades"]["gamerhq-skill-xp-progression"][1]
    assert f"gamerhq_skill_xp_progression-{target}-py3-none-any.whl" in lock
    for wheel in data["wheels"]:
        name, version = wheel["file"].split("-")[:2]
        assert data["upgrades"][name.replace("_", "-")][1] == version
        if name == "gamerhq_skill_xp_progression":
            assert "sha256=" + wheel["sha256"] in lock
