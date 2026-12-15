"""Read-only recovery authority composition on artificial local journals (#528).

No live host, actual credentials, recovery execution or operational adapter.
"""
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.staging_automation.bridge import execute
from tools.staging_automation.pilot_cutover import PilotCutover, digest
from tools.staging_automation.policy import Denied
from tools.staging_tenant_rehearsal import startup_override


@pytest.fixture
def recovery_case(tmp_path):
    profile = {
        "environment": "staging", "stagingGuildId": "1", "stagingBotId": "90",
        "productionGuildId": "3", "productionBotId": "99",
        "service": "gamerhq-staging", "database": str(tmp_path / "primary.sqlite"),
        "workRoot": str(tmp_path),
    }
    policy = {
        "tenantPilot": {"applicationId": "90", "guildIds": ["1", "2"]},
        "tenantPilotCutover": {},
        "controllerCommit": "a" * 40, "legacyWorkerCommit": "b" * 40,
        "publicKeySha256": "c" * 64, "limits": {}, "repositoryId": "123",
    }
    baseline, candidate, fallback = ("sha256:" + char * 64 for char in "def")
    bound = {**profile, "tenantPilot": policy["tenantPilot"]}
    prepared = {
        "candidateImage": candidate, "fallbackImage": fallback,
        "startupOverrideSha256": digest(startup_override(bound, policy, candidate)),
        "fallbackStartupOverrideSha256": digest(
            startup_override(bound, policy, fallback, primary_only=True)
        ),
    }
    backend = SimpleNamespace(
        profile=profile, policy=policy, policy_integrity=Mock(),
        cutover_tenant_pilot=Mock(), update=Mock(),
    )
    transaction = PilotCutover(backend, prepared, baseline, "42")
    state = {
        "enabled": True, "bootstrapVerified": True, "recoveryRequired": True,
        "approvedImage": baseline, "tenantPilotActivationPrepared": prepared,
    }
    return transaction, backend, policy, state


@pytest.mark.skipif(os.name != "posix", reason="POSIX journal ownership checks")
@pytest.mark.parametrize("defect", ["none", "binding", "phase", "container"])
def test_status_is_not_authoritative_journal_validation(recovery_case, defect):
    transaction, backend, policy, state = recovery_case
    journal = {
        "binding": transaction.binding.copy(), "phase": "PILOT_ROLLED_BACK",
        "baselineContainer": "1" * 64, "activationRun": "42", "candidateMayHaveStarted": False,
        "checkpoint": {"backupBatch": "tenant-pilot-verified", "backupReceiptSha256": "f" * 64, "capturedAt": 1},
    }
    journal["checkpointSha256"] = digest(journal["checkpoint"])
    if defect == "binding":
        journal["binding"]["preparedSha256"] = "0" * 64
    elif defect == "phase":
        journal["phase"] = "UNRECOGNIZED"
    elif defect == "container":
        journal["baselineContainer"] = "unknown"
    transaction.path.write_text(json.dumps(journal), encoding="utf-8")
    transaction.path.chmod(0o600)
    original = transaction.path.read_bytes()
    save = Mock()
    observed = execute("status", None, policy, state, backend, save, now=1)
    assert observed["recoveryRequired"] is True
    assert observed["tenantPilotJournalStatus"]["phase"] == (
        "UNKNOWN" if defect == "phase" else "PILOT_ROLLED_BACK"
    )
    if defect == "none":
        assert transaction.load() == journal
    else:
        with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
            transaction.load()
    # Even a terminal status or a structurally valid journal cannot release
    # the existing hold, issue an unrelated mutation challenge or run effects.
    with pytest.raises(Denied, match="OPERATION_NOT_ALLOWED"):
        execute("challenge", {"operation": "update"}, policy, state, backend, save, now=2)
    assert state["recoveryRequired"] is True
    assert transaction.path.read_bytes() == original
    backend.policy_integrity.assert_not_called()
    backend.cutover_tenant_pilot.assert_not_called()
    backend.update.assert_not_called()


