"""RC32 source boundary, not a live enrollment test."""
import os
import subprocess

import pytest

from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.policy import Denied


def test_new_generation_exact_identity():
    assert gen.RC32_GENERATION["previousGeneration"] == gen.RC31_GENERATION["id"]
    assert gen.RC32_PREDECESSOR_ACTIVATION_RUN == "49101762921"
    assert gen.is_active_upgrade({"tenantPilotGeneration": gen.RC32_GENERATION})
    assert gen.strict_upgrade_preflight({"tenantPilotGeneration": gen.RC32_GENERATION})


def fake_git(*, extra=False, deleted=False, altered=None):
    def git(*args):
        if args[:2] == ("diff", "--no-renames"):
            if "--diff-filter=D" in args:
                return b"unexpected.py\n" if deleted else b""
            paths = list(gen.RC32_SOURCE_PATHS)
            if extra:
                paths.append("unexpected.py")
            return ("\n".join(paths) + "\n").encode()
        if args[0] == "rev-parse":
            source, path = args[1].split(":", 1)
            return b"changed" if path == altered and source == gen.RC32_PIN["commit"] else b"same"
        raise AssertionError(args)
    return git


def test_exact_scope_passes():
    gen.verify_rc32_source_delta(fake_git())
    assert len(gen.RC32_SOURCE_PATHS) == 14


@pytest.mark.parametrize("kwargs", [{"extra": True}, {"deleted": True}] +
    [{"altered": path} for path in gen.RC32_PROTECTED_SOURCE_PATHS])
def test_unreviewed_scope_denied(kwargs):
    with pytest.raises(Denied, match="MIGRATION_REQUIRES_OWNER"):
        gen.verify_rc32_source_delta(fake_git(**kwargs))


def test_rc32_exact_public_source_scope():
    if os.environ.get("GAMERHQ_RC32_SOURCE_PROOF") != "true":
        pytest.skip("Exact pinned Git proof is exercised in the controller job")
    gen.verify_rc32_source_delta(lambda *args: subprocess.check_output(["git", *args], timeout=30))


def test_exact_candidate_ci_binds_export_and_offline():
    from tools.staging_automation.pilot_activation import verify_candidate_ci
    policy = {"tenantPilotGeneration": gen.RC32_GENERATION}
    expected = {"49110860052": 442191026, "49110649073": 361334574, "49110649089": 442191026}
    seen = []
    def read(_policy, path):
        run = path.rsplit("/", 1)[-1]
        seen.append(run)
        return {"workflow_id": expected[run], "head_sha": gen.RC32_PIN["commit"], "conclusion": "success"}
    verify_candidate_ci(policy, gen.RC32_PIN, read=read)
    assert seen == list(expected)
    for bad in ("workflow_id", "head_sha", "conclusion"):
        def reject(_policy, path):
            result = read(_policy, path)
            result[bad] = "wrong"
            return result
        with pytest.raises(Denied):
            verify_candidate_ci(policy, gen.RC32_PIN, read=reject)
    with pytest.raises(Denied):
        verify_candidate_ci(policy, gen.RC31_PIN, read=read)


def test_rc32_retained_rc31_fallback_requires_all_exact_runs():
    from tools.staging_automation.pilot_activation import verify_fallback_ci
    policy = {"tenantPilotGeneration": gen.RC32_GENERATION}
    expected = {"49092273912": 442191026, "49091599610": 361334574, "49091599612": 442191026}
    seen = []
    def read(received, path):
        assert received == policy
        run = path.rsplit("/", 1)[-1]
        seen.append(run)
        return {"workflow_id": expected[run], "head_sha": gen.RC31_PIN["commit"], "conclusion": "success"}
    verify_fallback_ci(policy, gen.RC31_PIN, read=read)
    assert seen == list(expected)
    def wrong_offline(received, path):
        result = read(received, path)
        if path.endswith("49091599610"):
            result["conclusion"] = "failure"
        return result
    with pytest.raises(Denied):
        verify_fallback_ci(policy, gen.RC31_PIN, read=wrong_offline)
    with pytest.raises(Denied):
        verify_fallback_ci(policy, gen.RC32_PIN, read=read)
