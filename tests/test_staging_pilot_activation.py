import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from database import db, tenants
from tools.staging_automation.pilot_activation import preparation_state, prepare_session, validate_pin
from tools.staging_automation.policy import Denied, admit, request
from tools.staging_tenant_rehearsal import PREVIEW_MAX_AGE, retain, verify_activation_checkpoint


@pytest.fixture
def checkpoint(tmp_path, monkeypatch):
    database = tmp_path / 'primary.sqlite'
    monkeypatch.setattr(db, 'DB_PATH', database)
    db.init_db()
    store = tenants.GuildTenantStore(primary_guild=1, primary_database=database,
                                     tenant_directory=tmp_path / 'tenants', additional_guilds=(2,))
    store.provision(2)
    binding = {'applicationId': '90', 'guildIds': ['1', '2']}
    original = {'baselineHostCommit': 'a' * 40, 'baselineImage': 'sha256:' + 'b' * 64,
                'startupOverrideSha256': 'c' * 64}
    result = retain(store, tmp_path, tmp_path, binding=original)
    return tmp_path, {**result, **original}, binding, original


def test_activation_checkpoint_reopens_both_matching_backups(checkpoint):
    path, preview, binding, original = checkpoint
    proof = verify_activation_checkpoint(path, preview, binding, original, verified_at=900, now=1000)
    assert [(row['guildId'], row['restore']) for row in proof['tenants']] == [(1, 'PASS'), (2, 'PASS')]
    with pytest.raises(ValueError, match='PILOT_PREVIEW_EXPIRED'):
        verify_activation_checkpoint(path, preview, binding, original, verified_at=900, now=901 + PREVIEW_MAX_AGE)
    with pytest.raises(ValueError, match='PILOT_BASELINE_CHANGED'):
        verify_activation_checkpoint(path, preview, binding, {**original, 'baselineHostCommit': 'd' * 40}, verified_at=900, now=1000)


@pytest.mark.parametrize('target', ['verified.json', '1.sqlite', '2.sqlite'])
def test_activation_rejects_modified_receipt_or_either_backup(checkpoint, target):
    path, preview, binding, original = checkpoint
    with (path / preview['backupBatch'] / target).open('ab') as output:
        output.write(b'changed')
    with pytest.raises(ValueError, match='PILOT_CHECKPOINT_REJECTED'):
        verify_activation_checkpoint(path, preview, binding, original, verified_at=900, now=1000)


@pytest.mark.skipif(os.name != 'posix', reason='Requires POSIX mode enforcement')
def test_activation_rejects_shared_snapshot_mode(checkpoint):
    path, preview, binding, original = checkpoint
    (path / preview['backupBatch'] / '2.sqlite').chmod(0o640)
    with pytest.raises(ValueError, match='PILOT_CHECKPOINT_REJECTED'):
        verify_activation_checkpoint(path, preview, binding, original, verified_at=900, now=1000)


def test_activation_source_pin_and_owner_approved_preview_are_required():
    pin = {'commit': 'a' * 40, 'archiveSha256': 'b' * 64, 'workflowSha256': 'c' * 64, 'ciRun': '21'}
    validate_pin(pin)
    with pytest.raises(Denied, match='PILOT_ACTIVATION_PIN_REJECTED'):
        validate_pin({**pin, 'commit': 'main'})
    with pytest.raises(Denied, match='OPERATION_NOT_ALLOWED'):
        request({'version': 1, 'phase': 'automation', 'operation': 'tenant-pilot-activate'})
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        admit('tenant-pilot-activation-prepare', {'enabled': True, 'bootstrapVerified': True, 'recoveryRequired': True})


def test_pilot_schema_check_is_read_only_and_rejects_unmigrated_database(tmp_path, monkeypatch):
    database = tmp_path / 'current.sqlite'
    monkeypatch.setattr(db, 'DB_PATH', database)
    db.init_db()
    before = database.read_bytes()
    db.verify_pilot_schema()
    assert database.read_bytes() == before
    with db.connect() as conn:
        conn.execute('PRAGMA user_version=0')
    before = database.read_bytes()
    with pytest.raises(ValueError, match='current database schema'):
        db.verify_pilot_schema()
    assert database.read_bytes() == before


def test_protected_preparation_builds_and_probes_without_live_apply(checkpoint, monkeypatch):
    from hosts.gamerhq import skill_staging
    from tools import staging_tenant_rehearsal
    from tools.staging_automation import host_promotion, pilot_activation

    path, proof, binding, original = checkpoint
    proof.update(state='PILOT_PREVIEW_VERIFIED', gatewayStarted=False, verifiedAt=900)
    source = 'a' * 40
    image = 'sha256:' + 'e' * 64
    policy = {'tenantPilot': binding, 'hostPromotion': {'commit': original['baselineHostCommit']},
              'tenantPilotActivation': {'commit': source, 'archiveSha256': 'f' * 64,
                                        'workflowSha256': '1' * 64, 'ciRun': '2'}}
    release = path / 'release.json'
    release.write_text(json.dumps({'version': '0.1.2', 'reviewedCommit': host_promotion.BASELINE_SKILL_COMMIT,
                                   'sha256': host_promotion.BASELINE_SKILL_SHA256}))
    profile = {'environment': 'staging', 'stagingGuildId': '1', 'stagingBotId': '90', 'productionBotId': '99',
               'productionGuildId': '3', 'service': 'gamerhq-staging', 'database': path / 'primary.sqlite',
               'backupRoot': path, 'releaseFile': release}
    backend = SimpleNamespace(policy=policy, profile=profile, inspect=lambda: {'Image': original['baselineImage'], 'Id': 'baseline',
                              'State': {'Running': True, 'Health': {'Status': 'healthy'}}},
                              health=lambda: {'state': 'HOST_READY'}, run=Mock(return_value='PASS'),
                              skill=lambda: {'version': '0.1.2', 'state': {'installed': True, 'configured': True, 'enabled': False}})
    rollback = Mock()
    monkeypatch.setattr(pilot_activation, 'rehearse_container_rollback', rollback)
    monkeypatch.setattr(staging_tenant_rehearsal, 'rehearsal_binding', lambda *a: original)
    verify_remote = Mock()
    monkeypatch.setattr(skill_staging, 'verify_remote', verify_remote)
    monkeypatch.setattr(host_promotion, 'retained_state', lambda *a: {'installed': (1, 1, 0, '0.1.1')})
    build = Mock(return_value=image)
    monkeypatch.setattr(host_promotion, 'build_reviewed_overlay', build)
    ci = lambda *args: {'workflow_id': 361334574, 'head_sha': source, 'conclusion': 'success'}
    with pytest.raises(Denied, match='PILOT_PREVIEW_EXPIRED'):
        pilot_activation.prepare(backend, proof, original['baselineImage'], now=901 + PREVIEW_MAX_AGE, read=ci)
    build.assert_not_called()
    result = pilot_activation.prepare(backend, proof, original['baselineImage'], now=1000, read=ci)
    assert result['candidateImage'] == image and result['activationAuthorized'] is False
    assert result['backupReceiptSha256'] == proof['backupReceiptSha256']
    assert result['containerRollbackRehearsal'] == 'PASS'
    rollback.assert_called_once_with(backend, original['baselineImage'], image)
    assert verify_remote.call_args.kwargs == {'approved_pilot': (1, 2), 'read_only_artifacts': True, 'probe_storage': False}
    calls = [call.args[0] for call in backend.run.call_args_list]
    assert len(calls) == 3
    assert calls[0][:4] == ['docker', 'exec', '--user', '10001:10001']
    assert all(argv[:5] == ['docker', 'run', '--rm', '--network', 'none'] and '--volume' not in argv for argv in calls[1:])
    assert '--env' in calls[1] and '--env' not in calls[2]


def test_preparation_session_returns_current_permission_failure_without_build():
    failure = {'state': 'PILOT_CORE_PERMISSIONS_REJECTED', 'missingPermissions': ['pin_messages']}
    backend = SimpleNamespace(_verify_tenant_pilot=Mock(return_value=failure))
    assert prepare_session(backend, 'image') is failure
    backend._verify_tenant_pilot.assert_called_once_with(expected_image='image')


