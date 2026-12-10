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
    # Until dispatch is completed, new documents must not pass runtime admission.
    with pytest.raises(Denied):
        gen.validate_generation(policy)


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
