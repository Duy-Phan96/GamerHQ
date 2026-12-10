"""RC20 owner enrollment preserves terminal RC19 and checks exact pair proof."""
import copy

import pytest

from tools import enroll_staging_rc20 as enrollment
from tools.staging_automation import rc19_packages as rc19, rc20_packages as rc20
from tools.staging_automation import pilot_generation as generation
from tools.staging_automation.policy import Denied
from tools.staging_automation.pilot_cutover import digest, journal_path
from tools.staging_automation.pilot_activation import preparation_state
from test_staging_rc19_enrollment import terminal as rc19_terminal, upgrade as rc19_upgrade, prepared_pair as rc19_prepared


def terminal():
    policy, profile, state = rc19_upgrade(rc19_terminal())
    image = rc20.BASELINE_IMAGE
    fallback = rc19.BASELINE_IMAGE
    prepared = rc19_prepared()
    prepared['packageQualification']['candidateLayers'] = 21
    prepared.update(generation=generation.RC19_GENERATION['id'],
                    fallbackRollbackRehearsal='PASS')
    state.update(approvedImage=image, tenantPilotActivationPrepared=prepared,
                 usedTokens={'previous': 123}, challenge={'old': True})
    journal = {'phase': 'PILOT_ACTIVE', 'activationRun': '48550679978',
               'baselineContainer': 'd' * 64, 'checkpoint': {},
               'binding': {'preparedSha256': digest(prepared),
                           'generation': generation.RC19_GENERATION['id'],
                           'baselineImage': fallback, 'fallbackImage': fallback, 'candidateImage': image}}
    return policy, profile, state, journal


def upgrade(packet):
    return generation.rc20_upgrade_documents(*packet, source='1' * 40,
        preparation_digest='b' * 64, cutover_digest='c' * 64)


def pair_proof():
    return {'state': 'RC20_PAIR_VERIFIED', 'candidateImage': rc20.CANDIDATE_IMAGE,
            'fallbackImage': rc20.BASELINE_IMAGE, 'candidateCommit': rc20.CANDIDATE_COMMIT,
            'candidateLayers': 21, 'sdkVersion': rc20.SDK_VERSION, 'sdkSha256': rc20.SDK_SHA256,
            'candidateVersion': '0.1.6', 'fallbackVersion': '0.1.5',
            'skillSha256': rc20.SKILL_SHA256, 'fallbackSkillSha256': rc20.FALLBACK_SKILL_SHA256, 'gatewayStarted': False, 'activationAuthorized': False}


def prepared_pair():
    return {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': rc20.CANDIDATE_COMMIT,
        'candidateImage': rc20.CANDIDATE_IMAGE, 'fallbackImage': rc20.BASELINE_IMAGE,
        'containerRollbackRehearsal': 'PASS', 'activationAuthorized': False, 'gatewayStarted': False,
        'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': 100, 'backupReceiptSha256': 'b' * 64},
        'packageQualification': pair_proof(),
        'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
            'candidateImage': rc20.CANDIDATE_IMAGE, 'fallbackImage': rc20.BASELINE_IMAGE,
            'backupReceiptSha256': 'b' * 64, 'tenantCount': 2, 'candidateVersion': '0.1.6',
            'fallbackVersion': '0.1.5', 'gatewayStarted': False, 'schedulerStarted': False}}


def test_new_generation_preserves_history_and_replay_state(tmp_path):
    packet = terminal()
    before = copy.deepcopy(packet)
    policy, profile, state = upgrade(packet)
    assert packet == before
    assert generation.is_active_upgrade(policy) and generation.is_rc20_upgrade(policy)
    assert generation.strict_upgrade_preflight(policy)
    assert not generation.is_rc19_upgrade(policy)
    assert policy['tenantPilotActivation']['commit'] == rc20.CANDIDATE_COMMIT
    assert policy['tenantPilotCutover']['fallback'] == generation.RC19_PIN
    assert state['usedTokens'] == before[2]['usedTokens']
    assert 'challenge' not in state and 'tenantPilotActivationPrepared' not in state
    assert profile['baseImage'] == state['approvedImage'] == rc20.BASELINE_IMAGE
    assert profile['releaseFile'] == before[1]['releaseFile']
    effective = generation.effective_profile(profile, policy)
    effective['workRoot'] = tmp_path
    prior = tmp_path / 'tenant-pilot-cutover-rc19-v18.json'
    prior.write_bytes(b'old journal')
    assert journal_path(effective).name == 'tenant-pilot-cutover-rc20-v19.json'
    assert prior.read_bytes() == b'old journal'


@pytest.mark.parametrize(('index', 'key', 'value'), [
    (2, 'approvedImage', rc19.BASELINE_IMAGE), (2, 'recoveryRequired', True),
    (3, 'phase', 'PILOT_ROLLED_BACK'), (3, 'binding', {}), (3, 'activationRun', '47773859121'),
])
def test_reject_incomplete_or_wrong_predecessor(index, key, value):
    packet = terminal()
    packet[index][key] = value
    with pytest.raises(Denied):
        upgrade(packet)


@pytest.mark.parametrize('change', ['packageQualification', 'restoreStartupRehearsal'])
def test_reject_missing_prior_evidence_even_with_matching_digest(change):
    packet = terminal()
    prepared = packet[2]['tenantPilotActivationPrepared']
    del prepared[change]
    packet[3]['binding']['preparedSha256'] = digest(prepared)
    with pytest.raises(Denied):
        upgrade(packet)


