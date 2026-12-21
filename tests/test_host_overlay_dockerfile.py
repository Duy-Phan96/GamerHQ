"""The Host-only overlay must install exactly the sources of the main Dockerfile."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source_lines(path):
    lines = path.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("COPY --chown=gamerhq:gamerhq bot.py"))
    end = next(i for i, line in enumerate(lines) if line.startswith("USER gamerhq"))
    return lines[start:end]


def test_overlay_copies_the_same_host_sources():
    main = source_lines(ROOT / "Dockerfile")
    overlay = source_lines(ROOT / "deploy/production/Dockerfile.host-overlay")
    assert overlay == main


def test_overlay_removes_every_copied_source_before_copying():
    text = (ROOT / "deploy/production/Dockerfile.host-overlay").read_text()
    removal = text.split("RUN rm -rf", 1)[1].split("\n\n", 1)[0]
    for line in source_lines(ROOT / "Dockerfile"):
        if not line.startswith("COPY"):
            continue
        for source in line.split()[2:-1]:
            assert "/app/" + source.rstrip("/") in removal, source
    assert "/app/BUILD_COMMIT" in removal


def test_overlay_never_reinstalls_packages():
    text = (ROOT / "deploy/production/Dockerfile.host-overlay").read_text()
    assert "pip install" not in text
    body = text.split("FROM", 1)[1].replace("requirements*.lock", "")
    # Only the reviewed Skills lock is copied (self-test reference), never installed from.
    assert body.count("requirements") == 1 and "COPY requirements-skills.lock ./" in body
    assert "--requirement" not in body


def test_skill_overlay_matches_host_overlay_plus_wheels_only():
    host = (ROOT / "deploy/production/Dockerfile.host-overlay").read_text()
    skill = (ROOT / "deploy/production/Dockerfile.skill-overlay").read_text()
    assert source_lines(ROOT / "deploy/production/Dockerfile.skill-overlay") == source_lines(ROOT / "Dockerfile")
    assert host.split("RUN rm -rf", 1)[1].split("\n\n", 1)[0] in skill
    assert "pip install --no-cache-dir --no-deps" in skill and "pip check" in skill
    # Only the reviewed Skills lock is copied (self-test reference), never installed from.
    body = skill.split("FROM", 1)[1]
    assert body.count("requirements") == 1 and "COPY requirements-skills.lock ./" in body
    assert "--requirement" not in body


def test_every_data_folder_ships_in_every_image():
    # RC41: data/faq was missing from the images, Apply Template failed in Production.
    folders = sorted(p.name for p in (ROOT / "data").iterdir() if p.is_dir())
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    for name in folders:
        assert f"!data/{name}/" in ignore, name
        for path in ("Dockerfile", "deploy/production/Dockerfile.host-overlay",
                     "deploy/production/Dockerfile.skill-overlay", "deploy/staging/Dockerfile.auto-overlay"):
            text = (ROOT / path).read_text()
            assert f"COPY --chown=gamerhq:gamerhq data/{name}/ ./data/{name}/" in text, (path, name)