def test_prepared_status_expires_from_live_observation_not_workflow_completion():
    from tools.staging_automation.bridge import execute

    pin = {'commit': 'a' * 40}
    receipt = {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': pin['commit'],
               'gatewayStarted': False, 'activationAuthorized': False, 'containerRollbackRehearsal': 'PASS',
               'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': 100}}
    save = Mock()
    state = {'tenantPilotActivationPrepared': receipt}
    policy = {'tenantPilotActivation': pin, 'controllerCommit': 'b' * 40, 'legacyWorkerCommit': 'c' * 40,
              'publicKeySha256': 'd' * 64, 'limits': {}}
    assert preparation_state(receipt, pin, 100 + PREVIEW_MAX_AGE) == 'FRESH'
    assert preparation_state(receipt, pin, 99) == 'REJECTED'
    assert preparation_state(receipt, {'commit': 'e' * 40}, 100) == 'REJECTED'
    result = execute('status', None, policy, state, None, save, now=101 + PREVIEW_MAX_AGE)
    assert result['tenantPilotPreparationState'] == 'EXPIRED'
    assert state['tenantPilotActivationPrepared'] is receipt


@pytest.mark.parametrize('changes', [None, 'before', 'during'])
def test_quiesced_backup_requires_same_stopped_host_and_readonly_secondary(checkpoint, changes):
    import shutil

    from tools.staging_tenant_rehearsal import retain_quiesced

    root, _, cohort, original = checkpoint
    profile = {'environment': 'staging', 'stagingGuildId': '1', 'stagingBotId': '90',
               'productionGuildId': '3', 'productionBotId': '99', 'service': 'gamerhq-staging',
               'database': str(root / 'primary.sqlite'), 'backupRoot': root, 'workRoot': root}
    baseline = {'Id': 'c' * 64, 'Image': original['baselineImage'],
                'Config': {'Labels': {'org.opencontainers.image.revision': original['baselineHostCommit']}},
                'State': {'Running': False, 'Status': 'exited'},
                'ProcessLabel': 'system_u:system_r:container_t:s0:c100,c200'}
    running = {**baseline, 'State': {'Running': True, 'Status': 'running'}}
    backend = SimpleNamespace(profile=profile, storage_budget=Mock(),
                              policy={'hostPromotion': {'commit': original['baselineHostCommit']},
                                      'tenantPilot': cohort},
                              inspect=Mock(side_effect=[running, baseline, baseline] if changes == 'before'
                                           else [baseline, baseline, running if changes else baseline]))
    primary = root / 'primary.sqlite'
    secondary = root / 'tenants' / '2.sqlite'
    before = primary.read_bytes(), secondary.read_bytes()

    def reader(args, *, stdout, **kwargs):
        assert args[:8] == ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--read-only']
        assert args[args.index('--mount') + 1].endswith(',dst=/app/runtime/data,readonly')
        assert args[args.index('--user') + 1] == '10001:10001'
        assert args[args.index('--log-driver') + 1] == 'none'
        assert 'label=level:s0:c100,c200' in args
        assert args[-1] == '2' and '--env' not in args
        with secondary.open('rb') as raw:
            shutil.copyfileobj(raw, stdout)

    capture = Mock(side_effect=reader)
    if changes:
        with pytest.raises(Denied, match='PILOT_BASELINE_NOT_QUIESCED'):
            retain_quiesced(backend, baseline['Id'], baseline['Image'], run=capture)
        assert capture.call_count == (0 if changes == 'before' else 1)
        assert len(list(root.glob('tenant-pilot-*/verified.json'))) == 1
    else:
        result = retain_quiesced(backend, baseline['Id'], baseline['Image'], run=capture)
        assert result['quiesced'] is True
        assert [tenant['restore'] for tenant in result['tenantRestores']] == ['PASS', 'PASS']
    assert (primary.read_bytes(), secondary.read_bytes()) == before


@pytest.mark.parametrize('boundary', ['before-stop', 'after-stop', 'checkpointed', 'created',
                                      'readiness', 'postflight', 'complete'])
@pytest.mark.parametrize('next_generation', [False, True])
def test_cutover_restart_recovers_without_overwriting_tenants(tmp_path, monkeypatch, boundary, next_generation):
    import time

    from tools import staging_dispatch, staging_tenant_rehearsal
    from tools.staging_automation.pilot_cutover import PilotCutover, digest

    class Interrupted(BaseException):
        pass

    primary = tmp_path / 'primary.sqlite'
    secondary = tmp_path / '2.sqlite'
    primary.write_bytes(b'primary')
    secondary.write_bytes(b'secondary')
    proof = tmp_path / 'old-verification.json'
    proof.write_text('{}')
    profile = {'environment': 'staging', 'stagingGuildId': '1', 'stagingBotId': '90',
               'productionGuildId': '3', 'productionBotId': '99', 'service': 'gamerhq-staging',
               'database': str(primary), 'backupRoot': str(tmp_path), 'workRoot': str(tmp_path),
               'verificationFile': str(proof)}
    candidate, baseline, fallback = ['sha256:' + c * 64 for c in 'abc']
    policy = {'tenantPilot': {'applicationId': '90', 'guildIds': ['1', '2']},
              'tenantPilotActivation': {'commit': 'd' * 40},
              'hostPromotion': {'commit': 'e' * 40}}
    if next_generation:
        from tools.staging_automation import pilot_generation as generation
        pin = {'id': 'recovered-primary-v2', 'baselineCommit': 'e' * 40, 'baselineImage': baseline,
               'baselineAdmission': 'PRIMARY_ONLY', 'incidentActivationRun': '123'}
        monkeypatch.setattr(generation, 'GENERATION', pin)
        monkeypatch.setattr(generation, 'COHORT', policy['tenantPilot'])
        monkeypatch.setattr(generation, 'BASELINE_COMMIT', 'e' * 40)
        monkeypatch.setattr(generation, 'BASELINE_ARCHIVE', 'f' * 64)
        policy['tenantPilotGeneration'] = pin
        policy['hostPromotion']['archiveSha256'] = 'f' * 64
        policy['tenantPilotCutover'] = {'fallback': {'commit': 'e' * 40, 'archiveSha256': 'f' * 64}}
        fallback = baseline
    override_args = ({**profile, 'tenantPilot': policy['tenantPilot']}, policy)
    override = staging_tenant_rehearsal.startup_override
    prepared = {'state': 'PILOT_ACTIVATION_PREPARED', 'gatewayStarted': False, 'activationAuthorized': False,
                'containerRollbackRehearsal': 'PASS', 'candidateCommit': 'd' * 40,
                'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': int(time.time())},
                'candidateImage': candidate, 'fallbackImage': fallback,
                'startupOverrideSha256': digest(override(*override_args, candidate)),
                'fallbackStartupOverrideSha256': digest(override(*override_args, fallback, primary_only=True))}
    if next_generation:
        prepared['generation'] = policy['tenantPilotGeneration']['id']
        from services.tenant_routing import PILOT_ENV
        profile['pilotGeneration'] = 'recovered-primary-v2'
    current = {'Id': '1' * 64, 'Image': baseline, 'State': {'Running': True},
               'Config': {'Labels': {'org.opencontainers.image.revision': 'e' * 40}}}
    if next_generation:
        value = override(*override_args, baseline, primary_only=True)['services'][profile['service']]['environment'][PILOT_ENV]
        current['Config']['Env'] = [PILOT_ENV + '=' + value]
    backend = SimpleNamespace(profile=profile, policy=policy, inspect=lambda: current,
                              health=lambda: {'state': 'HOST_READY'})
    launches = []
    inject = True

    def compose(_, operation, *args, override=None):
        if operation == 'stop':
            if inject and boundary == 'before-stop':
                raise Interrupted
            current['State']['Running'] = False
            if inject and boundary == 'after-stop':
                raise Interrupted
        else:
            assert current['State']['Running'] is False
            current['Image'] = override['services'][profile['service']]['image']
            current['State']['Running'] = True
            launches.append(current['Image'])
            if inject and boundary == 'created':
                raise Interrupted

    def confirm(self, image, override, record, **kwargs):
        if inject and boundary == 'postflight':
            raise Interrupted
        if inject and boundary == 'readiness':
            raise Denied('HOST_NOT_HEALTHY')

    def verify_checkpoint(self, record, **kwargs):
        if inject and boundary == 'checkpointed':
            raise Interrupted

    monkeypatch.setattr(staging_dispatch, 'protected_file', lambda *a, **k: None)
    monkeypatch.setattr(os, 'geteuid', lambda: 1000, raising=False)
    monkeypatch.setattr(staging_tenant_rehearsal, 'verify_activation_checkpoint', lambda *a, **k: None)
    monkeypatch.setattr(PilotCutover, 'attest', lambda self: None)
    monkeypatch.setattr(PilotCutover, 'inspect', lambda self: current)
    monkeypatch.setattr(PilotCutover, 'compose', compose)
    monkeypatch.setattr(PilotCutover, 'confirm', confirm)
    monkeypatch.setattr(PilotCutover, 'verify_checkpoint', verify_checkpoint)
    mock_checkpoint = Mock(return_value={'backupBatch': 'verified', 'backupReceiptSha256': 'f' * 64})
    monkeypatch.setattr(PilotCutover, 'checkpoint', mock_checkpoint)

    first = PilotCutover(backend, prepared, baseline, '123')
    if boundary == 'complete':
        assert first.run()['state'] == 'PILOT_ACTIVE'
    elif boundary == 'readiness':
        # Fail the candidate health check, but let the immediate fallback prove healthy.
        def ready(self, image, *args, **kwargs):
            if image == candidate:
                raise Denied('HOST_NOT_HEALTHY')
        monkeypatch.setattr(PilotCutover, 'confirm', ready)
        assert first.run()['state'] == 'PILOT_ROLLED_BACK'
    else:
        with pytest.raises(Interrupted):
            first.run()
    inject = False
    retry = PilotCutover(backend, prepared, baseline, '124')
    expected = {'complete': 'PILOT_ACTIVE', 'before-stop': 'PILOT_STOP_CANCELLED'}.get(boundary, 'PILOT_ROLLED_BACK')
    assert retry.run()['state'] == expected
    assert retry.run()['activationRun'] == '123'
    assert launches.count(candidate) <= 1
    assert launches.count(fallback) == int(expected == 'PILOT_ROLLED_BACK')
    assert (primary.read_bytes(), secondary.read_bytes()) == (b'primary', b'secondary')