def test_missing_journal_does_not_clear_existing_hold_for_new_operation(recovery_case):
    transaction, backend, policy, state = recovery_case
    assert transaction.load() is None
    save = Mock()
    observed = execute("status", None, policy, state, backend, save, now=1)
    assert observed["tenantPilotCutoverJournal"] is False
    assert observed["recoveryRequired"] is True
    challenge = execute(
        "challenge", {"operation": "update"}, policy, state, backend, save, now=2
    )
    # A synthetic verifier response isolates admission; it is not an OIDC test.
    verifier = Mock(return_value={"jti": "synthetic", "exp": 60, "run_id": "43"})
    with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
        execute(
            "update", {"token": "synthetic", "challenge": challenge["challenge"]},
            policy, state, backend, save, verifier=verifier, now=3,
        )
    assert state["recoveryRequired"] is True
    assert not transaction.path.exists()
    assert "synthetic" in state["usedTokens"]
    verifier.assert_called_once()
    backend.policy_integrity.assert_not_called()
    backend.cutover_tenant_pilot.assert_not_called()
    backend.update.assert_not_called()


@pytest.mark.parametrize("defect", ["missing-marker", "true-marker", "bad-run", "missing-checkpoint",
                                    "changed-checkpoint", "wrong-phase", "duplicate-key"])
def test_phase_evidence_cannot_be_used_as_nonstart_proof(recovery_case, defect):
    transaction, backend, policy, state = recovery_case
    checkpoint = {"backupBatch": "tenant-pilot-verified", "backupReceiptSha256": "f" * 64, "capturedAt": 1}
    record = {"binding": transaction.binding, "baselineContainer": "1" * 64, "activationRun": "42",
              "candidateMayHaveStarted": False, "phase": "ROLLING_BACK",
              "checkpoint": checkpoint, "checkpointSha256": digest(checkpoint)}
    if defect == "missing-marker":
        record.pop("candidateMayHaveStarted")
    elif defect == "true-marker":
        record["candidateMayHaveStarted"] = True
    elif defect == "bad-run":
        record["activationRun"] = ""
    elif defect == "missing-checkpoint":
        record.pop("checkpoint")
    elif defect == "changed-checkpoint":
        record["checkpoint"] = {**checkpoint, "capturedAt": 2}
    elif defect == "wrong-phase":
        record["phase"] = "STARTING"
    raw = json.dumps(record)
    if defect == "duplicate-key":
        raw = raw[:-1] + ', "candidateMayHaveStarted": false}'
    transaction.path.write_text(raw)
    transaction.path.chmod(0o600)
    with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
        transaction.load()
    assert transaction.path.read_text() == raw


def test_candidate_start_marker_and_checkpoint_are_immutable(recovery_case):
    transaction, backend, policy, state = recovery_case
    initial = {"binding": transaction.binding, "baselineContainer": "1" * 64, "activationRun": "42",
               "candidateMayHaveStarted": False}
    record = transaction.save(initial, "STOPPING")
    checkpoint = {"backupBatch": "tenant-pilot-verified", "backupReceiptSha256": "f" * 64, "capturedAt": 1}
    record = transaction.save(record, "CHECKPOINTED", checkpoint=checkpoint)
    record = transaction.save(record, "STARTING", candidateMayHaveStarted=True)
    for phase, evidence in (
        ("ROLLING_BACK", {"candidateMayHaveStarted": False}),
        ("STARTING", {"candidateMayHaveStarted": False}),
        ("STARTING", {"activationRun": "43"}),
        ("STARTING", {"baselineContainer": "2" * 64}),
        ("STARTING", {"checkpoint": {**checkpoint, "capturedAt": 2}}),
    ):
        with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
            transaction.save(record, phase, **evidence)
        assert transaction.load() == record
