"""RC30 installer preflight must agree with runtime receipts, no VPS access."""
from copy import deepcopy
import pytest

from tools import enroll_staging_rc30 as enrollment
from tools.staging_automation import rc30_packages as rc
from tools.staging_automation import rc30_restore as restore
from tools.staging_automation import pilot_generation as gen
from tools.staging_automation.pilot_activation import preparation_state
from tools.staging_automation.policy import Denied
from test_staging_rc30_transition import terminal


def prepared_pair():
    return {
        "state": "PILOT_ACTIVATION_PREPARED", "candidateCommit": rc.CANDIDATE_COMMIT,
        "candidateImage": rc.CANDIDATE_IMAGE, "fallbackImage": rc.BASELINE_IMAGE,
        "containerRollbackRehearsal": "PASS", "activationAuthorized": False, "gatewayStarted": False,
        "preview": {"state": "PILOT_PREVIEW_VERIFIED", "verifiedAt": 100, "backupReceiptSha256": "f" * 64},
        "ciRuns": ["49045391620","49044450599","49044450618","49033048537","49032288749","49032288711"],
        "diagnosticContractVerified": True,
        "packageQualification": rc.pair_receipt(),
        "restoreStartupRehearsal": restore.restore_receipt("f"*64),
    }


def test_exact_pair_installer_runtime_and_expiry():
    p = prepared_pair()
    old = terminal()[2]["tenantPilotActivationPrepared"]
    enrollment.verify_rc30_preflight(p, old)
    rc.verify_prepared_packages(p)
    restore.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC30_PIN, 101) == "FRESH"
    assert preparation_state(p, gen.RC30_PIN, 3701) == "EXPIRED"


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
    ("packageQualification", "expectedSkillInventoryUnchanged", 1),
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
        enrollment.verify_rc30_preflight(p, old)
    with pytest.raises(Denied):
        rc.verify_prepared_packages(p)
        restore.verify_restore_rehearsal(p)
    assert preparation_state(p, gen.RC30_PIN, 101) == "REJECTED"


@pytest.mark.parametrize("key,value", [
    ("ciRuns", ["48831011560", "48823064105"]),
    ("diagnosticContractVerified", False),
])
def test_missing_ci_or_diagnostics_denies_enrollment(key, value):
    p = prepared_pair()
    p[key] = value
    with pytest.raises(ValueError, match="OFFLINE_PROBE_FAILED"):
        enrollment.verify_rc30_preflight(p, terminal()[2]["tenantPilotActivationPrepared"])


def test_source_and_image_archive_hashes_are_not_interchangeable():
    assert gen.RC30_PIN["archiveSha256"] == "a354f65d6062ba0174c2e92c363fa526beeaadda4780fa3eed551c355384f9c4"
    assert gen.RC30_PIN["archiveSha256"] != "5467b640c8b6ac70f8ee6e69965361ff027223b70a718b9158fcbe4a68d7c1cb"
