"""RC14 owner enrollment preserves terminal RC13 and checks exact pair proof."""
import copy

import pytest

from tools import enroll_staging_rc14 as enrollment
from tools.staging_automation import rc13_packages as rc13, rc14_packages as rc14
from tools.staging_automation import pilot_generation as generation
from tools.staging_automation.policy import Denied
from tools.staging_automation.pilot_cutover import digest, journal_path
from tools.staging_automation.pilot_activation import preparation_state
from test_staging_pilot_generation import rc13_documents, rc13_upgrade


def terminal():
    policy, profile, state = rc13_upgrade(rc13_documents())
    profile.update(releaseFile='/private/rc11-releases/event-manager.release.json',
                   sdkReleaseFile='/private/rc11-releases/sdk.release.json')
    image = rc14.BASELINE_IMAGE
    fallback = rc13.BASELINE_IMAGE
    receipt = 'b' * 64
    prepared = {'generation': generation.RC13_GENERATION['id'],
                'candidateCommit': generation.RC13_PIN['commit'],
                'candidateImage': image, 'fallbackImage': fallback,
                'state': 'PILOT_ACTIVATION_PREPARED', 'activationAuthorized': False,
                'gatewayStarted': False, 'containerRollbackRehearsal': 'PASS',
                'fallbackRollbackRehearsal': 'PASS', 'preview': {'backupReceiptSha256': receipt},
                'packageQualification': {'state': 'SHALLOW_PACKAGES_OFFLINE_VERIFIED',
                    'candidateImage': image, 'candidateCommit': rc13.PUBLIC_PIN['commit'],
                    'publicImage': rc13.PUBLIC_PIN['image'], 'publicLayers': 18, 'candidateLayers': 21,
                    'sdkVersion': rc13.SDK_VERSION, 'sdkSha256': rc13.SDK_SHA256,
                    'skillVersion': rc13.SKILL_VERSION, 'skillSha256': rc13.SKILL_SHA256,
                    'gatewayStarted': False, 'activationAuthorized': False},
                'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage': image, 'fallbackImage': fallback,
                    'backupReceiptSha256': receipt, 'tenantCount': 2,
                    'candidateVersion': '0.1.4', 'fallbackVersion': '0.1.4',
                    'gatewayStarted': False, 'schedulerStarted': False}}
    state.update(approvedImage=image, tenantPilotActivationPrepared=prepared,
                 usedTokens={'previous': 123}, challenge={'old': True})
    journal = {'phase': 'PILOT_ACTIVE', 'activationRun': '48040877173',
               'baselineContainer': 'd' * 64, 'checkpoint': {},
               'binding': {'preparedSha256': digest(prepared),
                           'generation': generation.RC13_GENERATION['id'],
                           'baselineImage': fallback, 'fallbackImage': fallback, 'candidateImage': image}}
    return policy, profile, state, journal


def upgrade(packet):
    return generation.rc14_upgrade_documents(*packet, source='1' * 40,
        preparation_digest='b' * 64, cutover_digest='c' * 64)


def pair_proof():
    return {'state': 'RC14_PAIR_VERIFIED', 'candidateImage': rc14.CANDIDATE_IMAGE,
            'fallbackImage': rc14.BASELINE_IMAGE, 'candidateCommit': rc14.CANDIDATE_COMMIT,
            'candidateLayers': 21, 'sdkVersion': rc14.SDK_VERSION, 'sdkSha256': rc14.SDK_SHA256,
            'candidateVersion': '0.1.5', 'fallbackVersion': '0.1.4',
            'skillSha256': rc14.SKILL_SHA256, 'gatewayStarted': False, 'activationAuthorized': False}


def prepared_pair():
    return {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': rc14.CANDIDATE_COMMIT,
        'candidateImage': rc14.CANDIDATE_IMAGE, 'fallbackImage': rc14.BASELINE_IMAGE,
        'containerRollbackRehearsal': 'PASS', 'activationAuthorized': False, 'gatewayStarted': False,
        'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': 100, 'backupReceiptSha256': 'b' * 64},
        'packageQualification': pair_proof(),
        'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
            'candidateImage': rc14.CANDIDATE_IMAGE, 'fallbackImage': rc14.BASELINE_IMAGE,
            'backupReceiptSha256': 'b' * 64, 'tenantCount': 2, 'candidateVersion': '0.1.5',
            'fallbackVersion': '0.1.4', 'gatewayStarted': False, 'schedulerStarted': False}}


def test_new_generation_preserves_history_and_replay_state(tmp_path):
    packet = terminal()
    before = copy.deepcopy(packet)
    policy, profile, state = upgrade(packet)
    assert packet == before
    assert generation.is_active_upgrade(policy) and generation.is_rc14_upgrade(policy)
    assert generation.strict_upgrade_preflight(policy)
    assert not generation.is_rc13_upgrade(policy)
    assert policy['tenantPilotActivation']['commit'] == rc14.CANDIDATE_COMMIT
    assert policy['tenantPilotCutover']['fallback'] == generation.RC13_PIN
    assert state['usedTokens'] == before[2]['usedTokens']
    assert 'challenge' not in state and 'tenantPilotActivationPrepared' not in state
    assert profile['baseImage'] == state['approvedImage'] == rc14.BASELINE_IMAGE
    assert profile['releaseFile'] == before[1]['releaseFile']
    effective = generation.effective_profile(profile, policy)
    effective['workRoot'] = tmp_path
    prior = tmp_path / 'tenant-pilot-cutover-rc13-v12.json'
    prior.write_bytes(b'old journal')
    assert journal_path(effective).name == 'tenant-pilot-cutover-rc14-v13.json'
    assert prior.read_bytes() == b'old journal'


@pytest.mark.parametrize(('index', 'key', 'value'), [
    (2, 'approvedImage', rc13.BASELINE_IMAGE), (2, 'recoveryRequired', True),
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
    enrollment.verify_rc14_preflight(prepared, old)
    rc14.verify_prepared_packages(prepared)
    rc14.verify_restore_rehearsal(prepared)
    assert preparation_state(prepared, generation.RC14_PIN, 101) == 'FRESH'
    assert preparation_state(prepared, generation.RC14_PIN, 3701) == 'EXPIRED'
    for key, wrong in [('candidateImage', rc14.PUBLIC_IMAGE), ('fallbackVersion', '0.1.5'),
                       ('candidateVersion', '0.1.4'), ('activationAuthorized', True)]:
        invalid = copy.deepcopy(prepared)
        invalid['packageQualification'][key] = wrong
        with pytest.raises(ValueError, match='OFFLINE_PROBE_FAILED'):
            enrollment.verify_rc14_preflight(invalid, old)
        with pytest.raises(Denied):
            rc14.verify_prepared_packages(invalid)
        assert preparation_state(invalid, generation.RC14_PIN, 101) == 'REJECTED'


def test_reject_moving_candidate_and_fallback_pins():
    policy, _, _ = upgrade(terminal())
    for key in ('tenantPilotActivation', 'tenantPilotCutover'):
        modified = copy.deepcopy(policy)
        target = modified[key] if key == 'tenantPilotActivation' else modified[key]['fallback']
        target['commit'] = 'e' * 40
        with pytest.raises(Denied):
            generation.validate_generation(modified)
