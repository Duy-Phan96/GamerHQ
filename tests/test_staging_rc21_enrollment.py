"""RC21 installer and runtime must agree on immutable preflight receipts."""
from copy import deepcopy

import pytest

from tools import enroll_staging_rc21 as enrollment
from tools.staging_automation import rc21_packages as rc
from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.pilot_activation import preparation_state
from tools.staging_automation.policy import Denied
from test_staging_rc21_transition import terminal


def prepared_pair():
    return {
        "state": "PILOT_ACTIVATION_PREPARED", "candidateCommit": rc.CANDIDATE_COMMIT,
        "candidateImage": rc.CANDIDATE_IMAGE, "fallbackImage": rc.BASELINE_IMAGE,
        "containerRollbackRehearsal": "PASS", "activationAuthorized": False, "gatewayStarted": False,
        "preview": {"state": "PILOT_PREVIEW_VERIFIED", "verifiedAt": 100, "backupReceiptSha256": "b" * 64},
        "packageQualification": {
            "state": "RC21_PAIR_VERIFIED", "candidateImage": rc.CANDIDATE_IMAGE,
            "fallbackImage": rc.BASELINE_IMAGE, "candidateCommit": rc.CANDIDATE_COMMIT,
            "candidateLayers": 21, "sdkVersion": "0.3.3", "sdkSha256": rc.SDK_SHA256,
            "fallbackSdkVersion": "0.3.2", "fallbackSdkSha256": rc.FALLBACK_SDK_SHA256,
            "candidateVersion": "0.1.7", "fallbackVersion": "0.1.6",
            "skillSha256": rc.SKILL_SHA256, "fallbackSkillSha256": rc.FALLBACK_SKILL_SHA256,
            "gatewayStarted": False, "activationAuthorized": False},
        "restoreStartupRehearsal": {
            "state": "DUAL_TENANT_SKILL_RESTORE_PASS", "candidateImage": rc.CANDIDATE_IMAGE,
            "fallbackImage": rc.BASELINE_IMAGE, "backupReceiptSha256": "b" * 64,
            "tenantCount": 2, "candidateVersion": "0.1.7", "fallbackVersion": "0.1.6",
            "gatewayStarted": False, "schedulerStarted": False},
    }


def test_exact_pair_installer_runtime_and_expiry():
    p = prepared_pair()
    old = terminal()[2]["tenantPilotActivationPrepared"]
    enrollment.verify_rc21_preflight(p, old)
    rc.verify_prepared_packages(p)
    rc.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC21_PIN, 101) == "FRESH"
    assert preparation_state(p, gen.RC21_PIN, 3701) == "EXPIRED"


@pytest.mark.parametrize("section,field,value", [
    ("packageQualification", "sdkVersion", "0.3.2"),
    ("packageQualification", "sdkSha256", "a" * 64),
    ("packageQualification", "fallbackSdkVersion", "0.3.3"),
    ("packageQualification", "fallbackSdkSha256", "a" * 64),
    ("packageQualification", "skillSha256", "a" * 64),
    ("packageQualification", "fallbackSkillSha256", "a" * 64),
    ("packageQualification", "candidateVersion", "0.1.6"),
    ("packageQualification", "activationAuthorized", True),
    ("restoreStartupRehearsal", "fallbackVersion", "0.1.7"),
    ("restoreStartupRehearsal", "candidateVersion", "0.1.6"),
    ("restoreStartupRehearsal", "tenantCount", 1),
    ("restoreStartupRehearsal", "backupReceiptSha256", "a" * 64),
])
def test_invalid_receipt_rejected_both_places(section, field, value):
    p = deepcopy(prepared_pair())
    p[section][field] = value
    old = terminal()[2]["tenantPilotActivationPrepared"]
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc21_preflight(p, old)
    with pytest.raises(Denied):
        rc.verify_prepared_packages(p)
        rc.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC21_PIN, 101) == "REJECTED"


def test_source_and_image_archive_hashes_are_not_interchangeable():
    assert gen.RC21_PIN["archiveSha256"] == "ad6720d06aead0da9c25660f69f2ee57b1179ffff462bcbb8895346071293e1d"
    assert gen.RC21_PIN["archiveSha256"] != "e2e9ebe94f934d7c285bec00177f480bd9da0770b7e0279a2be91b2ea67745b2"