def test_cutover_requires_enrolled_workflow_and_holds_legacy_operations(tmp_path):
    from tools.staging_automation.bridge import execute

    challenge = {'operation': 'tenant-pilot-cutover'}
    with pytest.raises(Denied, match='OPERATION_NOT_ALLOWED'):
        execute('challenge', challenge, {}, {}, None, Mock(), now=1)
    (tmp_path / 'tenant-pilot-cutover.json').touch()
    backend = SimpleNamespace(profile={'workRoot': tmp_path})
    with pytest.raises(Denied, match='OPERATION_NOT_ALLOWED'):
        execute('challenge', {'operation': 'restart'}, {'tenantPilotCutover': {}}, {}, backend, Mock(), now=1)


@pytest.mark.parametrize('proof, released', [
    ({'state': 'PILOT_ROLLED_BACK', 'activationAuthorized': False}, False),
    ({'state': 'PILOT_ACTIVE', 'activationAuthorized': True, 'recoveryVerified': True}, False),
    ({'state': 'PILOT_ROLLED_BACK', 'activationAuthorized': False, 'recoveryVerified': True}, True),
])
def test_bridge_releases_hold_only_for_verified_primary_recovery(tmp_path, proof, released):
    from tools.staging_automation.bridge import execute

    (tmp_path / 'tenant-pilot-cutover.json').touch()
    cutover = Mock(return_value=proof)
    backend = SimpleNamespace(profile={'workRoot': tmp_path}, cutover_tenant_pilot=cutover, policy_integrity=Mock())
    state = {'recoveryRequired': True, 'enabled': True, 'bootstrapVerified': True, 'approvedImage': 'baseline',
             'tenantPilotActivationPrepared': {},
             'challenge': {'operation': 'tenant-pilot-cutover', 'nonce': 'fixture', 'expires': 60}}
    saved = []
    args = ('tenant-pilot-cutover', {'token': 'test', 'challenge': 'fixture'}, {'tenantPilotCutover': {}},
            state, backend, lambda value: saved.append(value['recoveryRequired']))
    verify = Mock(return_value={'jti': 'new', 'exp': 60, 'run_id': '42'})
    if released:
        assert execute(*args, verifier=verify, now=1)['recoveryRequired'] is False
    else:
        with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
            execute(*args, verifier=verify, now=1)
    cutover.assert_called_once_with('baseline', {}, '42', recovery_only=True)
    assert saved[:-1] == [True, True] and saved[-1] is not released


