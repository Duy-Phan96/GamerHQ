from pathlib import Path
import copy
import hashlib
import os

import pytest

from tools import enroll_staging_rc11 as enrollment
from tools.staging_automation import pilot_generation as generation, rc10_packages, shallow_packages
from tools.staging_automation.policy import Denied
from test_staging_pilot_generation import rc11_documents
from test_staging_shallow_packages import package_proof


def test_new_release_paths_and_versions_match_accepted_rc10(tmp_path):
    profile = {'environment': 'staging', 'configurationRoot': str(tmp_path),
        'approvedCapabilities': {'event-manager': list(rc10_packages.CAPABILITIES)},
        'trustedRepositories': ['Duy-Phan96/GamerHQ', 'Duy-Phan96/gamerhq-skill-event-manager'],
        'releaseFile': str(tmp_path / 'old-event.json'),
        'sdkReleaseFile': str(tmp_path / 'old-sdk.json'), 'sdkVersion': '0.3.1',
        'hostSourceCommit': 'a' * 40, 'baseImage': generation.RC11_BASELINE_IMAGE}
    before = copy.deepcopy(profile)
    current, releases = generation.rc11_release_documents(profile, tmp_path)
    assert profile == before
    sdk, skill = rc10_packages.reviewed_descriptors()
    assert releases['sdkRelease'][1] == generation.encode(sdk)
    assert releases['skillRelease'][1] == generation.encode(skill)
    assert current['sdkVersion'] == '0.3.2'
    assert current['sdkSha256'] == sdk['sha256']
    assert current['sdkWheel'] == rc10_packages.SDK_FILENAME
    assert current['releaseFile'] != profile['releaseFile']
    assert current['sdkReleaseFile'] != profile['sdkReleaseFile']
    assert current['hostSourceCommit'] == profile['hostSourceCommit']
    assert current['baseImage'] == profile['baseImage']
    with pytest.raises(Denied):
        generation.rc11_release_documents({**profile, 'environment': 'production'}, tmp_path)


def test_pure_preflight_pins_match_runtime():
    _, _, state, _ = rc11_documents()
    prepared = state['tenantPilotActivationPrepared']
    package = package_proof()
    evidence = {'packageQualification': package['packageQualification'],
                'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage': package['candidateImage'],
                    'fallbackImage': shallow_packages.BASELINE_IMAGE,
                    'backupReceiptSha256': prepared['preview']['backupReceiptSha256'],
                    'tenantCount': 2, 'candidateVersion': '0.1.4', 'fallbackVersion': '0.1.4',
                    'gatewayStarted': False, 'schedulerStarted': False}}
    enrollment.verify_rc11_preflight(evidence, prepared)
    for key in ('fallbackImage', 'candidateVersion', 'backupReceiptSha256'):
        invalid = copy.deepcopy(evidence)
        invalid['restoreStartupRehearsal'][key] = 'invalid'
        with pytest.raises(ValueError, match='OFFLINE_PROBE_FAILED'):
            enrollment.verify_rc11_preflight(invalid, prepared)
    assert enrollment.PUBLIC_INPUTS['shallow-host-proof.json'][0] == shallow_packages.PUBLIC_PIN['proofSha256']
    assert enrollment.PUBLIC_INPUTS['shallow-host-image.tar'][:2] == (
        shallow_packages.PUBLIC_PIN['archiveSha256'], shallow_packages.PUBLIC_PIN['archiveBytes'])


@pytest.mark.skipif(os.name != 'posix', reason='Owner-local Linux intake')
def test_checked_public_rejects_tampered_bytes_and_links(tmp_path):
    source = tmp_path / 'artifact'
    source.write_bytes(b'public fixture')
    expected = hashlib.sha256(source.read_bytes()).hexdigest()
    owner = os.geteuid()
    enrollment.checked_public(source, owner, expected, 14, True)
    with pytest.raises(ValueError):
        enrollment.checked_public(source, owner, expected, 13, True)
    with pytest.raises(ValueError):
        enrollment.checked_public(source, owner, 'b' * 64, 14, True)
    link = tmp_path / 'link'
    link.symlink_to(source)
    with pytest.raises(OSError):
        enrollment.checked_public(link, owner, expected, 14, True)
    source.chmod(0o666)
    with pytest.raises(ValueError):
        enrollment.checked_public(source, owner, expected, 14, True)
