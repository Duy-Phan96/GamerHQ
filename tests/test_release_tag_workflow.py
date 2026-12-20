"""release-tag.yml must accept the real RC versions (v1.0.0-beta.2-rc36 failed once)."""
import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release-tag.yml"


def pattern():
    match = re.search(r'\[\[ "\$version" =~ (\S+) &&', WORKFLOW.read_text())
    return re.compile(match.group(1))


def test_release_versions_accepted():
    for version in ("1.0.0-beta.2-rc36", "1.0.0-beta.2-rc35", "1.0.0"):
        assert pattern().fullmatch(version), version


def test_garbage_rejected():
    for version in ("", "v1.0.0", "1.0.0;rm", "1.0.0 beta"):
        assert not pattern().fullmatch(version), version