def test_pure_enrollment_and_preparation_check_same_pair():
    prepared = prepared_pair()
    old = terminal()[2]['tenantPilotActivationPrepared']
    enrollment.verify_rc20_preflight(prepared, old)
    rc20.verify_prepared_packages(prepared)
    rc20.verify_restore_rehearsal(prepared)
    assert preparation_state(prepared, generation.RC20_PIN, 101) == 'FRESH'
    assert preparation_state(prepared, generation.RC20_PIN, 3701) == 'EXPIRED'
    for key, wrong in [('candidateImage', rc20.PUBLIC_IMAGE), ('fallbackVersion', '0.1.4'),
                       ('candidateVersion', '0.1.4'), ('activationAuthorized', True)]:
        invalid = copy.deepcopy(prepared)
        invalid['packageQualification'][key] = wrong
        with pytest.raises(ValueError, match='OFFLINE_PROBE_FAILED'):
            enrollment.verify_rc20_preflight(invalid, old)
        with pytest.raises(Denied):
            rc20.verify_prepared_packages(invalid)
        assert preparation_state(invalid, generation.RC20_PIN, 101) == 'REJECTED'


def test_reject_moving_candidate_and_fallback_pins():
    policy, _, _ = upgrade(terminal())
    for key in ('tenantPilotActivation', 'tenantPilotCutover'):
        modified = copy.deepcopy(policy)
        target = modified[key] if key == 'tenantPilotActivation' else modified[key]['fallback']
        target['commit'] = 'e' * 40
        with pytest.raises(Denied):
            generation.validate_generation(modified)


def test_source_delta_rejects_unreviewed_paths():
    def git(*args):
        if args[:2] == ('diff', '--no-renames'):
            return b'hosts/gamerhq/unreviewed.py\n'
        raise AssertionError(args)
    with pytest.raises(Denied):
        generation.verify_rc20_source_delta(git)


def test_rc20_exact_public_source_scope():
    # Real immutable source check when explicitly enabled in CI; never fetch
    # or consult live VPS in ordinary unit tests.
    import os
    import subprocess
    if os.environ.get('GAMERHQ_RC20_SOURCE_PROOF') != 'true':
        pytest.skip('Exact pinned Git proof is exercised in the controller job')
    def git(*args):
        return subprocess.check_output(['git', *args], timeout=30)
    generation.verify_rc20_source_delta(git)


@pytest.mark.parametrize('phase,flag,image,running', [
    ('STARTING', True, rc20.CANDIDATE_IMAGE, True),
    ('VERIFYING', True, rc20.CANDIDATE_IMAGE, False),
    ('ROLLING_BACK', True, rc20.BASELINE_IMAGE, True),
    ('ROLLING_BACK', None, rc20.BASELINE_IMAGE, False),
    ('CHECKPOINTED', False, rc20.CANDIDATE_IMAGE, True),
])
def test_rc20_cutover_holds_after_possible_start(phase, flag, image, running):
    from unittest.mock import Mock
    from tools.staging_automation.pilot_cutover import PilotCutover
    tx = object.__new__(PilotCutover)
    tx.rc20_upgrade = tx.active_upgrade = True
    tx.baseline = tx.fallback = rc20.BASELINE_IMAGE
    tx.candidate = rc20.CANDIDATE_IMAGE
    tx.inspect = lambda: {'Image': image, 'State': {'Running': running}}
    tx.compose = Mock()
    tx.save = Mock(side_effect=lambda record, phase, **kw: {**record, 'phase': phase, **kw})
    tx.attest = Mock(side_effect=AssertionError('must not attest/start fallback'))
    tx.prove_rollback_compatibility = Mock(side_effect=AssertionError('unchanged DB cannot authorize downgrade'))
    record = {'phase': phase, 'checkpoint': {}, 'rollbackCompatibility': {'state': 'DUAL_LOGICAL_CONTENT_UNCHANGED'}}
    if flag is not None:
        record['candidateMayHaveStarted'] = flag
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        tx.rollback(record)
    if running:
        tx.compose.assert_called_once_with('stop', '--timeout', '30')
    else:
        tx.compose.assert_not_called()
    tx.save.assert_called_once_with(record, 'ROLLING_BACK', candidateMayHaveStarted=True)
    tx.attest.assert_not_called()
    tx.prove_rollback_compatibility.assert_not_called()


def test_rc20_prestart_rollback_keeps_sealed_checkpoint():
    from unittest.mock import Mock
    from tools.staging_automation.pilot_cutover import PilotCutover
    tx = object.__new__(PilotCutover)
    tx.rc20_upgrade = tx.active_upgrade = True
    tx.baseline = tx.fallback = rc20.BASELINE_IMAGE
    tx.candidate = rc20.CANDIDATE_IMAGE
    tx.inspect = lambda: {'Image': tx.baseline, 'State': {'Running': False}}
    tx.compose, tx.attest, tx.verify_checkpoint, tx.confirm_fallback = (Mock() for _ in range(4))
    tx.fallback_override = {'reviewed': True}
    tx.save = lambda record, phase, **kw: {**record, 'phase': phase, **kw}
    record = {'phase': 'CHECKPOINTED', 'checkpoint': {'sealed': True}, 'candidateMayHaveStarted': False}
    result = tx.rollback(record)
    assert result['phase'] == 'PILOT_ROLLED_BACK'
    assert result['checkpoint'] == record['checkpoint']
    tx.verify_checkpoint.assert_called_once()
    tx.compose.assert_called_once_with('up', '--detach', '--no-build', '--pull', 'never', override=tx.fallback_override)
