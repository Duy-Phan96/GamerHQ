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


def test_reviewed_intake_retains_existing_release_descriptors(setup, tmp_path, monkeypatch):
    from hosts.gamerhq import skill_release_artifacts
    backend, _, verify, _, _ = setup
    sdk, skill = rc.reviewed_descriptors()
    release = tmp_path / 'old-release.json'
    sdk_release = tmp_path / 'old-sdk.json'
    release.write_bytes(b'old release descriptor')
    sdk_release.write_bytes(b'old SDK descriptor')
    backend.profile.update(
        releaseFile=str(release), sdkReleaseFile=str(sdk_release),
        trustedRepositories=[sdk['repository'], skill['repository']],
        approvedCapabilities={'event-manager': list(rc.CAPABILITIES)},
        releaseTokenEnv='RC10_TEST_RELEASE_TOKEN')
    monkeypatch.delenv('RC10_TEST_RELEASE_TOKEN', raising=False)
    fetch = Mock()
    monkeypatch.setattr(skill_release_artifacts, 'fetch_release', fetch)
    before = dict(backend.profile)
    paths = rc.fetch_rc10_packages(backend.profile)
    assert paths == (tmp_path / rc.SDK_FILENAME, tmp_path / rc.SKILL_FILENAME)
    assert [call.args[0] for call in fetch.call_args_list] == [sdk, skill]
    assert all(call.kwargs['artifact_root'] == tmp_path for call in fetch.call_args_list)
    assert all(call.kwargs['token'] is None for call in fetch.call_args_list)
    assert backend.profile == before
    assert release.read_bytes() == b'old release descriptor'
    assert sdk_release.read_bytes() == b'old SDK descriptor'
    assert verify.call_count == 2

    fetch.reset_mock()
    backend.profile['trustedRepositories'] = [sdk['repository']]
    with pytest.raises(Denied, match='OPERATION_NOT_ALLOWED'):
        rc.fetch_rc10_packages(backend.profile)
    fetch.assert_not_called()


def test_candidate_and_fallback_require_distinct_runtime_versions(setup, tmp_path, monkeypatch):
    import json
    from tools.staging_automation import host_promotion, pilot_generation
    backend, _, _, _, _ = setup
    proof = rc.stage_rc10_packages(backend, OVERLAY)
    evidence = {'candidateImage': IMAGE, 'packageQualification': proof}
    release = tmp_path / 'baseline.json'
    release.write_text(json.dumps({'version': host_promotion.BASELINE_SKILL_VERSION,
        'reviewedCommit': host_promotion.BASELINE_SKILL_COMMIT,
        'sha256': host_promotion.BASELINE_SKILL_SHA256}))
    backend.profile['releaseFile'] = str(release)
    verify = Mock()
    monkeypatch.setattr(rc, 'verify_candidate_image', verify)
    retained = {'installed': (1, 1, 1, host_promotion.BASELINE_SKILL_VERSION)}
    runtime = {'version': rc.SKILL_VERSION,
        'state': {'installed': True, 'configured': True, 'enabled': True}}
    rc.require_runtime_package(backend, IMAGE, evidence, retained, runtime)
    verify.assert_called_once_with(backend, evidence)
    with pytest.raises(Denied, match='VERSION_REQUIRES_OWNER'):
        rc.require_runtime_package(backend, IMAGE, evidence, retained,
            {**runtime, 'version': host_promotion.BASELINE_SKILL_VERSION})
    baseline = pilot_generation.RC10_BASELINE_IMAGE
    rc.require_runtime_package(backend, baseline, evidence, retained,
        {**runtime, 'version': host_promotion.BASELINE_SKILL_VERSION})
    with pytest.raises(Denied, match='VERSION_REQUIRES_OWNER'):
        rc.require_runtime_package(backend, baseline, evidence, retained, runtime)
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.require_runtime_package(backend, OVERLAY, evidence, retained, runtime)
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        rc.require_runtime_package(backend, IMAGE, evidence, retained,
            {**runtime, 'state': {**runtime['state'], 'enabled': False}})


