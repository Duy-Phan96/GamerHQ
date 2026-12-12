"""RC26 source boundary, not a live enrollment test."""
import os
import subprocess

import pytest

from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.policy import Denied


def test_new_generation_exact_identity():
    assert gen.RC26_GENERATION["previousGeneration"] == gen.RC25_GENERATION["id"]
    assert gen.RC26_PREDECESSOR_ACTIVATION_RUN == "48900664213"
    assert gen.is_active_upgrade({"tenantPilotGeneration": gen.RC26_GENERATION})
    assert gen.strict_upgrade_preflight({"tenantPilotGeneration": gen.RC26_GENERATION})


def fake_git(*, extra=False, deleted=False, altered=None):
    def git(*args):
        if args[:2] == ("diff", "--no-renames"):
            if "--diff-filter=D" in args:
                return b"unexpected.py\n" if deleted else b""
            paths = list(gen.RC26_SOURCE_PATHS)
            if extra:
                paths.append("unexpected.py")
            return ("\n".join(paths) + "\n").encode()
        if args[0] == "rev-parse":
            source, path = args[1].split(":", 1)
            return b"changed" if path == altered and source == gen.RC26_PIN["commit"] else b"same"
        raise AssertionError(args)
    return git


def test_exact_scope_passes():
    gen.verify_rc26_source_delta(fake_git())
    assert len(gen.RC26_SOURCE_PATHS) == 27


@pytest.mark.parametrize("kwargs", [{"extra": True}, {"deleted": True}] +
    [{"altered": path} for path in gen.RC26_PROTECTED_SOURCE_PATHS])
def test_unreviewed_scope_denied(kwargs):
    with pytest.raises(Denied, match="MIGRATION_REQUIRES_OWNER"):
        gen.verify_rc26_source_delta(fake_git(**kwargs))


def test_rc26_exact_public_source_scope():
    if os.environ.get("GAMERHQ_RC26_SOURCE_PROOF") != "true":
        pytest.skip("Exact pinned Git proof is exercised in the controller job")
    gen.verify_rc26_source_delta(lambda *args: subprocess.check_output(["git", *args], timeout=30))

