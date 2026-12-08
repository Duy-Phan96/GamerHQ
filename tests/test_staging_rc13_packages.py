"""RC13-specific immutable pin and fallback isolation regressions."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc13_packages as rc13, rc12_packages as rc12
from tools.staging_automation.policy import Denied


def test_rc13_and_rc12_pins_do_not_alias():
    rc13.check_pin(rc13.PUBLIC_PIN)
    assert rc13.BASELINE_COMMIT == rc12.PUBLIC_PIN["commit"]
    assert rc13.BASELINE_IMAGE != rc12.BASELINE_IMAGE
    for pin in (rc12.PUBLIC_PIN, {**rc13.PUBLIC_PIN, "configSha256": "a" * 64},
                {**rc13.PUBLIC_PIN, "archiveSha256": "b" * 64}):
        with pytest.raises(Denied):
            rc13.check_pin(pin)


@pytest.mark.parametrize("env", ["production", "test"])
def test_no_package_or_intake_outside_staging(env):
    backend = SimpleNamespace(profile={"environment": env}, inspect=MagicMock(), run=MagicMock())
    with pytest.raises(Denied):
        rc13.stage_shallow_packages(backend, rc13.PUBLIC_PIN)
    with pytest.raises(Denied):
        rc13.import_public_image(backend, rc13.PUBLIC_PIN)
    backend.inspect.assert_not_called()
    backend.run.assert_not_called()


def test_rc11_baseline_rejected_before_loading():
    backend = SimpleNamespace(profile={"environment": "staging"},
        inspect=MagicMock(return_value={"Image": rc12.BASELINE_IMAGE}), run=MagicMock())
    with pytest.raises(Denied):
        rc13.stage_shallow_packages(backend, rc13.PUBLIC_PIN)
    backend.run.assert_not_called()


def prepared():
    candidate = "sha256:" + "f" * 64
    pin = rc13.PUBLIC_PIN
    return {"candidateImage": candidate, "packageQualification": {
        "state": "SHALLOW_PACKAGES_OFFLINE_VERIFIED", "candidateImage": candidate,
        "candidateCommit": pin["commit"], "publicImage": pin["image"],
        "publicLayers": pin["layerCount"], "candidateLayers": pin["layerCount"] + 3,
        "sdkVersion": rc13.SDK_VERSION, "sdkSha256": rc13.SDK_SHA256,
        "skillVersion": rc13.SKILL_VERSION, "skillSha256": rc13.SKILL_SHA256,
        "gatewayStarted": False, "activationAuthorized": False}}


@pytest.mark.parametrize("change", [{"candidateCommit": rc12.PUBLIC_PIN["commit"]},
    {"publicImage": rc12.PUBLIC_PIN["image"]}, {"candidateLayers": 33},
    {"candidateLayers": True}, {"activationAuthorized": True}, {"gatewayStarted": True},
    {"sdkSha256": "a" * 64}, {"skillVersion": "0.1.2"}])
def test_prepared_proof_rejects_stale_or_invalid_binding(change):
    row = prepared()
    rc13.verify_prepared_packages(row)
    with pytest.raises(Denied):
        rc12.verify_prepared_packages(row)
    row["packageQualification"].update(change)
    with pytest.raises(Denied):
        rc13.verify_prepared_packages(row)


def test_rc13_restore_uses_exact_rc12_fallback(monkeypatch):
    from tools.staging_automation import rc10_packages
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc10_packages, "_rehearse_restored_tenants", probe)
    backend, candidate, preview = object(), prepared()["candidateImage"], {}
    rc13.rehearse_restored_tenants(backend, candidate, rc13.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, candidate, rc13.BASELINE_IMAGE, preview,
        expected_fallback=rc13.BASELINE_IMAGE, fallback_version="0.1.4", run=None)


def test_restore_proof_rejects_rc11_fallback():
    row = prepared()
    row["preview"] = {"backupReceiptSha256": "b" * 64}
    row["restoreStartupRehearsal"] = {
        "state": "DUAL_TENANT_SKILL_RESTORE_PASS",
        "candidateImage": row["candidateImage"], "fallbackImage": rc13.BASELINE_IMAGE,
        "backupReceiptSha256": "b" * 64, "tenantCount": 2,
        "candidateVersion": "0.1.4", "fallbackVersion": "0.1.4",
        "gatewayStarted": False, "schedulerStarted": False}
    rc13.verify_restore_rehearsal(row)
    row["restoreStartupRehearsal"]["fallbackImage"] = rc12.BASELINE_IMAGE
    with pytest.raises(Denied):
        rc13.verify_restore_rehearsal(row)