def test_cutover_status_runs_with_only_the_installed_bridge_overlay(tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    root = Path('tools/staging_automation')
    overlay = tmp_path / 'staging_automation'
    overlay.mkdir()
    for name in ('__init__.py', 'bridge.py', 'oidc.py', 'policy.py', 'pilot_activation.py'):
        shutil.copyfile(root / name, overlay / name)
    script = """
import json, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from staging_automation.bridge import execute
assert not any(k.startswith("tools.") for k in sys.modules)
policy = {'tenantPilotActivation': {}, 'tenantPilotCutover': {}, 'controllerCommit': 'controller',
          'legacyWorkerCommit': 'worker', 'publicKeySha256': 'public', 'limits': {}}
backend = SimpleNamespace(profile={'workRoot': sys.argv[1]})
print(json.dumps(execute('status', None, policy, {}, backend, lambda _: None, now=1)))
"""
    process = subprocess.run([sys.executable, '-I', '-c', script, str(tmp_path)], cwd=tmp_path,
                             capture_output=True, text=True, check=True)
    result = json.loads(process.stdout)
    assert result['tenantPilotCutoverEnrolled'] is True
    assert result['tenantPilotCutoverJournal'] is False
    assert result['tenantPilotPreparationState'] == 'MISSING'


def test_failed_cutover_diagnostic_binds_receipt_and_avoids_sqlite_sidecars(checkpoint):
    from tools import staging_pilot_cutover_diagnostics as diagnostic
    from tools.staging_automation.pilot_cutover import digest

    proof = {'runId': diagnostic.PREPARATION_RUN, 'fallbackRollbackRehearsal': 'PASS'}
    state = {'tenantPilotActivationPrepared': proof}
    record = {'activationRun': diagnostic.ACTIVATION_RUN, 'phase': 'STOPPING',
              'failedAt': 'STOPPING', 'failure': 'PILOT_SECONDARY_BACKUP_REJECTED',
              'baselineContainer': 'f' * 64,
              'binding': {'preparedSha256': digest(proof),
                          **{key + 'Image': value for key, value in diagnostic.IMAGES.items()}}}
    assert diagnostic.verify_journal(state, record) == {
        'phase': 'STOPPING', 'failedAt': 'STOPPING', 'failure': 'PILOT_SECONDARY_BACKUP_REJECTED'}
    with pytest.raises(ValueError, match='JOURNAL_BINDING_REJECTED'):
        diagnostic.verify_journal(state, {**record, 'activationRun': '1'})
    primary = checkpoint[0] / 'primary.sqlite'
    original = primary.read_bytes()
    assert diagnostic.inspect_database(primary)['state'] == 'INTEGRITY_PASS'
    primary.with_name(primary.name + '-wal').touch()
    assert diagnostic.inspect_database(primary)['state'] == 'SIDECAR_PRESENT'
    assert primary.read_bytes() == original


def test_cutover_startup_diagnostic_exposes_only_reviewed_signals():
    from tools.staging_pilot_cutover_diagnostics import summarize_startup

    receipt = summarize_startup(
        'discord.gateway Connected (Session ID: confidential-session).\n'
        '  File "/app/bot.py", line 149, in setup_hook\n'
        '  File "/usr/local/lib/python/site-packages/example.py", line 91, in run\n'
        'database.tenants.PermissionError: Guild operation has expired.\n'
        'RuntimeError: confidential-token\n'
    )
    assert receipt == {'state': 'COLLECTED',
                       'frames': [{'file': 'bot.py', 'line': 149, 'function': 'setup_hook'}],
                       'exceptions': ['PermissionError', 'RuntimeError'],
                       'signals': ['GATEWAY_SESSION_OBSERVED', 'TENANT_SCOPE_EXPIRED']}


@pytest.mark.parametrize('scenario', ['legacy-probe', 'host-api-health', 'success'])
def test_healthy_fallback_is_stopped_if_post_boot_verification_fails(tmp_path, monkeypatch, scenario):
    from hosts.gamerhq import skill_staging
    from services.tenant_routing import PILOT_ENV
    from tools import staging_tenant_rehearsal
    from tools.staging_automation import host_promotion
    from tools.staging_automation.pilot_cutover import ConfirmationFailure, PilotCutover

    operations = []
    fallback = object.__new__(PilotCutover)
    fallback.baseline, fallback.candidate, fallback.fallback = ('baseline', 'candidate', 'fallback')
    fallback.cohort = (1, 2)
    release = tmp_path / 'release.json'
    release.write_text('{}')
    fallback.profile = {'service': 'gamerhq-staging', 'stagingGuildId': '1', 'database': str(tmp_path / 'db'),
                        'releaseFile': release, 'workRoot': str(tmp_path)}
    fallback.prepared = {'candidateCommit': 'candidate', 'fallbackCommit': 'fallback',
                         'containerRollbackRehearsal': 'PASS', 'fallbackRollbackRehearsal': 'PASS'}
    fallback.policy = {'tenantPilotActivation': {'commit': 'candidate'},
                       'tenantPilotCutover': {'fallback': {'commit': 'fallback'}}}
    fallback.fallback_override = {'services': {'gamerhq-staging': {'environment': {PILOT_ENV: 'primary-only'}}}}
    container = {'Id': 'fallback-container', 'Image': 'fallback', 'Config': {'Env': [PILOT_ENV + '=primary-only']},
                 'State': {'Running': True, 'Health': {'Status': 'healthy'}}}
    def health():
        if scenario == 'host-api-health':
            from urllib.error import HTTPError
            from tools.staging_health import verified_skill_health
            monkeypatch.setenv('TEST_STAGING_HEALTH_SECRET', 'fixture')
            request = Mock(side_effect=HTTPError('http://127.0.0.1:18080', 503, 'fixture', None, None))
            return verified_skill_health({'healthSecretEnv': 'TEST_STAGING_HEALTH_SECRET',
                                          'stagingGuildId': '1'}, request)
        return {'state': 'HOST_READY'}

    fallback.backend = SimpleNamespace(inspect=lambda: container, run=Mock(),
                                       health=health, skill=Mock(return_value={'version': '0.1.2'}))
    fallback.inspect = lambda: container
    def compose(action, *args, **kwargs):
        operations.append(action)
        container['State']['Running'] = action == 'up'
    fallback.compose = compose
    fallback.save = Mock(side_effect=lambda record, phase, **values: {**record, 'phase': phase, **values})
    fallback.verify_checkpoint = lambda *args, **kwargs: tmp_path
    monkeypatch.setattr(host_promotion, 'source_commit', lambda backend, image: image)
    monkeypatch.setattr(host_promotion, 'retained_state', Mock(return_value={}))
    monkeypatch.setattr(host_promotion, 'require_retained', Mock())
    monkeypatch.setattr(host_promotion, 'require_baseline_skill', Mock())
    monkeypatch.setattr(host_promotion, 'require_runtime_lifecycle', Mock())
    monkeypatch.setattr(host_promotion, 'application_fingerprint', Mock(return_value='unchanged'))
    monkeypatch.setattr(staging_tenant_rehearsal, 'capture_container_tenant', Mock())

    def verify_remote(*args, probe_storage=True, **kwargs):
        # Model the permission loss after mounting an active private :Z bind
        # in a second storage probe. The original Host was already healthy.
        operations.append('private-relabel' if probe_storage else 'read-only-attestation')
        if probe_storage:
            raise PermissionError('simulated loss of access to the private mount')

    if scenario == 'legacy-probe':
        fallback.attest = lambda **kwargs: verify_remote()
    monkeypatch.setattr(skill_staging, 'verify_remote', verify_remote)
    record = {'phase': 'ROLLING_BACK', 'checkpoint': {}}
    if scenario == 'legacy-probe':
        with pytest.raises(ConfirmationFailure, match='AUTOMATION_OPERATION_FAILED') as error:
            fallback.rollback(record)
        assert error.value.stage == 'POST_START_ATTESTATION'
        assert operations == ['private-relabel', 'stop']
    elif scenario == 'host-api-health':
        with pytest.raises(ConfirmationFailure, match='AUTOMATION_OPERATION_FAILED') as error:
            fallback.rollback(record)
        assert error.value.stage == 'HOST_API_HEALTH'
        assert fallback.save.call_args.kwargs == {
            'rollbackFailedCheck': 'HOST_API_HEALTH',
            'rollbackHealthFailure': {'reason': 'HEALTH_HTTP_REJECTED', 'httpStatus': 503}}
        assert operations == ['read-only-attestation', 'stop']
        assert not container['State']['Running']
        held = {**record, **fallback.save.call_args.kwargs}
        fallback.backend.health = Mock(return_value={'state': 'HOST_READY'})
        recovered = fallback.rollback(held)
        assert recovered['phase'] == 'PILOT_ROLLED_BACK'
        assert recovered['checkpoint'] is held['checkpoint']
        assert container['State']['Running']
        assert operations == ['read-only-attestation', 'stop', 'read-only-attestation', 'up', 'read-only-attestation']
    else:
        assert fallback.rollback(record)['phase'] == 'PILOT_ROLLED_BACK'
        assert operations == ['read-only-attestation']
        assert fallback.backend.run.call_args.args[0][:5] == ['docker', 'exec', '--user', '10001:10001', container['Id']]


@pytest.mark.parametrize('failure, reason', [
    ('daemon', 'HEALTH_DAEMON_REJECTED'),
    ('lookup', 'HEALTH_CONTAINER_LOOKUP_FAILED'),
    ('inspect', 'HEALTH_CONTAINER_INSPECTION_REJECTED'),
    ('heartbeat', 'HEALTH_GATEWAY_HEARTBEAT_REJECTED'),
    ('audit', 'HEALTH_AUDIT_REJECTED'),
])
def test_confirmation_reports_non_http_health_failures(monkeypatch, failure, reason):
    from hosts.gamerhq import staging_rootless
    from tools import skill_staging, staging_configuration, staging_health
    from tools.staging_automation.backend import HostBackend
    from tools.staging_automation.pilot_cutover import ConfirmationFailure, confirmation_step
    from tools.staging_automation.policy import Denied

    daemon = Mock(side_effect=OSError('daemon detail') if failure == 'daemon' else None)
    monkeypatch.setattr(staging_rootless, 'verify_rootless', daemon)
    backend = HostBackend({'workerEnabled': True, 'healthSecretEnv': 'TEST_WATCHDOG_KEY', 'stagingGuildId': '1'}, {})
    backend.run = Mock(return_value='container', side_effect=Denied('HOST_OPERATION_FAILED') if failure == 'lookup' else None)
    backend.inspect = Mock(return_value={'State': {'Running': True, 'Health': {'Status': 'healthy'}}},
                           side_effect=Denied('CONTAINER_MOUNTS_REJECTED') if failure == 'inspect' else None)
    heartbeat = Mock(return_value=SimpleNamespace(stdout='healthy'),
                     side_effect=OSError('docker detail') if failure == 'heartbeat' else None)
    monkeypatch.setattr(staging_health.subprocess, 'run', heartbeat)
    monkeypatch.setenv('TEST_WATCHDOG_KEY', 'fixture')
    request = Mock(return_value={'version': '0.1.2', 'state': {'enabled': False, 'healthy': False}})
    monkeypatch.setattr(skill_staging, 'host_request', request)
    monkeypatch.setattr(staging_configuration, 'audit', Mock(side_effect=OSError('audit detail')))

    with pytest.raises(ConfirmationFailure) as error, confirmation_step('HOST_API_HEALTH'):
        backend.health()
    assert error.value.detail == {'reason': reason}
    assert request.call_count == int(failure == 'audit')


def test_pilot_storage_attestation_never_remounts_when_checked_in_container(tmp_path, monkeypatch):
    from hosts.gamerhq import skill_staging

    database = tmp_path / 'gamerhq.db'
    database.touch()
    profile = {'database': str(database), 'backupRoot': str(tmp_path), 'composeFile': 'protected-compose.json',
               'baseImage': 'sha256:' + 'a' * 64}
    daemon = Mock()
    run = Mock(return_value=SimpleNamespace(stdout=''))
    monkeypatch.setattr(skill_staging, 'verify_daemon', daemon)
    monkeypatch.setattr(skill_staging.subprocess, 'run', run)
    skill_staging.verify_docker(profile, probe_storage=False)
    daemon.assert_called_once_with(profile)
    run.assert_called_once()
    assert run.call_args.args[0] == [
        'docker', 'compose', '--file', profile['composeFile'], '--profile', 'live-acceptance', 'config', '--quiet']


def test_read_only_health_credential_comparison_returns_only_booleans(tmp_path, monkeypatch):
    from tools import staging_pilot_cutover_diagnostics as diagnostic

    monkeypatch.setattr(diagnostic, 'CONTROL', tmp_path)
    settings = tmp_path / 'settings'
    settings.mkdir()
    bot = settings / 'bot.env'
    secret = 'synthetic-value-for-health-check-12345'
    profile = {'botEnvFile': str(bot), 'healthSecretEnv': 'GAMERHQ_STAGING_WEB_API_SECRET'}
    monkeypatch.setattr(diagnostic, 'protected',
                        lambda path, *args: (('GAMERHQ_WEB_API_SECRET' if path == bot else profile['healthSecretEnv'])
                                            + '=' + secret + '\n').encode())
    reply = diagnostic.health_credential_matches(profile, 1002, 'GAMERHQ_WEB_API_SECRET=' + secret)
    assert reply == {'state': 'COLLECTED', 'workerCredentialPresent': True, 'botFileCredentialPresent': True,
                     'containerCredentialPresent': True, 'workerMatchesBotFile': True, 'workerMatchesContainer': True}
    assert secret not in json.dumps(reply)
    assert diagnostic.health_credential_matches(profile, 1002, 'GAMERHQ_WEB_API_SECRET=' + 'X' * 40)[
        'workerMatchesContainer'] is False


@pytest.mark.parametrize('confirmation', [False, True])
def test_isolated_api_diagnostic_publishes_only_loopback_without_live_mounts_or_credentials(monkeypatch, confirmation):
    import sys
    from tools import staging_pilot_cutover_diagnostics as diagnostic

    started = Mock()
    job = Mock()
    job.poll.return_value = None
    live = {'id': 'a' * 64, 'running': False, 'status': 'exited', 'image': diagnostic.IMAGES['fallback'],
            'host': diagnostic.HOSTS['fallback'], 'project': 'gamerhq-staging'}
    daemon = {'ID': 'daemon', 'SecurityOptions': ['name=rootless'],
              'CgroupDriver': 'systemd', 'CgroupVersion': '2'}
    sample = {'state': 'RESPONSE_COLLECTED', 'httpStatus': 200, 'versionMatches': True,
              'private': 'never copied to the receipt'}
    calls = []

    def docker(*args, **kwargs):
        calls.append(args)
        if args[0] == 'inspect':
            if args[-1] == 'b' * 64:
                return 'healthy'
            return json.dumps(live)
        if args[0] == 'info':
            return json.dumps(daemon)
        if args[0] == 'create':
            return 'b' * 64
        if args[0] == 'logs':
            return 'GAMERHQ_API_PROBE ' + json.dumps(sample)
        assert args == ('rm', '--force', 'b' * 64)

    def spawn(args, **options):
        packet = json.loads(options['stdin'].readline())
        assert packet['binding']['primaryOnly'] is True
        assert 'discordToken' not in packet
        assert options['stdin'].read() == b'backup bytes'
        started(*args)
        return job

    monkeypatch.setitem(sys.modules, 'pwd', SimpleNamespace(
        getpwuid=lambda _: SimpleNamespace(pw_name='staging-fixture', pw_dir='/fixture')))
    monkeypatch.setattr(diagnostic, 'protected', lambda *args, **kwargs: b'backup bytes')
    monkeypatch.setattr(diagnostic, 'inspect_backup', Mock(return_value={'state': 'VERIFIED'}))
    monkeypatch.setattr(diagnostic.subprocess, 'Popen', spawn)
    transport_samples = [{'stage': 'HOST_API_TRANSPORT', 'reason': 'HEALTH_CONNECTION_REFUSED', 'dockerHealth': 'healthy'},
                         {'stage': 'HEALTH_AUDIT', 'reason': 'HOST_READY', 'httpStatus': 200}]
    worker = Mock(return_value=SimpleNamespace(stdout=json.dumps(
        {'samples': transport_samples} if confirmation else {'state': 'CONNECTION_REFUSED'})))
    profile = {'dockerDaemonId': 'daemon', 'workRoot': str(diagnostic.ROOT / 'worker'),
               'productionBotId': '3', 'productionGuildId': '4'}
    result = diagnostic.run_api_probe(docker, worker, profile, 'controller',
                                      {'checkpoint': {'backupBatch': 'tenant-pilot-3bnrqu5l'}}, 1002,
                                      confirmation=confirmation)

    create = next(args for args in calls if args[0] == 'create')
    assert create[create.index('--publish') + 1] == '127.0.0.1:18080:8080'
    assert create[create.index('--network') + 1] == 'gamerhq-staging-private'
    assert create[create.index('--entrypoint') + 1] == 'python'
    assert all(flag not in create for flag in ('--env', '--env-file', '--volume', '--mount'))
    assert diagnostic.IMAGES['fallback'] in create
    assert '--interactive' in started.call_args.args
    assert result['local'] == {'state': 'RESPONSE_COLLECTED', 'httpStatus': 200, 'versionMatches': True}
    if confirmation:
        assert worker.call_args.args[0][:3] == ['systemd-run', '--user', '--pipe']
        assert '--health-cmd' in create and '--no-healthcheck' not in create
        assert result['publishedLoopback'] == {'state': 'WATCHDOG_SAMPLES_COLLECTED', 'samples': transport_samples}
    else:
        assert result['publishedLoopback'] == {'state': 'CONNECTION_REFUSED'}
    assert result['gatewayStarted'] is False and result['liveDatabaseChanged'] is False
    assert ('rm', '--force', 'b' * 64) in calls


def test_confirmation_probe_separates_first_transport_failure_from_later_ready(tmp_path, monkeypatch, capsys):
    import io
    import sys
    import time
    from urllib.error import URLError
    from hosts.gamerhq import staging_rootless
    from tools import skill_staging, staging_configuration, staging_dispatch, staging_health
    from tools import staging_pilot_cutover_diagnostics as diagnostic
    from tools.staging_automation.backend import HostBackend

    profile = tmp_path / 'profile.json'
    profile.write_text(json.dumps({'healthUrl': 'http://127.0.0.1:18080', 'workerEnabled': True,
                                   'healthSecretEnv': 'FIXTURE_SECRET', 'stagingGuildId': '1'}))
    reply = {'version': '0.1.2', 'missingCapabilities': [], 'state': {'enabled': False, 'healthy': False}}
    from unittest.mock import MagicMock
    response = MagicMock(status=200)
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(reply).encode()
    network_open = Mock(side_effect=[URLError(ConnectionRefusedError('private transport detail')), response])
    docker = Mock(side_effect=lambda args, **_: SimpleNamespace(stdout=(
        json.dumps({'Running': True, 'Health': {'Status': 'healthy'}}) if '{{json .State}}' in args else 'healthy')))
    inspect = Mock(return_value={'Config': {'Labels': {}}})
    audit = Mock()
    monkeypatch.setattr(staging_dispatch, 'PROFILE', profile)
    monkeypatch.setattr(staging_dispatch, 'environment', lambda: {})
    monkeypatch.setattr(staging_rootless, 'verify_rootless', Mock())
    monkeypatch.setattr(skill_staging, 'build_opener', lambda *_: SimpleNamespace(open=network_open))
    monkeypatch.setattr(staging_health.subprocess, 'run', docker)
    monkeypatch.setattr(HostBackend, 'inspect', inspect)
    monkeypatch.setattr(staging_configuration, 'audit', audit)
    monkeypatch.setattr(os, 'environ', {})
    monkeypatch.setattr(sys, 'argv', ['fixture', str(tmp_path)])
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps({
        'container': 'gamerhq-staging-api-probe-' + 'a' * 16, 'secret': 'fixture-secret'})))
    monkeypatch.setattr(time, 'sleep', lambda _: None)
    exec(diagnostic.CONFIRMATION_CLIENT, {})
    text = capsys.readouterr().out
    samples = diagnostic.confirmation_receipt(text)['samples']
    assert samples[0]['reason'] == 'HEALTH_CONNECTION_REFUSED'
    assert samples[0]['dockerHealth'] == 'healthy'
    assert samples[1]['reason'] == 'HOST_READY' and samples[1]['httpStatus'] == 200
    assert samples[1]['enabled'] is False and samples[1]['healthy'] is False
    assert 'fixture-secret' not in text and 'private transport detail' not in text
    assert inspect.call_count == 2 and docker.call_count == 6
    assert network_open.call_count == 2
    assert all(call.args[0].selector == '/api/v1/servers/1/skills/event-manager'
               for call in network_open.call_args_list)
    audit.assert_called_once_with('tenant-pilot-api-rehearsal', 'HOST_READY')


