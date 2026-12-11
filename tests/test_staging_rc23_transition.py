"""Proposed RC23 transition preserves verified RC21 evidence and replay state."""
from copy import deepcopy

import pytest

from tools.staging_automation import pilot_generation as gen
from tools.staging_automation import rc22_packages as rc22
from tools.staging_automation.policy import Denied
from tools.staging_automation.pilot_cutover import digest
from test_staging_rc22_transition import terminal as rc22_terminal, upgrade as rc22_upgrade
from tools.staging_automation import rc22_packages as old_rc


def terminal():
    policy, profile, state = rc22_upgrade(rc22_terminal())
    receipt = "f" * 64
    prepared = {"candidateCommit": old_rc.CANDIDATE_COMMIT,
                "candidateImage": old_rc.CANDIDATE_IMAGE, "fallbackImage": old_rc.BASELINE_IMAGE,
                "state": "PILOT_ACTIVATION_PREPARED", "activationAuthorized": False,
                "gatewayStarted": False, "containerRollbackRehearsal": "PASS",
                "preview": {"backupReceiptSha256": receipt},
                "packageQualification": {"state": "RC22_PAIR_VERIFIED", "candidateImage": old_rc.CANDIDATE_IMAGE,
                    "candidateCommit": old_rc.CANDIDATE_COMMIT, "fallbackImage": old_rc.BASELINE_IMAGE,
                    "candidateLayers": 21, "sdkVersion": old_rc.SDK_VERSION, "sdkSha256": old_rc.SDK_SHA256,
                    "fallbackSdkVersion": old_rc.FALLBACK_SDK_VERSION, "fallbackSdkSha256": old_rc.FALLBACK_SDK_SHA256,
                    "candidateVersion": old_rc.SKILL_VERSION, "fallbackVersion": old_rc.FALLBACK_VERSION,
                    "skillSha256": old_rc.SKILL_SHA256, "fallbackSkillSha256": old_rc.FALLBACK_SKILL_SHA256,
                    "progressionVersion": "0.2.0", "progressionPayloadUnchanged": True,
                    "gatewayStarted": False, "activationAuthorized": False},
                "restoreStartupRehearsal": {"state": "DUAL_TENANT_SKILL_RESTORE_PASS",
                    "candidateImage": old_rc.CANDIDATE_IMAGE, "fallbackImage": old_rc.BASELINE_IMAGE,
                    "backupReceiptSha256": receipt, "tenantCount": 2, "candidateVersion": old_rc.SKILL_VERSION,
                    "fallbackVersion": old_rc.FALLBACK_VERSION, "gatewayStarted": False, "schedulerStarted": False}}
    prepared.update(generation=gen.RC22_GENERATION["id"], fallbackRollbackRehearsal="PASS")
    state.update(approvedImage=rc22.CANDIDATE_IMAGE, tenantPilotActivationPrepared=prepared,
                 usedTokens={"previous": 123}, challenge={"old": True})
    journal = {"phase": "PILOT_ACTIVE", "activationRun": "48779594955",
               "candidateMayHaveStarted": True, "baselineContainer": "d" * 64, "checkpoint": {},
               "binding": {"preparedSha256": digest(prepared), "generation": gen.RC22_GENERATION["id"],
                           "baselineImage": rc22.BASELINE_IMAGE, "fallbackImage": rc22.BASELINE_IMAGE,
                           "candidateImage": rc22.CANDIDATE_IMAGE}}
    return policy, profile, state, journal


def upgrade(packet):
    return gen.rc23_upgrade_documents(*packet, source="1" * 40,
        preparation_digest="b" * 64, cutover_digest="c" * 64)


def test_proposed_transition_preserves_previous_documents_and_replay():
    packet = terminal()
    before = deepcopy(packet)
    policy, profile, state = upgrade(packet)
    assert packet == before
    assert policy["tenantPilotGeneration"] == gen.RC23_GENERATION
    assert policy["tenantPilotCutover"]["fallback"] == gen.RC22_PIN
    assert policy["tenantPilotActivation"]["commit"] == gen.RC23_PIN["commit"]
    assert policy["tenantPilotActivation"]["workflowSha256"] == "b" * 64
    assert profile["baseImage"] == state["approvedImage"] == rc22.CANDIDATE_IMAGE
    assert profile["releaseFile"] == before[1]["releaseFile"]
    assert state["usedTokens"] == before[2]["usedTokens"]
    assert "challenge" not in state and "tenantPilotActivationPrepared" not in state
    gen.validate_generation(policy)
    assert gen.is_rc23_upgrade(policy)
    assert not gen.is_rc22_upgrade(policy)


