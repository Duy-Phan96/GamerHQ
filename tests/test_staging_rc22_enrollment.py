"""RC22 installer preflight must agree with runtime receipts, no VPS access."""
from copy import deepcopy
import pytest

from tools import enroll_staging_rc22 as enrollment
from tools.staging_automation import rc22_packages as rc
from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.pilot_activation import preparation_state
from tools.staging_automation.policy import Denied
from test_staging_rc22_transition import terminal


def prepared_pair():
    return {
        "state": "PILOT_ACTIVATION_PREPARED", "candidateCommit": rc.CANDIDATE_COMMIT,
        "candidateImage": rc.CANDIDATE_IMAGE, "fallbackImage": rc.BASELINE_IMAGE,
        "containerRollbackRehearsal": "PASS", "activationAuthorized": False, "gatewayStarted": False,
        "preview": {"state": "PILOT_PREVIEW_VERIFIED", "verifiedAt": 100, "backupReceiptSha256": "f" * 64},
        "ciRuns": ["48770050637","48767601169","48636793624","48636071496"],
        "diagnosticContractVerified": True,
        "packageQualification": {
            "state": "RC22_PAIR_VERIFIED", "candidateImage": rc.CANDIDATE_IMAGE,
            "fallbackImage": rc.BASELINE_IMAGE, "candidateCommit": rc.CANDIDATE_COMMIT,
            "candidateLayers": 21, "sdkVersion": "0.3.3", "sdkSha256": rc.SDK_SHA256,
            "fallbackSdkVersion": "0.3.3", "fallbackSdkSha256": rc.FALLBACK_SDK_SHA256,
            "candidateVersion": "0.1.7", "fallbackVersion": "0.1.7",
            "skillSha256": rc.SKILL_SHA256, "fallbackSkillSha256": rc.FALLBACK_SKILL_SHA256,
            "progressionVersion": "0.2.0", "progressionPayloadUnchanged": True,
            "gatewayStarted": False, "activationAuthorized": False},
        "restoreStartupRehearsal": {
            "state": "DUAL_TENANT_SKILL_RESTORE_PASS", "candidateImage": rc.CANDIDATE_IMAGE,
            "fallbackImage": rc.BASELINE_IMAGE, "backupReceiptSha256": "f" * 64,
            "tenantCount": 2, "candidateVersion": "0.1.7", "fallbackVersion": "0.1.7",
            "gatewayStarted": False, "schedulerStarted": False},
    }


def test_exact_pair_installer_runtime_and_expiry():
    p = prepared_pair()
    old = terminal()[2]["tenantPilotActivationPrepared"]
    enrollment.verify_rc22_preflight(p, old)
    rc.verify_prepared_packages(p)
    rc.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC22_PIN, 101) == "FRESH"
    assert preparation_state(p, gen.RC22_PIN, 3701) == "EXPIRED"


@pytest.mark.parametrize("section,field,value", [
    ("packageQualification", "sdkVersion", "0.3.2"),
    ("packageQualification", "sdkSha256", "a" * 64),
    ("packageQualification", "fallbackSdkVersion", "0.3.2"),
    ("packageQualification", "fallbackSdkSha256", "a" * 64),
    ("packageQualification", "skillSha256", "a" * 64),
    ("packageQualification", "fallbackSkillSha256", "a" * 64),
    ("packageQualification", "candidateVersion", "0.1.8"),
    ("packageQualification", "progressionVersion", "0.3.0"),
    ("packageQualification", "progressionPayloadUnchanged", False),
    ("packageQualification", "activationAuthorized", True),
    ("restoreStartupRehearsal", "fallbackVersion", "0.1.6"),
    ("restoreStartupRehearsal", "candidateVersion", "0.1.8"),
    ("restoreStartupRehearsal", "tenantCount", 1),
    ("restoreStartupRehearsal", "backupReceiptSha256", "a" * 64),
])
def test_invalid_receipt_rejected_both_places(section, field, value):
    p = deepcopy(prepared_pair())
    p[section][field] = value
    old = terminal()[2]["tenantPilotActivationPrepared"]
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc22_preflight(p, old)
    with pytest.raises(Denied):
        rc.verify_prepared_packages(p)
        rc.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC22_PIN, 101) == "REJECTED"


@pytest.mark.parametrize("key,value", [
    ("ciRuns", ["48770050637", "48767601169"]),
    ("diagnosticContractVerified", False),
])
def test_missing_ci_or_diagnostics_denies_enrollment(key, value):
    p = prepared_pair()
    p[key] = value
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc22_preflight(p, terminal()[2]["tenantPilotActivationPrepared"])


def test_source_and_image_archive_hashes_are_not_interchangeable():
    assert gen.RC22_PIN["archiveSha256"] == "3b3348ba2c9dfa3718caa708019ae1740680d464f9aab63df7284c49b77aa88c"
    assert gen.RC22_PIN["archiveSha256"] != "547492979815a877bd756c3b81bbab36268f73de4e49525070a5f19aced05bd0"