def test_image_reverification_checks_both_published_wheels(setup):
    import json
    backend, _, _, _, _ = setup
    proof = rc.stage_rc10_packages(backend, OVERLAY)
    evidence = {'candidateImage': IMAGE, 'packageQualification': proof}
    result = {'healthy': True, 'gatewayStarted': False,
              'artifactSha256': rc.SKILL_SHA256, 'runtimeApi': '1',
              'capabilities': list(rc.CAPABILITIES)}
    backend.run.reset_mock()
    backend.run.side_effect = ['PASS', json.dumps(result)]
    rc.verify_candidate_image(backend, evidence)
    assert backend.run.call_count == 2
    for call in backend.run.call_args_list:
        argv = call.args[0]
        assert '--network' in argv and argv[argv.index('--network') + 1] == 'none'
        assert '--read-only' in argv and '--volume' not in argv and '--env' not in argv
    assert rc.SKILL_SHA256 in backend.run.call_args.args[0]
    backend.run.side_effect = ['PASS', json.dumps({**result, 'artifactSha256': '0' * 64})]
    with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
        rc.verify_candidate_image(backend, evidence)


def test_failed_release_intake_precedes_new_backup(monkeypatch):
    from tools.staging_automation import pilot_activation, pilot_generation
    backend = Mock()
    backend.policy = {'tenantPilotGeneration': pilot_generation.RC10_GENERATION}
    baseline = pilot_generation.RC10_BASELINE_IMAGE
    backend.inspect.return_value = {'Image': baseline}
    backend.health.return_value = {'state': 'HOST_READY'}
    capacity = Mock()
    monkeypatch.setattr(pilot_activation, 'require_backup_capacity', capacity)
    fetch = Mock(side_effect=Denied('IMMUTABLE_RELEASE_CHANGED'))
    monkeypatch.setattr(rc, 'fetch_rc10_packages', fetch)
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        pilot_activation.prepare_session(backend, baseline)
    capacity.assert_called_once_with(backend, 4)
    fetch.assert_called_once_with(backend.profile)
    backend._verify_tenant_pilot.assert_not_called()


@pytest.mark.parametrize('candidate', [True, False])
def test_cutover_confirmation_uses_package_identity_and_retains_both_tenants(
        setup, tmp_path, monkeypatch, candidate):
    from services.tenant_routing import PILOT_ENV
    from tools import staging_tenant_rehearsal
    from tools.staging_automation import host_promotion, pilot_generation
    from tools.staging_automation.pilot_cutover import PilotCutover

    backend, _, _, _, _ = setup
    proof = rc.stage_rc10_packages(backend, OVERLAY)
    tx = object.__new__(PilotCutover)
    tx.rc10_upgrade = tx.active_upgrade = True
    tx.backend = backend
    tx.prepared = {'candidateImage': IMAGE, 'packageQualification': proof}
    tx.candidate = IMAGE
    tx.baseline = tx.fallback = pilot_generation.RC10_BASELINE_IMAGE
    tx.cohort = (1, 2)
    tx.profile = {**backend.profile, 'service': 'bot', 'stagingGuildId': '1',
                  'database': str(tmp_path / 'live.sqlite')}
    image = tx.candidate if candidate else tx.fallback
    override = {'services': {'bot': {'environment': {PILOT_ENV: 'fixture'}}}}
    backend.inspect = Mock(return_value={'Id': 'fixture', 'Image': image,
        'Config': {'Env': [PILOT_ENV + '=fixture']},
        'State': {'Running': True, 'Health': {'Status': 'healthy'}}})
    backend.health = Mock(return_value={'state': 'HOST_READY'})
    runtime = {'version': rc.SKILL_VERSION if candidate else host_promotion.BASELINE_SKILL_VERSION}
    backend.skill = Mock(return_value=runtime)
    tx.attest = Mock()
    tx.verify_checkpoint = Mock(return_value=tmp_path)
    retained = Mock(side_effect=lambda path, guild, **kw: {'guild': guild})
    require = Mock()
    check = Mock()
    capture = Mock()
    monkeypatch.setattr(host_promotion, 'retained_state', retained)
    monkeypatch.setattr(host_promotion, 'require_retained', require)
    monkeypatch.setattr(rc, 'require_runtime_package', check)
    monkeypatch.setattr(staging_tenant_rehearsal, 'capture_container_tenant', capture)
    record = {'checkpoint': {}}
    tx.confirm(image, override, record, recovery=not candidate)
    assert require.call_count == 2
    assert require.call_args_list[0].args == ({'guild': '1'}, {'guild': '1'})
    assert require.call_args_list[1].args == ({'guild': 2}, {'guild': 2})
    check.assert_called_once_with(backend, image, tx.prepared, {'guild': '1'}, runtime)
    assert capture.call_count == 1
    tx.verify_checkpoint.assert_called_once_with(record, recovery=not candidate)

    # Legitimate startup changes are NOT exempted from the existing retention
    # gate. Stop qualification if a prior row cannot be retained.
    require.reset_mock()
    require.side_effect = Denied('RECOVERY_REQUIRES_OWNER')
    check.reset_mock()
    capture.reset_mock()
    from tools.staging_automation.pilot_cutover import ConfirmationFailure
    with pytest.raises(ConfirmationFailure, match='RECOVERY_REQUIRES_OWNER') as error:
        tx.confirm(image, override, record, recovery=not candidate)
    assert error.value.stage == 'PRIMARY_DATA_RETENTION'
    check.assert_not_called()
    capture.assert_not_called()


