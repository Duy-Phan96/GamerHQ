"""Offline exact RC21 package pair, no live or Docker actions."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc21_packages as rc
from tools.staging_automation.policy import Denied


def test_exact_pins():
    assert rc.BASELINE_IMAGE == rc.retained_rc20.CANDIDATE_IMAGE
    assert rc.CANDIDATE_COMMIT == "f4bedf775716601a373260da0201df489743e4a6"
    assert rc.CANDIDATE_IMAGE == "sha256:eec44fa7ae1ebf94f5da2d9910577a1376a6faa7b8444139193fba118b12933b"
    assert rc.FALLBACK_SDK_VERSION == "0.3.2"
    assert rc.SDK_VERSION == "0.3.3"
    assert rc.FALLBACK_VERSION == "0.1.6"
    assert rc.SKILL_VERSION == "0.1.7"


def test_sdk_probe_pins_new_bytes_and_authority():
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock(return_value="PASS"))
    rc.verify_candidate_sdk(backend, rc.CANDIDATE_IMAGE)
    argv = backend.run.call_args.args[0]
    assert argv[-2:] == [rc.SDK_VERSION, rc.SDK_SHA256]
    assert "management_authority" in argv[-4]
    assert "--network" in argv and "--pull" in argv
    with pytest.raises(Denied):
        rc.verify_candidate_sdk(backend, rc.BASELINE_IMAGE)
    backend.run.return_value = "WRONG"
    with pytest.raises(Denied):
        rc.verify_candidate_sdk(backend, rc.CANDIDATE_IMAGE)


def test_pair_receipt_binds_both_packages(monkeypatch):
    backend = SimpleNamespace(profile={"environment": "staging"})
    monkeypatch.setattr(rc.retained_rc20, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(side_effect=[{}, {}]))
    delta = MagicMock()
    monkeypatch.setattr(rc, "require_inventory_delta", delta)
    proof = rc.verify_pair(backend)
    assert proof["state"] == "RC21_PAIR_VERIFIED"
    assert proof["fallbackSdkSha256"] == rc.FALLBACK_SDK_SHA256
    assert proof["sdkSha256"] == rc.SDK_SHA256
    assert proof["fallbackSkillSha256"] == rc.FALLBACK_SKILL_SHA256
    assert proof["skillSha256"] == rc.SKILL_SHA256
    delta.assert_called_once_with({}, {})
    prepared = {"candidateImage": rc.CANDIDATE_IMAGE, "packageQualification": proof}
    rc.verify_prepared_packages(prepared)
    for field in ("sdkSha256", "fallbackSdkSha256", "skillSha256", "fallbackSkillSha256",
                  "candidateCommit", "candidateImage", "fallbackImage", "activationAuthorized"):
        bad = deepcopy(prepared)
        bad["packageQualification"][field] = "wrong"
        with pytest.raises(Denied):
            rc.verify_prepared_packages(bad)


def test_reject_production_and_non_descendant(monkeypatch):
    backend = SimpleNamespace(profile={"environment": "production"}, run=MagicMock())
    with pytest.raises(Denied):
        rc.verify_pair(backend)
    backend.run.assert_not_called()
    backend.profile["environment"] = "staging"
    inspect = MagicMock(side_effect=[["base"] * 18, ["wrong"] * 21])
    monkeypatch.setattr(rc, "inspect_image", inspect)
    probe = MagicMock()
    monkeypatch.setattr(rc, "verify_candidate_sdk", probe)
    with pytest.raises(Denied):
        rc.verify_candidate_image(backend)
    probe.assert_not_called()


def test_restore_and_prestart_rollback(monkeypatch):
    backend = SimpleNamespace(profile={"environment": "staging"})
    rehearsal = MagicMock()
    monkeypatch.setattr(rc, "_rehearse_restored_tenants", rehearsal)
    rc.rehearse_restored_tenants(backend, rc.CANDIDATE_IMAGE, rc.BASELINE_IMAGE, {})
    rehearsal.assert_called_once_with(backend, rc.CANDIDATE_IMAGE, rc.BASELINE_IMAGE, {},
        expected_fallback=rc.BASELINE_IMAGE, fallback_version="0.1.6", candidate_version="0.1.7", run=None)
    stopped = {"Image": rc.BASELINE_IMAGE, "State": {"Running": False}}
    rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, stopped)
    with pytest.raises(Denied):
        rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": True}, stopped)