def test_api_repair_requires_the_exact_failed_transaction_and_immutable_image(monkeypatch):
    from tools.staging_automation import host_promotion, recovery_api_repair as repair

    build = Mock(return_value='sha256:' + 'a' * 64)
    monkeypatch.setattr(host_promotion, 'build_reviewed_overlay', build)
    monkeypatch.setattr(host_promotion, 'source_commit', Mock(return_value=repair.PIN['commit']))
    backend = SimpleNamespace(policy={'primaryRecoveryApiRepair': repair.PIN,
                                      'tenantPilotCutover': {'fallback': {'commit': repair.PIN['parentCommit']}}},
                              inspect=Mock(return_value={'Image': repair.PIN['parentImage'], 'State': {'Running': False}}),
                              storage_budget=Mock(), run=Mock(return_value=repair.PIN['apiSha256']))
    record = {'activationRun': '44283427505', 'phase': 'ROLLING_BACK',
              'binding': {'fallbackImage': repair.PIN['parentImage']},
              'rollbackHealthFailure': {'reason': 'HEALTH_HTTP_REJECTED', 'httpStatus': 403}}
    proof = repair.prepare(backend, record)
    assert proof == {'image': 'sha256:' + 'a' * 64, 'commit': repair.PIN['commit'], 'apiSha256': repair.PIN['apiSha256']}
    assert repair.prepare(backend, {**record, 'recoveryApiRepair': proof}) == proof
    assert build.call_count == 1
    for invalid in ({'activationRun': 'different'}, {'phase': 'PILOT_ACTIVE'},
                    {'rollbackHealthFailure': {'reason': 'HEALTH_TIMEOUT'}},
                    {'recoveryApiRepair': {**proof, 'apiSha256': '0' * 64}}):
        with pytest.raises(Denied):
            repair.prepare(backend, {**record, **invalid})
    backend.inspect.return_value['State']['Running'] = True
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        repair.prepare(backend, record)
    assert build.call_count == 1


