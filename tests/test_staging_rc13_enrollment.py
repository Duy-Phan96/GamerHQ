"""Offline RC13 enrollment inputs, retained descriptors and immutable receipt tests."""
import copy
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import enroll_staging_rc13 as enrollment
from tools.staging_automation import rc13_packages, pilot_generation as generation
from tools.staging_automation.policy import Denied
from test_staging_pilot_generation import rc13_documents
from test_staging_rc13_packages import prepared as package_proof


def test_pure_preflight_pins_match_exact_rc13():
    _, _, state, _ = rc13_documents()
    prepared = state['tenantPilotActivationPrepared']
    package = package_proof()
    evidence = {'packageQualification': package['packageQualification'],
                'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage': package['candidateImage'],
                    'fallbackImage': rc13_packages.BASELINE_IMAGE,
                    'backupReceiptSha256': prepared['preview']['backupReceiptSha256'],
                    'tenantCount': 2, 'candidateVersion': '0.1.4', 'fallbackVersion': '0.1.4',
                    'gatewayStarted': False, 'schedulerStarted': False}}
    enrollment.verify_rc13_preflight(evidence, prepared)
    for key in ('fallbackImage', 'candidateVersion', 'backupReceiptSha256'):
        invalid = copy.deepcopy(evidence)
        invalid['restoreStartupRehearsal'][key] = 'invalid'
        with pytest.raises(ValueError, match='OFFLINE_PROBE_FAILED'):
            enrollment.verify_rc13_preflight(invalid, prepared)
    assert enrollment.PUBLIC_INPUTS['shallow-host-proof.json'][0] == rc13_packages.PUBLIC_PIN['proofSha256']
    assert enrollment.PUBLIC_INPUTS['shallow-host-image.tar'][:2] == (
        rc13_packages.PUBLIC_PIN['archiveSha256'], rc13_packages.PUBLIC_PIN['archiveBytes'])


def test_rc13_public_root_never_reuses_rc12_files(tmp_path):
    legacy = tmp_path / 'shallow-host-proof.json'
    legacy.write_bytes(b'RC12')
    profile = {'artifactRoot': str(tmp_path)}
    with pytest.raises(Denied):
        rc13_packages.public_root(profile)
    separated = tmp_path / 'rc13-public'
    separated.mkdir()
    assert rc13_packages.public_root(profile) == separated
    assert legacy.read_bytes() == b'RC12'
    separated.rmdir()
    try:
        separated.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip('Symlink creation unavailable')
    with pytest.raises(Denied):
        rc13_packages.public_root(profile)


def test_retained_descriptors_are_rc12_exact_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(enrollment, 'CONTROL', tmp_path)
    root = tmp_path / 'rc11-releases'
    root.mkdir()
    sdk = root / 'sdk.release.json'
    skill = root / 'event-manager.release.json'
    sdk.write_bytes(generation.encode(generation.RC11_SDK_RELEASE))
    skill.write_bytes(generation.encode(generation.RC11_SKILL_RELEASE))
    profile = {'releaseFile': str(skill), 'sdkReleaseFile': str(sdk)}
    helper = SimpleNamespace(checked=Path.read_bytes)
    assert enrollment.release_hashes(profile, helper) == {
        'releaseFile': hashlib.sha256(skill.read_bytes()).hexdigest(),
        'sdkReleaseFile': hashlib.sha256(sdk.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match='PROFILE_CHANGED'):
        enrollment.release_hashes({**profile, 'releaseFile': str(tmp_path/'other')}, helper)
    skill.write_text('{}')
    with pytest.raises(ValueError, match='RELEASE_DESCRIPTOR_CHANGED'):
        enrollment.release_hashes(profile, helper)


@pytest.mark.skipif(os.name != 'posix' or not hasattr(os, 'geteuid') or os.geteuid() != 0,
                    reason='Root-owned disposable enrollment fixture only')
def test_install_public_inputs_preserves_rc12_and_retries(monkeypatch, tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    artifacts = root / 'artifacts'
    artifacts.mkdir(mode=0o700)
    incoming = tmp_path / 'incoming'
    incoming.mkdir(mode=0o700)
    monkeypatch.setattr(enrollment, 'ROOT', root)
    old = {}
    pins = {}
    for name in enrollment.PUBLIC_INPUTS:
        path = artifacts / name
        path.write_bytes(b'RC12')
        old[path] = path.read_bytes()
        body = ('RC13:' + name).encode()
        (incoming / name).write_bytes(body)
        pins[name] = (hashlib.sha256(body).hexdigest(), len(body), True)
    monkeypatch.setattr(enrollment, 'PUBLIC_INPUTS', pins)
    enrollment.install_public_inputs(incoming, artifacts, 0, os.getegid())
    enrollment.install_public_inputs(None, artifacts, 0, os.getegid())
    assert all(path.read_bytes() == body for path, body in old.items())
    target = artifacts / 'rc13-public' / 'shallow-host-proof.json'
    assert target.read_bytes() == (incoming / target.name).read_bytes()
    target.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='PUBLIC_ARTIFACT_REJECTED'):
        enrollment.install_public_inputs(incoming, artifacts, 0, os.getegid())
    assert target.read_bytes() == b'tampered'
    assert all(path.read_bytes() == body for path, body in old.items())
