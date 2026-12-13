"""RC32 installer preflight must agree with runtime receipts, no VPS access."""
from copy import deepcopy
import pytest

from tools import enroll_staging_rc32 as enrollment
from tools.staging_automation import rc32_packages as rc
from tools.staging_automation import rc32_restore as restore
from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.pilot_activation import preparation_state
from tools.staging_automation.policy import Denied
from test_staging_rc32_transition import terminal


def prepared_pair():
    return {
        "state": "PILOT_ACTIVATION_PREPARED", "candidateCommit": rc.CANDIDATE_COMMIT,
        "candidateImage": rc.CANDIDATE_IMAGE, "fallbackImage": rc.BASELINE_IMAGE,
        "containerRollbackRehearsal": "PASS", "activationAuthorized": False, "gatewayStarted": False,
        "preview": {"state": "PILOT_PREVIEW_VERIFIED", "verifiedAt": 100, "backupReceiptSha256": "f" * 64},
        "ciRuns": ["49110860052","49110649073","49110649089","49092273912","49091599610","49091599612"],
        "diagnosticContractVerified": True,
        "packageQualification": rc.pair_receipt(),
        "restoreStartupRehearsal": restore.restore_receipt("f"*64),
    }


def test_exact_pair_installer_runtime_and_expiry():
    p = prepared_pair()
    old = terminal()[2]["tenantPilotActivationPrepared"]
    enrollment.verify_rc32_preflight(p, old)
    rc.verify_prepared_packages(p)
    restore.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC32_PIN, 101) == "FRESH"
    assert preparation_state(p, gen.RC32_PIN, 3701) == "EXPIRED"


@pytest.mark.parametrize("section,field,value", [
    ("packageQualification", "sdkVersion", "0.3.2"),
    ("packageQualification", "sdkSha256", "a" * 64),
    ("packageQualification", "fallbackSdkVersion", "0.3.2"),
    ("packageQualification", "fallbackSdkSha256", "a" * 64),
    ("packageQualification", "skillSha256", "a" * 64),
    ("packageQualification", "fallbackSkillSha256", "a" * 64),
    ("packageQualification", "candidateVersion", "0.1.7"),
    ("packageQualification", "progressionVersion", "0.2.0"),
    ("packageQualification", "progressionPublicPayloadPreserved", False),
    ("packageQualification", "progressionFallbackPayloadPreserved", False),
    ("packageQualification", "unrelatedSkillPayloadsPreserved", False),
    ("restoreStartupRehearsal", "eventStatePreserved", 1),
    ("packageQualification", "progressionSha256", "a" * 64),
    ("packageQualification", "expectedSkillInventoryDeltaVerified", 1),
    ("restoreStartupRehearsal", "progressionStatePreserved", 1),
    ("restoreStartupRehearsal", "candidateProgressionVersion", "0.2.0"),
    ("packageQualification", "activationAuthorized", True),
    ("restoreStartupRehearsal", "fallbackVersion", "0.1.6"),
    ("restoreStartupRehearsal", "candidateVersion", "0.1.7"),
    ("restoreStartupRehearsal", "tenantCount", 1),
    ("restoreStartupRehearsal", "backupReceiptSha256", "a" * 64),
])
def test_invalid_receipt_rejected_both_places(section, field, value):
    p = deepcopy(prepared_pair())
    p[section][field] = value
    old = terminal()[2]["tenantPilotActivationPrepared"]
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc32_preflight(p, old)
    with pytest.raises(Denied):
        rc.verify_prepared_packages(p)
        restore.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC32_PIN, 101) == "REJECTED"


@pytest.mark.parametrize("key,value", [
    ("ciRuns", ["48831011560", "48823064105"]),
    ("diagnosticContractVerified", False),
])
def test_missing_ci_or_diagnostics_denies_enrollment(key, value):
    p = prepared_pair()
    p[key] = value
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc32_preflight(p, terminal()[2]["tenantPilotActivationPrepared"])


def test_source_and_image_archive_hashes_are_not_interchangeable():
    assert gen.RC32_PIN["archiveSha256"] == "fa09021420f65d0210ccfb5e99dd4689cd26ff1330ab9af7869a12a038da60f0"
    assert gen.RC32_PIN["archiveSha256"] != "c595ccef1387de0167f9cb440c9e27810a4ddb6b63844c42e04949f69ba8ceb0"
