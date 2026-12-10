"""RC19 owner enrollment preserves terminal RC18 and checks exact pair proof."""
import copy

import pytest

from tools import enroll_staging_rc19 as enrollment
from tools.staging_automation import rc18_packages as rc18, rc19_packages as rc19
from tools.staging_automation import pilot_generation as generation
from tools.staging_automation.policy import Denied
from tools.staging_automation.pilot_cutover import digest, journal_path
from tools.staging_automation.pilot_activation import preparation_state
from test_staging_rc18_enrollment import terminal as rc18_terminal, upgrade as rc18_upgrade, prepared_pair as rc18_prepared


def terminal():
    policy, profile, state = rc18_upgrade(rc18_terminal())
    image = rc19.BASELINE_IMAGE
    fallback = rc18.BASELINE_IMAGE
    prepared = rc18_prepared()
    prepared['packageQualification']['candidateLayers'] = 21
    prepared.update(generation=generation.RC18_GENERATION['id'],
                    fallbackRollbackRehearsal='PASS')
    state.update(approvedImage=image, tenantPilotActivationPrepared=prepared,
                 usedTokens={'previous': 123}, challenge={'old': True})
    journal = {'phase': 'PILOT_ACTIVE', 'activationRun': '48510486875',
               'baselineContainer': 'd' * 64, 'checkpoint': {},
               'binding': {'preparedSha256': digest(prepared),
                           'generation': generation.RC18_GENERATION['id'],
                           'baselineImage': fallback, 'fallbackImage': fallback, 'candidateImage': image}}
    return policy, profile, state, journal


def upgrade(packet):
    return generation.rc19_upgrade_documents(*packet, source='1' * 40,
        preparation_digest='b' * 64, cutover_digest='c' * 64)


def pair_proof():
    return {'state': 'RC19_PAIR_VERIFIED', 'candidateImage': rc19.CANDIDATE_IMAGE,
            'fallbackImage': rc19.BASELINE_IMAGE, 'candidateCommit': rc19.CANDIDATE_COMMIT,
            'candidateLayers': 21, 'sdkVersion': rc19.SDK_VERSION, 'sdkSha256': rc19.SDK_SHA256,
            'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.5',
            'skillSha256': rc19.SKILL_SHA256, 'gatewayStarted': False, 'activationAuthorized': False}


def prepared_pair():
    return {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': rc19.CANDIDATE_COMMIT,
        'candidateImage': rc19.CANDIDATE_IMAGE, 'fallbackImage': rc19.BASELINE_IMAGE,
        'containerRollbackRehearsal': 'PASS', 'activationAuthorized': False, 'gatewayStarted': False,
        'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': 100, 'backupReceiptSha256': 'b' * 64},
        'packageQualification': pair_proof(),
        'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
            'candidateImage': rc19.CANDIDATE_IMAGE, 'fallbackImage': rc19.BASELINE_IMAGE,
            'backupReceiptSha256': 'b' * 64, 'tenantCount': 2, 'candidateVersion': '0.1.5',
            'fallbackVersion': '0.1.5', 'gatewayStarted': False, 'schedulerStarted': False}}


def test_new_generation_preserves_history_and_replay_state(tmp_path):
    packet = terminal()
    before = copy.deepcopy(packet)
    policy, profile, state = upgrade(packet)
    assert packet == before
    assert generation.is_active_upgrade(policy) and generation.is_rc19_upgrade(policy)
    assert generation.strict_upgrade_preflight(policy)
    assert not generation.is_rc18_upgrade(policy)
    assert policy['tenantPilotActivation']['commit'] == rc19.CANDIDATE_COMMIT
    assert policy['tenantPilotCutover']['fallback'] == generation.RC18_PIN
    assert state['usedTokens'] == before[2]['usedTokens']
    assert 'challenge' not in state and 'tenantPilotActivationPrepared' not in state
    assert profile['baseImage'] == state['approvedImage'] == rc19.BASELINE_IMAGE
    assert profile['releaseFile'] == before[1]['releaseFile']
    effective = generation.effective_profile(profile, policy)
    effective['workRoot'] = tmp_path
    prior = tmp_path / 'tenant-pilot-cutover-rc18-v17.json'
    prior.write_bytes(b'old journal')
    assert journal_path(effective).name == 'tenant-pilot-cutover-rc19-v18.json'
    assert prior.read_bytes() == b'old journal'


@pytest.mark.parametrize(('index', 'key', 'value'), [
    (2, 'approvedImage', rc18.BASELINE_IMAGE), (2, 'recoveryRequired', True),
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
    enrollment.verify_rc19_preflight(prepared, old)
    rc19.verify_prepared_packages(prepared)
    rc19.verify_restore_rehearsal(prepared)
    assert preparation_state(prepared, generation.RC19_PIN, 101) == 'FRESH'
    assert preparation_state(prepared, generation.RC19_PIN, 3701) == 'EXPIRED'
    for key, wrong in [('candidateImage', rc19.PUBLIC_IMAGE), ('fallbackVersion', '0.1.4'),
                       ('candidateVersion', '0.1.4'), ('activationAuthorized', True)]:
        invalid = copy.deepcopy(prepared)
        invalid['packageQualification'][key] = wrong
        with pytest.raises(ValueError, match='OFFLINE_PROBE_FAILED'):
            enrollment.verify_rc19_preflight(invalid, old)
        with pytest.raises(Denied):
            rc19.verify_prepared_packages(invalid)
        assert preparation_state(invalid, generation.RC19_PIN, 101) == 'REJECTED'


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
        generation.verify_rc19_source_delta(git)


def test_rc19_exact_public_source_scope():
    # Real immutable source check when explicitly enabled in CI; never fetch
    # or consult live VPS in ordinary unit tests.
    import os
    import subprocess
    if os.environ.get('GAMERHQ_RC19_SOURCE_PROOF') != 'true':
        pytest.skip('Exact pinned Git proof is exercised in the controller job')
    def git(*args):
        return subprocess.check_output(['git', *args], timeout=30)
    generation.verify_rc19_source_delta(git)
