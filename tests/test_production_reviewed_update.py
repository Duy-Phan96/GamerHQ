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
            "DISCORD_TOKEN": "synthetic"}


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
