"""RC29 source boundary, not a live enrollment test."""
import os
import subprocess

import pytest

from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.policy import Denied


def test_new_generation_exact_identity():
    assert gen.RC29_GENERATION["previousGeneration"] == gen.RC28_GENERATION["id"]
    assert gen.RC29_PREDECESSOR_ACTIVATION_RUN == "49010220935"
    assert gen.is_active_upgrade({"tenantPilotGeneration": gen.RC29_GENERATION})
    assert gen.strict_upgrade_preflight({"tenantPilotGeneration": gen.RC29_GENERATION})


def fake_git(*, extra=False, deleted=False, altered=None):
    def git(*args):
        if args[:2] == ("diff", "--no-renames"):
            if "--diff-filter=D" in args:
                return b"unexpected.py\n" if deleted else b""
            paths = list(gen.RC29_SOURCE_PATHS)
            if extra:
                paths.append("unexpected.py")
            return ("\n".join(paths) + "\n").encode()
        if args[0] == "rev-parse":
            source, path = args[1].split(":", 1)
            return b"changed" if path == altered and source == gen.RC29_PIN["commit"] else b"same"
        raise AssertionError(args)
    return git


def test_exact_scope_passes():
    gen.verify_rc29_source_delta(fake_git())
    assert len(gen.RC29_SOURCE_PATHS) == 6


@pytest.mark.parametrize("kwargs", [{"extra": True}, {"deleted": True}] +
    [{"altered": path} for path in gen.RC29_PROTECTED_SOURCE_PATHS])
def test_unreviewed_scope_denied(kwargs):
    with pytest.raises(Denied, match="MIGRATION_REQUIRES_OWNER"):
        gen.verify_rc29_source_delta(fake_git(**kwargs))


def test_rc29_exact_public_source_scope():
    if os.environ.get("GAMERHQ_RC29_SOURCE_PROOF") != "true":
        pytest.skip("Exact pinned Git proof is exercised in the controller job")
    gen.verify_rc29_source_delta(lambda *args: subprocess.check_output(["git", *args], timeout=30))


def test_exact_candidate_ci_binds_export_and_offline():
    from tools.staging_automation.pilot_activation import verify_candidate_ci
    policy = {"tenantPilotGeneration": gen.RC29_GENERATION}
    expected = {"49033048537": 442191026, "49032288749": 361334574, "49032288711": 442191026}
    seen = []
    def read(_policy, path):
        run = path.rsplit("/", 1)[-1]
        seen.append(run)
        return {"workflow_id": expected[run], "head_sha": gen.RC29_PIN["commit"], "conclusion": "success"}
    verify_candidate_ci(policy, gen.RC29_PIN, read=read)
    assert seen == list(expected)
    for bad in ("workflow_id", "head_sha", "conclusion"):
        def reject(_policy, path):
            result = read(_policy, path)
            result[bad] = "wrong"
            return result
        with pytest.raises(Denied):
            verify_candidate_ci(policy, gen.RC29_PIN, read=reject)
    with pytest.raises(Denied):
        verify_candidate_ci(policy, gen.RC28_PIN, read=read)


def test_rc29_retained_rc28_fallback_requires_all_exact_runs():
    from tools.staging_automation.pilot_activation import verify_fallback_ci
    policy = {"tenantPilotGeneration": gen.RC29_GENERATION}
    expected = {"48992487382": 442191026, "48992231374": 361334574, "48992231277": 442191026}
    seen = []
    def read(received, path):
        assert received == policy
        run = path.rsplit("/", 1)[-1]
        seen.append(run)
        return {"workflow_id": expected[run], "head_sha": gen.RC28_PIN["commit"], "conclusion": "success"}
    verify_fallback_ci(policy, gen.RC28_PIN, read=read)
    assert seen == list(expected)
    def wrong_offline(received, path):
        result = read(received, path)
        if path.endswith("48992231374"):
            result["conclusion"] = "failure"
        return result
    with pytest.raises(Denied):
        verify_fallback_ci(policy, gen.RC28_PIN, read=wrong_offline)
    with pytest.raises(Denied):
        verify_fallback_ci(policy, gen.RC29_PIN, read=read)
