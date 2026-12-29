from pathlib import Path

import pytest

from tools.qualify_shallow_host import (
    BASE, MAX_PUBLIC_LAYERS, locked_packages, reviewed_dockerfile, verify_image, verify_base_prefix,
)

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "sha256:" + "a" * 64
COMMIT = "b" * 40


def image():
    return {"Id": DIGEST, "Os": "linux", "Architecture": "amd64",
            "RootFS": {"Layers": [DIGEST]},
            "Config": {"User": "gamerhq", "WorkingDir": "/app",
                       "Cmd": ["python", "bot.py"], "Entrypoint": None,
                       "Labels": {"org.opencontainers.image.revision": COMMIT},
                       "Healthcheck": {"Test": ["CMD", "python", "-m", "tools.container_health"]}}}


def test_current_lock_and_reviewed_dockerfile():
    versions, urls = locked_packages(ROOT)
    assert versions["discord.py"]
    assert versions["gamerhq-skill-recurring-posts"] == "1.2.3"
    assert versions["gamerhq-skill-xp-progression"] == "0.8.1"
    assert urls["gamerhq-skill-xp-progression"] == (
        "https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.8.1/gamerhq_skill_xp_progression-0.8.1-py3-none-any.whl"
    )
    assert versions["gamerhq-skill-translator"] == "0.1.0"
    assert len(urls) == 4 and sum("/archive/" in url for url in urls.values()) == 2
    base = "docker.io/library/python@" + DIGEST
    assert BASE.fullmatch(base)
    assert reviewed_dockerfile(ROOT, base) == (ROOT / "Dockerfile").read_text().replace(
        "FROM python:3.12-slim", "FROM " + base, 1)


@pytest.mark.parametrize("base", ["python:3.12-slim", "other/python@" + DIGEST,
                                  "docker.io/library/python@sha256:abc"])
def test_moving_or_untrusted_base_rejected(base):
    with pytest.raises(ValueError):
        reviewed_dockerfile(ROOT, base)


def test_image_layer_budget():
    row = image()
    assert verify_image(row, COMMIT) == 1
    row["RootFS"]["Layers"] = [DIGEST] * MAX_PUBLIC_LAYERS
    assert verify_image(row, COMMIT) == MAX_PUBLIC_LAYERS
    row["RootFS"]["Layers"].append(DIGEST)
    with pytest.raises(ValueError, match="layer budget"):
        verify_image(row, COMMIT)
    row["RootFS"]["Layers"] = [DIGEST] * 497
    with pytest.raises(ValueError):
        verify_image(row, COMMIT)


@pytest.mark.parametrize("change", [{"User": "root"}, {"Cmd": ["bash"]},
    {"Entrypoint": ["bash"]}, {"Volumes": {"/app": {}}},
    {"ExposedPorts": {"8080/tcp": {}}}, {"Labels": {}}, {"Healthcheck": {}}])
def test_unreviewed_runtime_configuration_rejected(change):
    row = image()
    row["Config"].update(change)
    with pytest.raises(ValueError, match="runtime configuration"):
        verify_image(row, COMMIT)


def test_wrong_platform_or_commit_rejected():
    row = image()
    with pytest.raises(ValueError):
        verify_image(row, "c" * 40)
    row["Architecture"] = "arm64"
    with pytest.raises(ValueError):
        verify_image(row, COMMIT)


def test_unknown_lock_entry_fails_closed(tmp_path):
    (tmp_path / "requirements.lock").write_text("discord.py>=2\n")
    (tmp_path / "requirements-skills.lock").write_text((ROOT / "requirements-skills.lock").read_text())
    with pytest.raises(ValueError):
        locked_packages(tmp_path)
    (tmp_path / "requirements.lock").write_text((ROOT / "requirements.lock").read_text())
    (tmp_path / "requirements-skills.lock").write_text("unreviewed-skill @ https://example.invalid/test.zip\n")
    with pytest.raises(ValueError):
        locked_packages(tmp_path)


def test_base_ancestry_must_match():
    base = image()
    result = image()
    result["RootFS"]["Layers"] += ["sha256:" + "b" * 64]
    assert verify_base_prefix(base, result) == 1
    base["RootFS"]["Layers"] = ["sha256:" + "c" * 64]
    with pytest.raises(ValueError, match="pinned Python base"):
        verify_base_prefix(base, result)


@pytest.mark.parametrize("replacement", [
    "gamerhq-skill-xp-progression @ https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.8.1/gamerhq_skill_xp_progression-0.8.1-py3-none-any.whl",
    "gamerhq-skill-xp-progression @ https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.8.1/gamerhq_skill_xp_progression-0.8.1-py3-none-any.whl#sha256=" + "0" * 64,
    "gamerhq-skill-xp-progression @ https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/archive/1d1ae38c83cccb5ed85b0e3ed40e18fbec9d7c1f.zip",
])
def test_progression_requires_exact_reviewed_wheel(tmp_path, replacement):
    (tmp_path / "requirements.lock").write_text((ROOT / "requirements.lock").read_text())
    lock = (ROOT / "requirements-skills.lock").read_text()
    (tmp_path / "requirements-skills.lock").write_text(lock.replace(
        "gamerhq-skill-xp-progression @ https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.8.1/gamerhq_skill_xp_progression-0.8.1-py3-none-any.whl#sha256=398b618cd35ff09d00511b0c37c71766f3cd281da655a4db66b3bcaa8f9de37a", replacement))
    with pytest.raises(ValueError, match="Unexpected external Skill lock entry"):
        locked_packages(tmp_path)