def test_api_repair_source_is_only_the_reviewed_transport_file():
    import hashlib
    import subprocess
    from tools.staging_automation import recovery_api_repair as repair
    from tools import enroll_staging_tenant_preview as enrollment

    repair.verify_source(lambda *args: subprocess.check_output(['git', *args]))
    archive = subprocess.check_output(['git', 'archive', '--format=tar', repair.PIN['commit']])
    assert hashlib.sha256(archive).hexdigest() == repair.PIN['archiveSha256']
    assert enrollment.API_REPAIR_PIN == repair.PIN


def test_recovery_api_overlay_preserves_original_journal_binding_and_blocks_activation(monkeypatch):
    from tools import staging_tenant_rehearsal
    from tools.staging_automation import recovery_api_repair as repair
    from tools.staging_automation.pilot_cutover import PilotCutover

    original = {'fallbackImage': repair.PIN['parentImage']}
    checkpoint = {'backupBatch': 'retained', 'backupReceiptSha256': 'f' * 64}
    record = {'phase': 'ROLLING_BACK', 'checkpoint': checkpoint, 'binding': original,
              'activationRun': '44283427505'}
    proof = {'image': 'sha256:' + 'a' * 64, 'commit': repair.PIN['commit'], 'apiSha256': repair.PIN['apiSha256']}
    transaction = object.__new__(PilotCutover)
    transaction.policy = {'primaryRecoveryApiRepair': repair.PIN}
    transaction.profile = {}
    transaction.backend = object()
    transaction.fallback = repair.PIN['parentImage']
    transaction.verify_checkpoint = Mock()
    transaction.load = lambda: record
    def save(value, phase, **evidence):
        record.update(phase=phase, **evidence)
        return dict(record)
    transaction.save = save
    def rollback(value):
        assert transaction.fallback == proof['image']
        assert transaction.original_fallback == repair.PIN['parentImage']
        assert value['binding'] == original
        return save(value, 'PILOT_ROLLED_BACK')
    transaction.rollback = rollback
    prepare = Mock(return_value=proof)
    monkeypatch.setattr(repair, 'prepare', prepare)
    monkeypatch.setattr(staging_tenant_rehearsal, 'startup_override',
                        lambda profile, policy, image, *, primary_only: {'image': image, 'primaryOnly': primary_only})
    result = transaction.run(recovery_only=True)
    assert result['state'] == 'PILOT_ROLLED_BACK' and result['recoveryVerified'] is True
    assert result['recoveryHostCommit'] == proof['commit'] and result['activationAuthorized'] is False
    assert record['binding'] == original and record['checkpoint'] == checkpoint
    assert transaction.fallback_override['primaryOnly'] is True
    with pytest.raises(Denied, match='RECOVERY_REQUIRES_OWNER'):
        transaction.run(recovery_only=False)
    assert prepare.call_count == 1


@pytest.mark.parametrize('bad_binding', [False, True])
def test_rollback_verifies_real_sealed_checkpoint_with_missing_envelope(checkpoint, monkeypatch, bad_binding):
    from tools import staging_tenant_rehearsal as rehearsal
    from tools.staging_automation.pilot_cutover import PilotCutover, digest

    root, preview, cohort, _ = checkpoint
    store = tenants.GuildTenantStore(primary_guild=1, primary_database=root / 'primary.sqlite',
                                     tenant_directory=root / 'tenants', additional_guilds=(2,))
    tx = object.__new__(PilotCutover)
    tx.profile = {'backupRoot': root}
    tx.policy = {'tenantPilot': cohort, 'tenantPilotActivation': {'commit': 'd' * 40}}
    tx.backend = object()
    tx.cohort = (1, 2)
    tx.candidate = 'sha256:' + 'e' * 64
    tx.baseline = 'sha256:' + 'b' * 64
    tx.candidate_override = {'services': {'gamerhq-staging': {'image': tx.candidate}}}
    tx.verify_checkpoint = lambda record, recovery: root / preview['backupBatch']
    tx.inspect = lambda: {'Id': 'f' * 64, 'Image': tx.candidate}
    binding = {'baselineHostCommit': 'd' * 40, 'baselineImage': tx.candidate,
               'startupOverrideSha256': digest(tx.candidate_override),
               'baselineAdmission': 'PILOT_ACTIVE', 'quiesced': True}
    actual = {**binding, **({'baselineHostCommit': 'a' * 40} if bad_binding else {})}
    # Actual retained receipt and metadata shape of retain_quiesced, not a mock verifier.
    captured = {**retain(store, root, root, binding=actual), 'quiesced': True}
    monkeypatch.setattr(rehearsal, 'retain_quiesced', lambda *args, **kwargs: captured)
    if bad_binding:
        with pytest.raises(ValueError, match='PILOT_CHECKPOINT_REJECTED'):
            tx.prove_rollback_compatibility({})
    else:
        assert tx.prove_rollback_compatibility({}) == {
            'state': 'DUAL_LOGICAL_CONTENT_UNCHANGED', 'backupBatch': captured['backupBatch'],
            'backupReceiptSha256': captured['backupReceiptSha256']}


@pytest.mark.parametrize('phase', ['ROLLING_BACK', 'PILOT_ROLLED_BACK'])
def test_terminal_recovery_reconfirms_running_fallback_without_stopping_or_recapture(phase):
    from tools.staging_automation.pilot_cutover import PilotCutover

    tx = object.__new__(PilotCutover)
    tx.active_upgrade = True
    tx.baseline = tx.fallback = 'sha256:' + 'b' * 64
    tx.candidate = 'sha256:' + 'c' * 64
    tx.inspect = lambda: {'Image': tx.fallback, 'State': {'Running': True}}
    tx.compose = Mock(side_effect=AssertionError('must not stop or recreate fallback'))
    tx.prove_rollback_compatibility = Mock(side_effect=AssertionError('must not recapture'))
    tx.confirm_fallback = Mock()
    tx.save = lambda record, phase, **kwargs: {**record, 'phase': phase, **kwargs}
    record = {'phase': phase, 'checkpoint': {}, 'candidateMayHaveStarted': True,
              'rollbackCompatibility': {'state': 'DUAL_LOGICAL_CONTENT_UNCHANGED'}}
    assert tx.rollback(record)['phase'] == 'PILOT_ROLLED_BACK'
    tx.confirm_fallback.assert_called_once_with(record)
    tx.compose.assert_not_called()
    tx.prove_rollback_compatibility.assert_not_called()