def test_rc10_live_execution_remains_blocked_without_bound_rehearsal():
    from tools.staging_automation.pilot_cutover import PilotCutover
    tx = object.__new__(PilotCutover)
    tx.rc10_upgrade = True
    tx.backend = Mock()
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        tx.run()
    tx.backend.assert_not_called()
    assert tx.backend.method_calls == []


def test_active_epoch_uses_journaled_package_identity_not_baseline_descriptor(
        setup, tmp_path, monkeypatch):
    import json
    from tools import staging_dispatch
    from tools.staging_automation import host_promotion, pilot_generation
    from tools.staging_automation.bridge import assert_active_epoch_image
    from tools.staging_automation.pilot_cutover import digest, journal_path

    backend, _, _, _, _ = setup
    proof = rc.stage_rc10_packages(backend, OVERLAY)
    prepared = {'candidateImage': IMAGE, 'packageQualification': proof}
    generation = pilot_generation.RC10_GENERATION
    baseline = generation['baselineImage']
    backend.policy = {'tenantPilotGeneration': generation,
                      'tenantPilotActivation': pilot_generation.RC10_PIN}
    release = tmp_path / 'old-release.json'
    release.write_text(json.dumps({'version': host_promotion.BASELINE_SKILL_VERSION,
        'reviewedCommit': host_promotion.BASELINE_SKILL_COMMIT,
        'sha256': host_promotion.BASELINE_SKILL_SHA256}))
    backend.profile.update(pilotGeneration=generation['id'], releaseFile=str(release))
    old_bytes = release.read_bytes()
    path = journal_path(backend.profile)
    monkeypatch.setattr(staging_dispatch, 'protected_file', Mock())
    backend.skill = Mock(return_value={'version': rc.SKILL_VERSION})
    container = {'Image': IMAGE, 'Config': {'Labels': {
        'org.opencontainers.image.revision': rc.CANDIDATE_COMMIT}}}
    backend.inspect = Mock(return_value=container)
    record = {'phase': 'PILOT_ACTIVE', 'binding': {
        'generation': generation['id'], 'baselineImage': baseline,
        'candidateImage': IMAGE, 'fallbackImage': baseline,
        'preparedSha256': digest(prepared)}}
    path.write_text(json.dumps(record))
    state = {'approvedImage': IMAGE, 'tenantPilotActivationPrepared': prepared}
    assert_active_epoch_image(backend, state)
    backend.skill.return_value = {'version': host_promotion.BASELINE_SKILL_VERSION}
    with pytest.raises(Denied, match='VERSION_REQUIRES_OWNER'):
        assert_active_epoch_image(backend, state)
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        assert_active_epoch_image(backend, {**state, 'approvedImage': baseline})

    path.write_text(json.dumps({**record, 'phase': 'PILOT_ROLLED_BACK'}))
    container.update(Image=baseline, Config={'Labels': {
        'org.opencontainers.image.revision': generation['baselineCommit']}})
    assert_active_epoch_image(backend, {**state, 'approvedImage': baseline})
    backend.skill.return_value = {'version': rc.SKILL_VERSION}
    with pytest.raises(Denied, match='VERSION_REQUIRES_OWNER'):
        assert_active_epoch_image(backend, {**state, 'approvedImage': baseline})
    assert release.read_bytes() == old_bytes


