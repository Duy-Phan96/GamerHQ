"""Proposed RC21 transition preserves verified RC20 evidence and replay state."""
from copy import deepcopy

import pytest

from tools.staging_automation import pilot_generation as gen
from tools.staging_automation import rc20_packages as rc20
from tools.staging_automation.policy import Denied
from tools.staging_automation.pilot_cutover import digest
from test_staging_rc20_enrollment import terminal as rc20_terminal, upgrade as rc20_upgrade, prepared_pair


def terminal():
    policy, profile, state = rc20_upgrade(rc20_terminal())
    prepared = prepared_pair()
    prepared.update(generation=gen.RC20_GENERATION["id"], fallbackRollbackRehearsal="PASS")
    state.update(approvedImage=rc20.CANDIDATE_IMAGE, tenantPilotActivationPrepared=prepared,
                 usedTokens={"previous": 123}, challenge={"old": True})
    journal = {"phase": "PILOT_ACTIVE", "activationRun": "48597544776",
               "candidateMayHaveStarted": True, "baselineContainer": "d" * 64, "checkpoint": {},
               "binding": {"preparedSha256": digest(prepared), "generation": gen.RC20_GENERATION["id"],
                           "baselineImage": rc20.BASELINE_IMAGE, "fallbackImage": rc20.BASELINE_IMAGE,
                           "candidateImage": rc20.CANDIDATE_IMAGE}}
    return policy, profile, state, journal


def upgrade(packet):
    return gen.rc21_upgrade_documents(*packet, source="1" * 40,
        preparation_digest="b" * 64, cutover_digest="c" * 64)


def test_proposed_transition_preserves_previous_documents_and_replay():
    packet = terminal()
    before = deepcopy(packet)
    policy, profile, state = upgrade(packet)
    assert packet == before
    assert policy["tenantPilotGeneration"] == gen.RC21_GENERATION
    assert policy["tenantPilotCutover"]["fallback"] == gen.RC20_PIN
    assert policy["tenantPilotActivation"]["commit"] == gen.RC21_PIN["commit"]
    assert policy["tenantPilotActivation"]["workflowSha256"] == "b" * 64
    assert profile["baseImage"] == state["approvedImage"] == rc20.CANDIDATE_IMAGE
    assert profile["releaseFile"] == before[1]["releaseFile"]
    assert state["usedTokens"] == before[2]["usedTokens"]
    assert "challenge" not in state and "tenantPilotActivationPrepared" not in state
    gen.validate_generation(policy)
    assert gen.is_rc21_upgrade(policy)
    assert not gen.is_rc20_upgrade(policy)


@pytest.mark.parametrize("index,key,value", [
    (2, "approvedImage", rc20.BASELINE_IMAGE),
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
    ("packageQualification", "sdkVersion", "0.3.3"),
    ("packageQualification", "skillSha256", "a" * 64),
    ("packageQualification", "fallbackSkillSha256", "a" * 64),
    ("packageQualification", "candidateVersion", "0.1.7"),
    ("restoreStartupRehearsal", "candidateVersion", "0.1.7"),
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
def test_reject_moving_rc21_pins(key):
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
def test_rc21_cutover_denies_possible_start(phase, flag, image, running):
    from unittest.mock import Mock
    from tools.staging_automation.pilot_cutover import PilotCutover
    from tools.staging_automation import rc21_packages as rc
    tx = object.__new__(PilotCutover)
    tx.rc21_upgrade = tx.active_upgrade = True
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


def test_rc21_journal_is_distinct(tmp_path):
    from tools.staging_automation.pilot_cutover import journal_path
    prior = tmp_path / "tenant-pilot-cutover-rc20-v19.json"
    prior.write_bytes(b"old journal")
    assert journal_path({"workRoot": tmp_path, "pilotGeneration": gen.RC21_GENERATION["id"]}).name == "tenant-pilot-cutover-rc21-v20.json"
    assert prior.read_bytes() == b"old journal"