@pytest.mark.parametrize('count,slots,allowed', [
    (14, 4, True), (16, 4, True), (17, 4, False), (17, 3, True), (18, 3, False), (20, 3, False),
])
def test_rc6_backup_capacity_counts_incomplete_batches(tmp_path, monkeypatch, count, slots, allowed):
    monkeypatch.setattr('shutil.disk_usage', lambda p: SimpleNamespace(free=10 * 1024**3))
    from tools.staging_automation.pilot_activation import require_backup_capacity
    for i in range(count):
        (tmp_path / f'tenant-pilot-{i:08d}').mkdir()
    backend = SimpleNamespace(profile={'backupRoot': tmp_path, 'workRoot': tmp_path})
    if allowed:
        require_backup_capacity(backend, slots)
    else:
        with pytest.raises(Denied, match='DISK_BUDGET_REQUIRES_OWNER'):
            require_backup_capacity(backend, slots)
    assert len(list(tmp_path.iterdir())) == count


@pytest.mark.parametrize('generation_name', ['RC6_GENERATION', 'RC7_GENERATION'])
def test_rc6_prepare_capacity_rejection_precedes_capture(tmp_path, monkeypatch, generation_name):
    monkeypatch.setattr('shutil.disk_usage', lambda p: SimpleNamespace(free=10 * 1024**3))
    from tools.staging_automation import pilot_generation
    for i in range(17):
        (tmp_path / f'tenant-pilot-{i:08d}').mkdir()
    backend = SimpleNamespace(profile={'backupRoot': tmp_path, 'workRoot': tmp_path},
                              policy={'tenantPilotGeneration': getattr(pilot_generation, generation_name)},
                              _verify_tenant_pilot=Mock())
    with pytest.raises(Denied, match='DISK_BUDGET_REQUIRES_OWNER'):
        prepare_session(backend, 'image')
    backend._verify_tenant_pilot.assert_not_called()


@pytest.mark.parametrize('failure', ['capacity', 'permissions'])
@pytest.mark.parametrize('generation_name', ['RC6_GENERATION', 'RC7_GENERATION'])
def test_rc6_cutover_preflight_rejects_before_journal_and_stop(tmp_path, monkeypatch, failure, generation_name):
    import time
    from tools.staging_automation import pilot_activation, pilot_generation
    from tools import staging_tenant_rehearsal as rehearsal
    from tools.staging_automation.pilot_cutover import PilotCutover

    tx = object.__new__(PilotCutover)
    tx.policy = {'tenantPilotGeneration': getattr(pilot_generation, generation_name),
                 'tenantPilotActivation': {'commit': 'a' * 40}, 'tenantPilot': {}}
    tx.profile = {'backupRoot': tmp_path, 'workRoot': tmp_path}
    monkeypatch.setattr('shutil.disk_usage', lambda p: SimpleNamespace(free=10 * 1024**3))
    tx.baseline = 'baseline'
    tx.candidate = 'candidate'
    tx.cohort = (1, 2)
    tx.prepared = {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': 'a' * 40,
                   'gatewayStarted': False, 'activationAuthorized': False,
                   'containerRollbackRehearsal': 'PASS',
                   'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': int(time.time())}}
    tx.backend = SimpleNamespace(inspect=lambda: {'Id': 'container', 'Image': tx.baseline},
                                 health=lambda: {'state': 'HOST_READY'}, profile=tx.profile)
    tx.load = lambda: None
    tx.attest = Mock()
    tx.save = Mock(side_effect=AssertionError('must not write journal'))
    tx.compose = Mock(side_effect=AssertionError('must not stop'))
    monkeypatch.setattr(rehearsal, 'rehearsal_binding', lambda *args: {})
    monkeypatch.setattr(rehearsal, 'verify_activation_checkpoint', lambda *args, **kwargs: None)
    if failure == 'capacity':
        for i in range(18):
            (tmp_path / f'tenant-pilot-{i:08d}').mkdir()
        code = 'DISK_BUDGET_REQUIRES_OWNER'
        permission_check = Mock()
    else:
        code = 'PRIVILEGE_EXPANSION_REQUIRES_OWNER'
        permission_check = Mock(side_effect=Denied(code))
    monkeypatch.setattr(pilot_activation, 'require_candidate_permissions', permission_check)
    with pytest.raises(Denied, match=code):
        tx.run()
    tx.save.assert_not_called()
    tx.compose.assert_not_called()
    if failure == 'capacity':
        permission_check.assert_not_called()
    else:
        permission_check.assert_called_once_with(tx.backend, tx.candidate, tx.cohort)


@pytest.mark.parametrize('missing_guild', [None, 1, 2])
def test_candidate_permission_mask_applies_to_both_guilds(monkeypatch, missing_guild):
    import discord
    from hosts.gamerhq import skill_staging
    from tools.staging_automation.pilot_activation import require_candidate_permissions

    required = discord.Permissions(manage_messages=True, manage_guild=True, move_members=True).value
    backend = SimpleNamespace(profile={'stagingBotId': '90'}, policy={'tenantPilot': {}},
                              run=Mock(return_value=str(required)))
    def read(path, token):
        guild = int(path.split('/')[2])
        if path.endswith('/roles'):
            mask = 0 if guild == missing_guild else required
            return [{'id': str(guild), 'permissions': '0'}, {'id': '91', 'permissions': str(mask)}]
        if '/members/' in path:
            return {'roles': ['91']}
        return {'id': str(guild)}
    def verify(profile, *, read, approved_pilot, **kwargs):
        assert kwargs == {'read_only_artifacts': True, 'probe_storage': False}
        for g in approved_pilot:
            for suffix in ('', '/members/90', '/roles'):
                read(f'/guilds/{g}{suffix}', 'test-token')
    monkeypatch.setattr(skill_staging, 'discord_read', read)
    monkeypatch.setattr(skill_staging, 'verify_remote', verify)
    image = 'sha256:' + 'a' * 64
    if missing_guild is None:
        require_candidate_permissions(backend, image, (1, 2))
    else:
        with pytest.raises(Denied, match='PRIVILEGE_EXPANSION_REQUIRES_OWNER'):
            require_candidate_permissions(backend, image, (1, 2))
    args = backend.run.call_args.args[0]
    assert args[:8] == ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--read-only']
    assert image in args and '--env' not in args and 'test-token' not in str(args)


@pytest.mark.parametrize('which', ['backupRoot', 'workRoot'])
def test_rc6_backup_reservation_rejects_insufficient_disk(tmp_path, monkeypatch, which):
    from tools.staging_automation.pilot_activation import require_backup_capacity
    from tools.staging_tenant_rehearsal import (_MINIMUM_FREE_BYTES, _TENANT_DATABASE_LIMIT,
                                               _CONTAINER_SNAPSHOT_LIMIT)
    roots = {key: tmp_path / key for key in ('backupRoot', 'workRoot')}
    for root in roots.values():
        root.mkdir()
    required = _MINIMUM_FREE_BYTES + 5 * (_TENANT_DATABASE_LIMIT + _CONTAINER_SNAPSHOT_LIMIT)
    monkeypatch.setattr('shutil.disk_usage', lambda p: SimpleNamespace(free=required - 1 if p == roots[which] else required))
    with pytest.raises(Denied, match='DISK_BUDGET_REQUIRES_OWNER'):
        require_backup_capacity(SimpleNamespace(profile=roots), 4)
    monkeypatch.setattr('shutil.disk_usage', lambda p: SimpleNamespace(free=required))
    require_backup_capacity(SimpleNamespace(profile=roots), 4)


def test_retention_hard_limit_blocks_before_any_capture(tmp_path):
    from tools.staging_tenant_rehearsal import _RETAINED_BATCH_LIMIT
    assert _RETAINED_BATCH_LIMIT == 20
    for i in range(_RETAINED_BATCH_LIMIT):
        (tmp_path / f'tenant-pilot-{i:08d}').mkdir()
    with pytest.raises(PermissionError, match='retention limit reached'):
        retain(object(), tmp_path, tmp_path)
    assert len(list(tmp_path.iterdir())) == _RETAINED_BATCH_LIMIT


