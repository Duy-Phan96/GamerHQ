"""RC10 offline qualification must never authorize or activate an image."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.staging_automation import rc10_packages as rc
from tools.staging_automation.policy import Denied

OVERLAY = 'sha256:' + 'a' * 64
IMAGE = 'sha256:' + 'b' * 64


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for filename in (rc.SDK_FILENAME, rc.SKILL_FILENAME):
        (tmp_path / filename).write_bytes(b'synthetic; not a reviewed wheel')
    profile = {'environment': 'staging', 'artifactRoot': str(tmp_path),
               'composeFile': str(tmp_path / 'compose.json'), 'service': 'bot',
               'container': 'synthetic', 'workRoot': str(tmp_path)}
    backend = SimpleNamespace(profile=profile, run=Mock(return_value='PASS'))
    source = Mock(return_value=rc.CANDIDATE_COMMIT)
    monkeypatch.setattr(rc, 'source_commit', source)
    verify = Mock()
    monkeypatch.setattr(rc, 'verify_wheel', verify)
    docker = Mock()
    docker.stage.return_value = {'image': IMAGE, 'healthy': True, 'isolated': True,
        'gatewayStarted': False, 'artifactSha256': rc.SKILL_SHA256,
        'runtimeApi': '1', 'capabilities': list(rc.CAPABILITIES)}
    factory = Mock(return_value=docker)
    monkeypatch.setattr(rc, 'DockerSkillDeployment', factory)
    return backend, source, verify, docker, factory


def test_exact_published_packages_are_staged_without_activation(setup):
    backend, source, verify, docker, factory = setup
    result = rc.stage_rc10_packages(backend, OVERLAY)
    assert result == {'state': 'RC10_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': IMAGE,
        'candidateCommit': rc.CANDIDATE_COMMIT, 'sdkVersion': rc.SDK_VERSION,
        'sdkSha256': rc.SDK_SHA256, 'skillVersion': rc.SKILL_VERSION,
        'skillSha256': rc.SKILL_SHA256, 'gatewayStarted': False, 'activationAuthorized': False}
    assert [call.kwargs['sha256'] for call in verify.call_args_list] == [rc.SDK_SHA256, rc.SKILL_SHA256]
    assert factory.call_args.kwargs['base_image'] == OVERLAY
    assert factory.call_args.kwargs['sdk_sha256'] == rc.SDK_SHA256
    assert docker.stage.call_args.kwargs['release']['reviewedCommit'] == rc.SKILL_COMMIT
    assert docker.stage.call_args.kwargs['release']['sha256'] == rc.SKILL_SHA256
    assert len(docker.method_calls) == 1
    docker.stop.assert_not_called()
    docker.activate.assert_not_called()
    assert source.call_count == 2
    probe = backend.run.call_args.args[0]
    assert probe[:6] == ['docker', 'run', '--rm', '--network', 'none', '--read-only']
    assert '--volume' not in probe and '--env' not in probe
    assert probe[-3:] == ['/opt/skill-release/' + rc.SDK_FILENAME, rc.SDK_VERSION, rc.SDK_SHA256]


@pytest.mark.parametrize('field,value', [
    ('image', 'latest'), ('healthy', False), ('isolated', False),
    ('gatewayStarted', True), ('artifactSha256', '0' * 64),
    ('runtimeApi', '2'), ('capabilities', ['unexpected']),
])
def test_bad_candidate_proof_is_rejected(setup, field, value):
    backend, _, _, docker, _ = setup
    docker.stage.return_value[field] = value
    with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    docker.activate.assert_not_called()
    backend.run.assert_not_called()


def test_nonstaging_and_unreviewed_overlay_rejected_before_build(setup):
    backend, source, verify, _, factory = setup
    backend.profile['environment'] = 'production'
    with pytest.raises(Denied, match='OPERATION_NOT_ALLOWED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    backend.profile['environment'] = 'staging'
    source.return_value = '0' * 40
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    factory.assert_not_called()
    verify.assert_not_called()


def test_missing_or_symlink_artifact_fails_before_build(setup, tmp_path):
    backend, _, verify, _, factory = setup
    sdk = tmp_path / rc.SDK_FILENAME
    sdk.unlink()
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    sdk.symlink_to(tmp_path / rc.SKILL_FILENAME)
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    factory.assert_not_called()
    verify.assert_not_called()


def test_real_checksum_gate_rejects_synthetic_bytes(setup, monkeypatch):
    from hosts.gamerhq.skill_artifacts import verify_wheel
    backend, _, _, _, factory = setup
    monkeypatch.setattr(rc, 'verify_wheel', verify_wheel)
    with pytest.raises(ValueError, match='checksum'):
        rc.stage_rc10_packages(backend, OVERLAY)
    factory.assert_not_called()


def test_sdk_probe_and_source_marker_must_pass(setup):
    backend, source, _, docker, _ = setup
    backend.run.return_value = 'NOT PASS'
    with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    backend.run.reset_mock()
    source.side_effect = [rc.CANDIDATE_COMMIT, '0' * 40]
    with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
        rc.stage_rc10_packages(backend, OVERLAY)
    backend.run.assert_not_called()
    docker.activate.assert_not_called()


def test_exact_source_delta_and_prepared_package_binding(setup):
    backend, _, _, _, _ = setup

    def git(command, *args):
        if command == 'rev-parse':
            return b'unchanged-tree'
        if '--diff-filter=D' in args:
            return b'docs/development/RC9_RELEASE_SNAPSHOT.md\n'
        return ('\n'.join(rc.SOURCE_CHANGES) + '\n').encode()

    rc.verify_rc10_source_delta(git, rc.SOURCE_BASELINE, rc.CANDIDATE_COMMIT)
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.verify_rc10_source_delta(git, '0' * 40, rc.CANDIDATE_COMMIT)

    proof = rc.stage_rc10_packages(backend, OVERLAY)
    evidence = {'candidateImage': proof['candidateImage'], 'packageQualification': proof}
    rc.verify_prepared_packages(evidence)
    for field, value in (('sdkSha256', '0' * 64), ('skillVersion', '0.1.2'),
                         ('candidateImage', OVERLAY), ('gatewayStarted', True),
                         ('activationAuthorized', True)):
        with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
            rc.verify_prepared_packages({**evidence, 'packageQualification': {**proof, field: value}})
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.verify_prepared_packages({'candidateImage': IMAGE})


@pytest.mark.parametrize('bad', ['tree', 'extra-file', 'runtime-deletion'])
def test_exact_source_delta_rejects_unreviewed_changes(bad):
    def git(command, *args):
        if command == 'rev-parse':
            if bad == 'tree' and args[0].startswith(rc.CANDIDATE_COMMIT):
                return b'changed'
            return b'unchanged'
        if '--diff-filter=D' in args:
            return (b'cogs/event_manager.py\n' if bad == 'runtime-deletion'
                    else b'docs/development/RC9_RELEASE_SNAPSHOT.md\n')
        changes = rc.SOURCE_CHANGES + (('config.py',) if bad == 'extra-file' else ())
        return ('\n'.join(changes) + '\n').encode()
    with pytest.raises(Denied, match='MIGRATION_REQUIRES_OWNER'):
        rc.verify_rc10_source_delta(git, rc.SOURCE_BASELINE, rc.CANDIDATE_COMMIT)