@pytest.mark.parametrize("index,key,value", [
    (2, "approvedImage", rc22.BASELINE_IMAGE),
    (2, "recoveryRequired", True),
    (2, "enabled", False),
    (3, "phase", "PILOT_ROLLED_BACK"),
    (3, "binding", {}),
    (3, "activationRun", "48550679978"),
    (3, "candidateMayHaveStarted", False),
    (3, "checkpoint", None),
])
def test_incomplete_predecessor_denied(index, key, value):
    packet = terminal()
    packet[index][key] = value
    with pytest.raises(Denied):
        upgrade(packet)


@pytest.mark.parametrize("key,field,value", [
    ("packageQualification", "sdkVersion", "0.3.2"),
    ("packageQualification", "skillSha256", "a" * 64),
    ("packageQualification", "fallbackSkillSha256", "a" * 64),
    ("packageQualification", "candidateVersion", "0.1.6"),
    ("restoreStartupRehearsal", "candidateVersion", "0.1.6"),
    ("restoreStartupRehearsal", "tenantCount", 1),
])
def test_tampered_old_receipt_denied_even_with_matching_digest(key, field, value):
    packet = terminal()
    prepared = packet[2]["tenantPilotActivationPrepared"]
    prepared[key][field] = value
    packet[3]["binding"]["preparedSha256"] = digest(prepared)
    with pytest.raises(Denied):
        upgrade(packet)


@pytest.mark.parametrize("key", ["tenantPilotActivation", "tenantPilotCutover"])
def test_reject_moving_rc23_pins(key):
    policy, _, _ = upgrade(terminal())
    target = policy[key] if key == "tenantPilotActivation" else policy[key]["fallback"]
    target["commit"] = "e" * 40
    with pytest.raises(Denied):
        gen.validate_generation(policy)


@pytest.mark.parametrize("phase,flag,image,running", [
    ("STARTING", True, "candidate", True), ("VERIFYING", True, "candidate", False),
    ("ROLLING_BACK", True, "baseline", True), ("ROLLING_BACK", None, "baseline", False),
    ("CHECKPOINTED", False, "candidate", True),
])
def test_rc23_cutover_denies_possible_start(phase, flag, image, running):
    from unittest.mock import Mock
    from tools.staging_automation.pilot_cutover import PilotCutover
    from tools.staging_automation import rc23_packages as rc
    tx = object.__new__(PilotCutover)
    tx.rc23_upgrade = tx.active_upgrade = True
    tx.baseline = tx.fallback = rc.BASELINE_IMAGE
    tx.candidate = rc.CANDIDATE_IMAGE
    tx.inspect = lambda: {"Image": getattr(tx, image), "State": {"Running": running}}
    tx.compose = Mock()
    tx.save = Mock()
    tx.attest = Mock(side_effect=AssertionError("must not start fallback"))
    tx.prove_rollback_compatibility = Mock(side_effect=AssertionError("must not downgrade"))
    record = {"phase": phase, "candidateMayHaveStarted": flag, "checkpoint": {}}
    with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
        tx.rollback(record)
    if running:
        tx.compose.assert_called_once_with("stop", "--timeout", "30")
    else:
        tx.compose.assert_not_called()
    tx.attest.assert_not_called()
    tx.prove_rollback_compatibility.assert_not_called()


def test_rc23_journal_is_distinct(tmp_path):
    from tools.staging_automation.pilot_cutover import journal_path
    prior = tmp_path / "tenant-pilot-cutover-rc22-v21.json"
    prior.write_bytes(b"old journal")
    assert journal_path({"workRoot": tmp_path, "pilotGeneration": gen.RC23_GENERATION["id"]}).name == "tenant-pilot-cutover-rc23-v22.json"
    assert prior.read_bytes() == b"old journal"
