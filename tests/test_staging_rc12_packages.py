"""RC12-specific immutable pin and fallback isolation regressions."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc12_packages as rc12, shallow_packages as rc11
from tools.staging_automation.policy import Denied


def test_rc12_and_rc11_pins_do_not_alias():
    rc12.check_pin(rc12.PUBLIC_PIN)
    assert rc12.BASELINE_COMMIT == rc11.PUBLIC_PIN["commit"]
    assert rc12.BASELINE_IMAGE != rc11.BASELINE_IMAGE
    for pin in (rc11.PUBLIC_PIN, {**rc12.PUBLIC_PIN, "configSha256": "a" * 64},
                {**rc12.PUBLIC_PIN, "archiveSha256": "b" * 64}):
        with pytest.raises(Denied):
            rc12.check_pin(pin)


@pytest.mark.parametrize("env", ["production", "test"])
def test_no_package_or_intake_outside_staging(env):
    backend = SimpleNamespace(profile={"environment": env}, inspect=MagicMock(), run=MagicMock())
    with pytest.raises(Denied):
        rc12.stage_shallow_packages(backend, rc12.PUBLIC_PIN)
    with pytest.raises(Denied):
        rc12.import_public_image(backend, rc12.PUBLIC_PIN)
    backend.inspect.assert_not_called()
    backend.run.assert_not_called()


def test_rc10_baseline_rejected_before_loading():
    backend = SimpleNamespace(profile={"environment": "staging"},
        inspect=MagicMock(return_value={"Image": rc11.BASELINE_IMAGE}), run=MagicMock())
    with pytest.raises(Denied):
        rc12.stage_shallow_packages(backend, rc12.PUBLIC_PIN)
    backend.run.assert_not_called()


def prepared():
    candidate = "sha256:" + "f" * 64
    pin = rc12.PUBLIC_PIN
    return {"candidateImage": candidate, "packageQualification": {
        "state": "SHALLOW_PACKAGES_OFFLINE_VERIFIED", "candidateImage": candidate,
        "candidateCommit": pin["commit"], "publicImage": pin["image"],
        "publicLayers": pin["layerCount"], "candidateLayers": pin["layerCount"] + 3,
        "sdkVersion": rc12.SDK_VERSION, "sdkSha256": rc12.SDK_SHA256,
        "skillVersion": rc12.SKILL_VERSION, "skillSha256": rc12.SKILL_SHA256,
        "gatewayStarted": False, "activationAuthorized": False}}


@pytest.mark.parametrize("change", [{"candidateCommit": rc11.PUBLIC_PIN["commit"]},
    {"publicImage": rc11.PUBLIC_PIN["image"]}, {"candidateLayers": 33},
    {"candidateLayers": True}, {"activationAuthorized": True}, {"gatewayStarted": True},
    {"sdkSha256": "a" * 64}, {"skillVersion": "0.1.2"}])
def test_prepared_proof_rejects_stale_or_invalid_binding(change):
    row = prepared()
    rc12.verify_prepared_packages(row)
    with pytest.raises(Denied):
        rc11.verify_prepared_packages(row)
    row["packageQualification"].update(change)
    with pytest.raises(Denied):
        rc12.verify_prepared_packages(row)


def test_rc12_restore_uses_exact_rc11_fallback(monkeypatch):
    from tools.staging_automation import rc10_packages
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc10_packages, "_rehearse_restored_tenants", probe)
    backend, candidate, preview = object(), prepared()["candidateImage"], {}
    rc12.rehearse_restored_tenants(backend, candidate, rc12.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, candidate, rc12.BASELINE_IMAGE, preview,
        expected_fallback=rc12.BASELINE_IMAGE, fallback_version="0.1.4", run=None)


def test_restore_proof_rejects_rc10_fallback():
    row = prepared()
    row["preview"] = {"backupReceiptSha256": "b" * 64}
    row["restoreStartupRehearsal"] = {
        "state": "DUAL_TENANT_SKILL_RESTORE_PASS",
        "candidateImage": row["candidateImage"], "fallbackImage": rc12.BASELINE_IMAGE,
        "backupReceiptSha256": "b" * 64, "tenantCount": 2,
        "candidateVersion": "0.1.4", "fallbackVersion": "0.1.4",
        "gatewayStarted": False, "schedulerStarted": False}
    rc12.verify_restore_rehearsal(row)
    row["restoreStartupRehearsal"]["fallbackImage"] = rc11.BASELINE_IMAGE
    with pytest.raises(Denied):
        rc12.verify_restore_rehearsal(row)