@pytest.mark.parametrize('representation', [tuple, list])
def test_dual_restore_probe_streams_only_sealed_copies_and_binds_receipt(
        setup, tmp_path, representation):
    import hashlib
    import json
    from types import SimpleNamespace
    from tools.staging_automation import pilot_generation, host_promotion

    backend, _, _, _, _ = setup
    cohort = pilot_generation.COHORT
    batch = 'tenant-pilot-abcd1234'
    folder = tmp_path / batch
    folder.mkdir()
    rows = []
    original = {}
    for guild in cohort['guildIds']:
        file = folder / (guild + '.sqlite')
        body = ('synthetic fixture for ' + guild).encode()
        file.write_bytes(body)
        original[guild] = body
        rows.append({'guildId': int(guild), 'restore': 'PASS',
                     'backupSha256': hashlib.sha256(body).hexdigest()})
    backend.policy = {'tenantPilot': cohort}
    backend.profile.update(backupRoot=str(tmp_path), stagingGuildId=cohort['guildIds'][0])
    receipt = folder / 'verified.json'
    receipt.write_text(json.dumps({'schemaVersion': 1, 'tenants': rows, 'rollbackRehearsal': 'ACTIVE_PILOT_PASS'}))
    preview = {'backupBatch': batch, 'tenantRestores': representation(rows),
               'backupReceiptSha256': hashlib.sha256(receipt.read_bytes()).hexdigest()}
    fallback = pilot_generation.RC10_BASELINE_IMAGE
    calls = []

    def run(argv, **kwargs):
        guild, primary, version = argv[-3:]
        assert primary == cohort['guildIds'][0]
        assert kwargs['stdin'].read() == original[guild]
        probe = argv[argv.index('-c') + 1]
        compile(probe, '<actual-restore-probe>', 'exec')
        assert 'def retained_state(path, guild, *, require_event_manager=True):' in probe
        assert 'from tools.staging_automation.host_promotion import retained_state' not in probe
        assert argv[argv.index('--network') + 1] == 'none'
        assert '--read-only' in argv and '--log-driver' in argv
        assert not set(argv) & {'--volume', '--mount', '--env', '-v', '-e'}
        image = argv[argv.index('--entrypoint') + 2]
        assert version == (rc.SKILL_VERSION if image == IMAGE else host_promotion.BASELINE_SKILL_VERSION)
        calls.append((guild, image))
        return SimpleNamespace(stdout=json.dumps({'state':'PASS', 'version':version,
            'gatewayStarted':False, 'schedulerStarted':False}).encode())

    proof = rc.rehearse_restored_tenants(backend, IMAGE, fallback, preview, run=run)
    assert len(calls) == 4 and len(set(calls)) == 4
    evidence = {'candidateImage': IMAGE, 'preview': preview, 'restoreStartupRehearsal': proof}
    rc.verify_restore_rehearsal(evidence)
    assert all((folder / (guild + '.sqlite')).read_bytes() == body for guild, body in original.items())
    for key, value in (('candidateImage', OVERLAY), ('backupReceiptSha256', 'b' * 64),
                       ('tenantCount', 1), ('schedulerStarted', True)):
        with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
            rc.verify_restore_rehearsal({**evidence, 'restoreStartupRehearsal': {**proof, key: value}})
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.verify_restore_rehearsal({'candidateImage': IMAGE, 'preview': preview})

    calls.clear()
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.rehearse_restored_tenants(backend, IMAGE, fallback,
            {**preview, 'backupReceiptSha256': '0' * 64}, run=run)
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.rehearse_restored_tenants(backend, IMAGE, fallback,
            {**preview, 'tenantRestores': representation(reversed(rows))}, run=run)
    assert not calls
    (folder / (cohort['guildIds'][0] + '.sqlite')).write_bytes(b'tampered')
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.rehearse_restored_tenants(backend, IMAGE, fallback, preview, run=run)
    assert not calls