def rc6_repair_fixture():
    from tools import enroll_staging_rc6_repair as repair
    from tools.staging_automation.pilot_generation import RC6_GENERATION, RC6_PIN
    baseline = RC6_GENERATION['baselineImage']
    prepared = {'runId': '46674655263', 'generation': RC6_GENERATION['id'],
                'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': RC6_PIN['commit'],
                'candidateImage': 'sha256:022d37d7bdbb8a27337c7d74eb52a56cdf213ae4a1097b4f23779617e69b5b87',
                'fallbackImage': baseline, 'activationAuthorized': False, 'gatewayStarted': False,
                'containerRollbackRehearsal': 'PASS', 'fallbackRollbackRehearsal': 'PASS'}
    state = {'pilotGeneration': RC6_GENERATION['id'], 'approvedImage': baseline,
             'enabled': True, 'bootstrapVerified': True, 'recoveryRequired': False,
             'tenantPilotActivationPrepared': prepared}
    policy = {'tenantPilotGeneration': RC6_GENERATION, 'tenantPilotActivation': RC6_PIN}
    journal = {'phase': 'PILOT_ROLLED_BACK', 'activationRun': repair.RUN, 'candidateMayHaveStarted': True,
               'binding': {'generation': RC6_GENERATION['id'], 'baselineImage': baseline,
                           'candidateImage': prepared['candidateImage'], 'fallbackImage': baseline,
                           'preparedSha256': repair.canonical(prepared)},
               'checkpoint': {'backupBatch': 'tenant-pilot-vt5fbj5s',
                              'backupReceiptSha256': 'e248776ec0cb00299172a2cd6c68f6344330093e3c0e17f379f1e05a454ad983'},
               'rollbackCompatibility': {'state': 'DUAL_LOGICAL_CONTENT_UNCHANGED', 'backupBatch': 'tenant-pilot-p7dgrrmh',
                                         'backupReceiptSha256': '6e747c30ecb07772f201514c20462ea1f35b761ce9e414623d3730c58d5065cd'}}
    return state, policy, journal


@pytest.mark.parametrize('change', [None, 'latch', 'phase', 'proof', 'checkpoint', 'prepare', 'image'])
def test_rc6_repair_requires_exact_recovered_incident(change):
    import copy
    from tools import enroll_staging_rc6_repair as repair
    state, policy, journal = rc6_repair_fixture()
    if change == 'latch':
        state['recoveryRequired'] = True
    elif change == 'phase':
        journal['phase'] = 'ROLLING_BACK'
    elif change == 'proof':
        journal['rollbackCompatibility']['backupReceiptSha256'] = 'a' * 64
    elif change == 'checkpoint':
        journal['checkpoint']['backupReceiptSha256'] = 'a' * 64
    elif change == 'prepare':
        state['tenantPilotActivationPrepared']['runId'] = '123'
    elif change == 'image':
        state['tenantPilotActivationPrepared']['candidateImage'] = 'sha256:' + 'a' * 64
    before = copy.deepcopy((state, policy, journal))
    if change:
        with pytest.raises(ValueError):
            repair.retry_evidence(state, policy, journal)
    else:
        assert repair.retry_evidence(state, policy, journal) == state['tenantPilotActivationPrepared']
    assert (state, policy, journal) == before


def test_rc6_repair_archives_terminal_journal_and_resumes(tmp_path):
    from pathlib import Path
    from tools import enroll_staging_rc6_repair as repair
    original, archive = tmp_path / 'journal.json', tmp_path / 'archive.json'
    raw = b'original exact evidence'
    original.write_bytes(raw)
    repair.archive_journal(original, archive, raw, Path.read_bytes)
    assert not original.exists() and archive.read_bytes() == raw
    repair.archive_journal(original, archive, raw, Path.read_bytes)
    assert archive.read_bytes() == raw
    original.write_bytes(b'new journal')
    with pytest.raises(ValueError, match='ARCHIVE_CHANGED'):
        repair.archive_journal(original, archive, raw, Path.read_bytes)
    assert original.read_bytes() == b'new journal' and archive.read_bytes() == raw


def test_rc6_repair_copy_only_replaces_reviewed_bytes(tmp_path):
    from pathlib import Path
    from tools import enroll_staging_rc6_repair as repair
    previous, target = tmp_path / 'previous', tmp_path / 'target'
    previous.mkdir()
    (previous / 'modules').mkdir()
    (previous / 'modules' / 'reviewed.py').write_bytes(b'old')
    (previous / 'unchanged.py').write_bytes(b'protected')
    def directory(path, gid=None):
        if gid is not None:
            path.mkdir(exist_ok=True)
        assert path.is_dir() and not path.is_symlink()
    helper = SimpleNamespace(directory=directory, checked=Path.read_bytes,
                             atomic=lambda p, body, gid: p.write_bytes(body))
    old, new = {'modules/reviewed.py': b'old'}, {'modules/reviewed.py': b'new'}
    repair.copy_revision(previous, target, helper, 0, old, new)
    repair.copy_revision(previous, target, helper, 0, old, new)
    assert (target / 'modules' / 'reviewed.py').read_bytes() == b'new'
    assert (target / 'unchanged.py').read_bytes() == b'protected'
    assert (previous / 'modules' / 'reviewed.py').read_bytes() == b'old'
    (target / 'unexpected.py').write_bytes(b'x')
    with pytest.raises(ValueError, match='UNEXPECTED_REVISION_FILES'):
        repair.copy_revision(previous, target, helper, 0, old, new)


def test_rc11_prepare_preflights_exact_inputs_before_backup(monkeypatch):
    from tools.staging_automation import pilot_activation as activation, pilot_generation as generation, shallow_packages as shallow
    backend = SimpleNamespace(policy={'tenantPilotGeneration': generation.RC11_GENERATION},
        inspect=Mock(return_value={'Image': generation.RC11_BASELINE_IMAGE}),
        health=Mock(return_value={'state': 'HOST_READY'}),
        _verify_tenant_pilot=Mock(return_value={'state': 'CHECKPOINT_NOT_READY'}))
    capacity = Mock()
    monkeypatch.setattr(activation, 'require_backup_capacity', capacity)
    inputs = Mock(side_effect=Denied('IMMUTABLE_RELEASE_CHANGED'))
    monkeypatch.setattr(shallow, 'preflight_public_inputs', inputs)
    package = Mock()
    monkeypatch.setattr(shallow, 'verify_skill_image', package)
    with pytest.raises(Denied, match='IMMUTABLE_RELEASE_CHANGED'):
        prepare_session(backend, generation.RC11_BASELINE_IMAGE)
    capacity.assert_called_once_with(backend, 4)
    inputs.assert_called_once_with(backend, shallow.PUBLIC_PIN)
    package.assert_not_called()
    backend._verify_tenant_pilot.assert_not_called()
    inputs.side_effect = None
    assert prepare_session(backend, generation.RC11_BASELINE_IMAGE) == {'state': 'CHECKPOINT_NOT_READY'}
    package.assert_called_once_with(backend, generation.RC11_BASELINE_IMAGE)
    backend._verify_tenant_pilot.assert_called_once_with(expected_image=generation.RC11_BASELINE_IMAGE)


def test_rc11_prepared_state_requires_both_exact_proofs(monkeypatch):
    from tools.staging_automation import pilot_generation as generation, shallow_packages as shallow
    from test_staging_shallow_packages import package_proof
    proof = package_proof()
    receipt = 'b' * 64
    evidence = {**proof, 'state': 'PILOT_ACTIVATION_PREPARED',
        'candidateCommit': generation.RC11_PIN['commit'], 'activationAuthorized': False,
        'gatewayStarted': False, 'containerRollbackRehearsal': 'PASS',
        'preview': {'state': 'PILOT_PREVIEW_VERIFIED', 'verifiedAt': 100, 'backupReceiptSha256': receipt},
        'restoreStartupRehearsal': {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
            'candidateImage': proof['candidateImage'], 'fallbackImage': shallow.BASELINE_IMAGE,
            'backupReceiptSha256': receipt, 'tenantCount': 2, 'candidateVersion': '0.1.4',
            'fallbackVersion': '0.1.4', 'gatewayStarted': False, 'schedulerStarted': False}}
    assert preparation_state(evidence, generation.RC11_PIN, 101) == 'FRESH'
    for key in ('packageQualification', 'restoreStartupRehearsal'):
        invalid = dict(evidence)
        del invalid[key]
        assert preparation_state(invalid, generation.RC11_PIN, 101) == 'REJECTED'
    assert preparation_state(evidence, generation.RC11_PIN, 3701) == 'EXPIRED'