def test_restore_probe_python_is_compilable_and_never_starts_gateway():
    compile(rc.RESTORE_PROBE, '<restored-tenant-probe>', 'exec')
    assert 'await runtime.manager.start(' in rc.RESTORE_PROBE
    assert 'db.verify_pilot_schema()' in rc.RESTORE_PROBE
    assert 'require_retained(before,' in rc.RESTORE_PROBE
    assert 'start_scheduler(' not in rc.RESTORE_PROBE
    assert 'bot.run(' not in rc.RESTORE_PROBE


@pytest.mark.parametrize('bad_layers', [False, True])
def test_combined_rc10_build_uses_exact_baseline_and_one_layer(
        setup, tmp_path, monkeypatch, bad_layers):
    import hashlib
    import json
    from tools.staging_automation import host_promotion, pilot_generation
    backend, _, _, _, factory = setup
    baseline = pilot_generation.RC10_BASELINE_IMAGE
    pin = pilot_generation.RC10_PIN
    sdk = tmp_path / rc.SDK_FILENAME
    skill = tmp_path / rc.SKILL_FILENAME
    monkeypatch.setattr(rc, 'SDK_SHA256', hashlib.sha256(sdk.read_bytes()).hexdigest())
    monkeypatch.setattr(rc, 'SKILL_SHA256', hashlib.sha256(skill.read_bytes()).hexdigest())
    context = tmp_path / 'context'
    context.mkdir()
    (context / 'application').mkdir()
    alias = 'gamerhq-host-promotion-base:' + baseline.split(':')[-1]
    (context / 'Dockerfile').write_text(
        f'FROM {alias}\nCOPY --chown=10001:10001 application/ /app/\n'
        f'LABEL org.opencontainers.image.revision={rc.CANDIDATE_COMMIT}\nUSER 10001:10001\n')
    commands = []
    base_layers = ['sha256:' + 'c' * 64] * 496
    def run(args, **kwargs):
        commands.append(args)
        if args[:2] == ['docker', 'build']:
            assert args[2:4] == ['--network', 'none']
            content = (context / 'Dockerfile').read_text()
            assert content.count('\nRUN ') == 1
            assert '\nCOPY ' not in content
            assert content.startswith(f'FROM {alias}\nUSER root\n')
            assert content.endswith('USER 10001:10001\n')
            assert '--mount=type=bind,source=.,target=/mnt/rc10,readonly' in content
            assert '--no-index --no-deps --no-cache-dir --force-reinstall' in content
            assert (context / 'wheels' / sdk.name).read_bytes() == sdk.read_bytes()
            assert (context / 'wheels' / skill.name).read_bytes() == skill.read_bytes()
            return ''
        assert args[:3] == ['docker', 'image', 'inspect']
        return json.dumps(base_layers if args[-1] == baseline else
                          base_layers + ['sha256:' + 'd' * 64] * (2 if bad_layers else 1))
    backend.run = run
    compatibility = Mock()
    def build(adapter, actual, commit, archive, old, check):
        assert (actual, commit, archive, old, check) == (
            baseline, rc.CANDIDATE_COMMIT, pin['archiveSha256'], rc.SOURCE_BASELINE, compatibility)
        adapter.run(['docker', 'build', '--network', 'none', '--iidfile',
                     str(tmp_path / 'image-id'), str(context)], timeout=600)
        return IMAGE
    monkeypatch.setattr(host_promotion, 'build_reviewed_overlay', build)
    verify = Mock()
    monkeypatch.setattr(rc, 'verify_candidate_image', verify)
    if bad_layers:
        with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
            rc.build_rc10_candidate(backend, baseline, pin, rc.SOURCE_BASELINE, compatibility)
        verify.assert_not_called()
    else:
        proof = rc.build_rc10_candidate(backend, baseline, pin, rc.SOURCE_BASELINE, compatibility)
        assert proof['candidateImage'] == IMAGE and proof['activationAuthorized'] is False
        verify.assert_called_once_with(backend, {'candidateImage': IMAGE, 'packageQualification': proof})
    factory.assert_not_called()
    assert len(commands) == 3


def test_combined_build_rejects_wrong_baseline_before_any_docker_call(setup):
    from tools.staging_automation import pilot_generation
    backend, _, _, _, _ = setup
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        rc.build_rc10_candidate(backend, OVERLAY, pilot_generation.RC10_PIN, rc.SOURCE_BASELINE, Mock())
    backend.run.assert_not_called()
