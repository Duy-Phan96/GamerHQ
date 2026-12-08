"""Offline-only RC10 package qualification building block.

No enrollment, policy mutation, profile replacement, DB access or activation.
The future protected caller must bind the overlay and this result to its exact
candidate, backup and rollback journal before authorizing a cutover.
"""
import json
import os
from pathlib import Path

from hosts.gamerhq.skill_artifacts import verify_wheel
from hosts.gamerhq.skill_deployment_docker import DockerSkillDeployment, IMAGE

from .host_promotion import source_commit
from .policy import Denied

CANDIDATE_COMMIT = 'bfd25676fd04c16fdaa213f5a935caf88cf2c7d2'
SDK_VERSION = '0.3.2'
SDK_SHA256 = 'afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f'
SKILL_VERSION = '0.1.4'
SKILL_SHA256 = 'df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68'
SKILL_COMMIT = '548f78e57c1a7bc8a4ec2811e9c7f452ac094b30'
CAPABILITIES = ('storage.skill', 'storage.atomic', 'scheduler.jobs', 'discord.resources.manage')
SDK_FILENAME = f'gamerhq_skill_sdk-{SDK_VERSION}-py3-none-any.whl'
SKILL_FILENAME = f'gamerhq_skill_event_manager-{SKILL_VERSION}-py3-none-any.whl'

# Independently verify the installed SDK distribution as well as the Skill,
# whose wheel contents are already checked by the existing skill_image_probe.
SDK_PROBE = """
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import sys
wheel = Path(sys.argv[1])
dist = distribution('gamerhq-skill-sdk')
if dist.version != sys.argv[2] or sha256(wheel.read_bytes()).hexdigest() != sys.argv[3]:
    raise ValueError('SDK identity mismatch')
with ZipFile(wheel) as archive:
    for name in archive.namelist():
        if name.endswith('/') or name.endswith('.dist-info/RECORD'):
            continue
        path = dist.locate_file(name)
        if not path.is_file() or path.read_bytes() != archive.read(name):
            raise ValueError('SDK installed bytes mismatch')
print('PASS')
"""


SDK_COMMIT = '00d1fd30141b7bd8f1fe52d33d4ac8ac4000ef67'


def reviewed_descriptors():
    common = {'sourceReviewed': True, 'allowPrerelease': True}
    sdk = {**common, 'repository': 'Duy-Phan96/GamerHQ',
           'distribution': 'gamerhq-skill-sdk', 'version': SDK_VERSION,
           'tag': 'skill-sdk-v' + SDK_VERSION, 'reviewedCommit': SDK_COMMIT,
           'sha256': SDK_SHA256}
    skill = {**common, 'repository': 'Duy-Phan96/gamerhq-skill-event-manager',
             'distribution': 'gamerhq-skill-event-manager', 'version': SKILL_VERSION,
             'tag': 'v' + SKILL_VERSION, 'reviewedCommit': SKILL_COMMIT,
             'sha256': SKILL_SHA256, 'skillId': 'event-manager',
             'runtimeApi': '1', 'capabilities': list(CAPABILITIES),
             'migrationMode': 'backward-compatible'}
    return sdk, skill


def fetch_rc10_packages(profile):
    """Protected prepare intake: preserve baseline descriptors and existing bytes."""
    from hosts.gamerhq.skill_release_artifacts import fetch_release
    from tools.staging_configuration import descriptor
    if profile.get('environment') != 'staging':
        raise Denied('OPERATION_NOT_ALLOWED')
    root = Path(profile['artifactRoot'])
    if root.is_symlink() or not root.is_dir():
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    sdk, skill = reviewed_descriptors()
    trusted = profile['trustedRepositories']
    if (any(item['repository'] not in trusted for item in (sdk, skill))
            or set(profile['approvedCapabilities'].get('event-manager', [])) != set(CAPABILITIES)):
        raise Denied('OPERATION_NOT_ALLOWED')
    # Existing fetch_release checks reviewed tag, publisher checksum and wheel
    # bytes; only the fixed new wheel names can be created. No profile writes.
    try:
        for item, is_sdk in ((sdk, True), (skill, False)):
            fetch_release(descriptor(item, sdk=is_sdk), artifact_root=root,
                          trusted_repositories=trusted,
                          token=os.environ.get(profile['releaseTokenEnv']))
        return package_paths(profile)
    except (OSError, ValueError, KeyError) as error:
        raise Denied('IMMUTABLE_RELEASE_CHANGED') from None


def package_paths(profile):
    """Use only the two fixed names beneath the existing protected artifact root."""
    root = Path(profile['artifactRoot']).resolve(strict=True)
    wheels = (root / SDK_FILENAME, root / SKILL_FILENAME)
    for wheel in wheels:
        if wheel.is_symlink() or not wheel.is_file() or wheel.resolve(strict=True).parent != root:
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
    for wheel, distribution, version, digest in (
        (wheels[0], 'gamerhq-skill-sdk', SDK_VERSION, SDK_SHA256),
        (wheels[1], 'gamerhq-skill-event-manager', SKILL_VERSION, SKILL_SHA256),
    ):
        verify_wheel(wheel, distribution=distribution, version=version, sha256=digest)
    return wheels


def stage_rc10_packages(backend, overlay):
    """Build and probe only. Never call Docker stop/activate or a live Skill API."""
    profile = backend.profile
    if profile.get('environment') != 'staging':
        raise Denied('OPERATION_NOT_ALLOWED')
    if not IMAGE.fullmatch(overlay) or source_commit(backend, overlay) != CANDIDATE_COMMIT:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    sdk, skill = package_paths(profile)
    release = {'skillId': 'event-manager', 'distribution': 'gamerhq-skill-event-manager',
               'version': SKILL_VERSION, 'sha256': SKILL_SHA256,
               'reviewedCommit': SKILL_COMMIT, 'capabilities': list(CAPABILITIES)}
    docker = DockerSkillDeployment(base_image=overlay, sdk_wheel=sdk, sdk_version=SDK_VERSION,
        sdk_sha256=SDK_SHA256, compose_file=profile['composeFile'], service=profile['service'],
        container=profile['container'], work_root=profile['workRoot'],
        run=lambda args: backend.run(args, timeout=600))
    result = docker.stage(release=release, wheel=skill, deployment_id='rc10-package-qualification')
    image = result.get('image', '')
    if (not IMAGE.fullmatch(image) or result.get('healthy') is not True
            or result.get('isolated') is not True or result.get('gatewayStarted') is not False
            or result.get('artifactSha256') != SKILL_SHA256 or result.get('runtimeApi') != '1'
            or sorted(result.get('capabilities', [])) != sorted(CAPABILITIES)
            or source_commit(backend, image) != CANDIDATE_COMMIT):
        raise Denied('OFFLINE_PROBE_FAILED')
    verify_candidate_sdk(backend, image)
    return {'state': 'RC10_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': image,
            'candidateCommit': CANDIDATE_COMMIT, 'sdkVersion': SDK_VERSION,
            'sdkSha256': SDK_SHA256, 'skillVersion': SKILL_VERSION, 'skillSha256': SKILL_SHA256,
            'gatewayStarted': False, 'activationAuthorized': False}

def build_rc10_candidate(backend, baseline, pin, baseline_commit, compatibility):
    """Build reviewed Host and both wheels in one layer on the RC9 image."""
    import hashlib
    import shutil
    from .host_promotion import build_reviewed_overlay
    from .pilot_generation import RC10_BASELINE_IMAGE, RC10_PIN
    if (backend.profile.get('environment') != 'staging'
            or baseline != RC10_BASELINE_IMAGE or baseline_commit != SOURCE_BASELINE
            or any(pin.get(k) != v for k, v in RC10_PIN.items())):
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    sdk, skill = package_paths(backend.profile)

    def layers(image):
        result = json.loads(backend.run(['docker', 'image', 'inspect',
                                        '--format', '{{json .RootFS.Layers}}', image]))
        if not isinstance(result, list) or not result or not all(isinstance(x, str) and IMAGE.fullmatch(x) for x in result):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        return result

    base_layers = layers(baseline)
    alias = 'gamerhq-host-promotion-base:' + baseline.split(':')[-1]

    class CombinedBuilder:
        profile = backend.profile

        def run(self, args, timeout=30, **kwargs):
            if args[:2] == ['docker', 'build']:
                context = Path(args[-1])
                dockerfile = context / 'Dockerfile'
                if (args != ['docker', 'build', '--network', 'none', '--iidfile',
                             str(context.parent / 'image-id'), str(context)]
                        or dockerfile.read_text() != (
                            f'FROM {alias}\nCOPY --chown=10001:10001 application/ /app/\n'
                            f'LABEL org.opencontainers.image.revision={CANDIDATE_COMMIT}\nUSER 10001:10001\n')
                        or not (context / 'application').is_dir()):
                    raise Denied('IMMUTABLE_RELEASE_CHANGED')
                wheels = context / 'wheels'
                wheels.mkdir()
                for wheel, digest in ((sdk, SDK_SHA256), (skill, SKILL_SHA256)):
                    target = wheels / wheel.name
                    shutil.copyfile(wheel, target)
                    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                        raise Denied('IMMUTABLE_RELEASE_CHANGED')
                dockerfile.write_text(
                    f'FROM {alias}\nUSER root\n'
                    'RUN --mount=type=bind,source=.,target=/mnt/rc10,readonly '
                    'cp -a /mnt/rc10/application/. /app/ '
                    '&& chown -R 10001:10001 /app '
                    '&& mkdir -p /opt/skill-release '
                    f'&& install -m 0644 -o 10001 -g 10001 /mnt/rc10/wheels/{SDK_FILENAME} /opt/skill-release/{SDK_FILENAME} '
                    f'&& install -m 0644 -o 10001 -g 10001 /mnt/rc10/wheels/{SKILL_FILENAME} /opt/skill-release/{SKILL_FILENAME} '
                    '&& python -m pip install --no-index --no-deps --no-cache-dir --force-reinstall '
                    f'/opt/skill-release/{SDK_FILENAME} /opt/skill-release/{SKILL_FILENAME} '
                    '&& python -m pip check\n'
                    f'LABEL org.opencontainers.image.revision={CANDIDATE_COMMIT}\n'
                    'USER 10001:10001\n', encoding='utf-8')
            return backend.run(args, timeout=timeout, **kwargs)

    image = build_reviewed_overlay(CombinedBuilder(), baseline, pin['commit'],
                                   pin['archiveSha256'], baseline_commit, compatibility)
    candidate_layers = layers(image)
    if candidate_layers[:-1] != base_layers or len(candidate_layers) != len(base_layers) + 1:
        raise Denied('OFFLINE_PROBE_FAILED')
    proof = {'state': 'RC10_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': image,
             'candidateCommit': CANDIDATE_COMMIT, 'sdkVersion': SDK_VERSION,
             'sdkSha256': SDK_SHA256, 'skillVersion': SKILL_VERSION,
             'skillSha256': SKILL_SHA256, 'gatewayStarted': False,
             'activationAuthorized': False}
    verify_candidate_image(backend, {'candidateImage': image, 'packageQualification': proof})
    return proof


# Direct tree comparison (not the merge-base comparison used by PR views).
SOURCE_BASELINE = '3c8a728823566915228bf732e9140d384f812ee8'
SOURCE_CHANGES = (
    '.github/workflows/skill-sdk-release.yml', '.github/workflows/tests.yml',
    'CHANGELOG.md', 'VERSION', 'cogs/event_attendance.py', 'cogs/event_manager.py',
    'cogs/event_navigation.py', 'docs/LFG_EVENTS.md',
    'docs/development/GAMERHQ_PRODUCT_ROADMAP.md',
    'docs/development/LAUNCH_INCIDENT_LEARNING.md',
    'docs/development/RC10_RELEASE_SNAPSHOT.md', 'docs/development/RC9_RELEASE_SNAPSHOT.md',
    'docs/skills/README.md', 'hosts/gamerhq/skill_resources.py', 'pyproject.toml',
    'services/my_event_channels.py', 'skill_runtime/contracts/context.py',
    'tests/test_event_skill_discord.py', 'tests/test_event_skill_end_to_end.py',
    'tests/test_my_event_channels.py', 'tests/test_skill_managed_resources.py',
    'tests/test_skill_sdk_packaging.py', 'tools/skill_stage_smoke.py',
)


def verify_rc10_source_delta(git, baseline, candidate):
    if (baseline, candidate) != (SOURCE_BASELINE, CANDIDATE_COMMIT):
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    paths = ('requirements.txt', 'requirements.lock', 'requirements-skills.lock',
             'Dockerfile', 'database', 'skills', 'bot.py', 'config.py',
             'release_info.py', '.env.example', 'data/games_seed.json',
             'data/game_catalog_expansion.json')
    for path in paths:
        if git('rev-parse', baseline + ':' + path) != git('rev-parse', candidate + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')
    if tuple(git('diff', '--no-renames', '--name-only', baseline, candidate, '--').decode().splitlines()) != SOURCE_CHANGES:
        raise Denied('MIGRATION_REQUIRES_OWNER')
    if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, candidate, '--').decode().splitlines() != [
            'docs/development/RC9_RELEASE_SNAPSHOT.md']:
        raise Denied('MIGRATION_REQUIRES_OWNER')


def verify_prepared_packages(evidence):
    proof = evidence.get('packageQualification')
    if (not isinstance(proof, dict)
            or not isinstance(evidence.get('candidateImage'), str)
            or not IMAGE.fullmatch(evidence['candidateImage'])
            or proof.get('gatewayStarted') is not False
            or proof.get('activationAuthorized') is not False
            or proof != {'state': 'RC10_PACKAGES_OFFLINE_VERIFIED',
                         'candidateImage': evidence['candidateImage'],
                         'candidateCommit': CANDIDATE_COMMIT, 'sdkVersion': SDK_VERSION,
                         'sdkSha256': SDK_SHA256, 'skillVersion': SKILL_VERSION,
                         'skillSha256': SKILL_SHA256,
                         'gatewayStarted': False, 'activationAuthorized': False}):
        raise Denied('PILOT_CHECKPOINT_REJECTED')


def verify_candidate_sdk(backend, image):
    if not isinstance(image, str) or not IMAGE.fullmatch(image):
        raise Denied('OFFLINE_PROBE_FAILED')
    probe = ['docker', 'run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges:true', '--user', '10001:10001', '--memory', '128m',
        '--pids-limit', '32', '--entrypoint', 'python', image, '-I', '-B', '-c', SDK_PROBE,
        '/opt/skill-release/' + SDK_FILENAME, SDK_VERSION, SDK_SHA256]
    if backend.run(probe, timeout=60).strip() != 'PASS':
        raise Denied('OFFLINE_PROBE_FAILED')


def verify_candidate_image(backend, evidence):
    """Re-attest immutable candidate bytes before a future protected start."""
    verify_prepared_packages(evidence)
    image = evidence['candidateImage']
    if backend.profile.get('environment') != 'staging':
        raise Denied('OPERATION_NOT_ALLOWED')
    if source_commit(backend, image) != CANDIDATE_COMMIT:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    verify_candidate_sdk(backend, image)
    argv = ['docker', 'run', '--rm', '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
            '--user', '10001:10001', '--memory', '128m', '--pids-limit', '32',
            '--tmpfs', '/tmp:rw,noexec,nosuid,size=32m', '--entrypoint', 'python',
            image, '-m', 'tools.skill_image_probe', '--skill-id', 'event-manager',
            '--distribution', 'gamerhq-skill-event-manager', '--version', SKILL_VERSION,
            '--sha256', SKILL_SHA256, '--wheel', '/opt/skill-release/' + SKILL_FILENAME]
    try:
        result = json.loads(backend.run(argv, timeout=60))
    except (ValueError, TypeError):
        raise Denied('OFFLINE_PROBE_FAILED') from None
    if (not isinstance(result, dict) or result.get('healthy') is not True
            or result.get('gatewayStarted') is not False
            or result.get('artifactSha256') != SKILL_SHA256
            or result.get('runtimeApi') != '1'
            or sorted(result.get('capabilities', [])) != sorted(CAPABILITIES)):
        raise Denied('OFFLINE_PROBE_FAILED')


def require_runtime_package(backend, image, evidence, retained, runtime):
    """Image-specific confirmation; baseline/fallback still requires old release."""
    from .host_promotion import require_baseline_skill, require_runtime_lifecycle
    from .pilot_generation import RC10_BASELINE_IMAGE
    verify_prepared_packages(evidence)
    if image == evidence['candidateImage']:
        if runtime.get('version') != SKILL_VERSION:
            raise Denied('VERSION_REQUIRES_OWNER')
        verify_candidate_image(backend, evidence)
    elif image == RC10_BASELINE_IMAGE:
        release = json.loads(Path(backend.profile['releaseFile']).read_bytes())
        require_baseline_skill(release, runtime.get('version'))
    else:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    require_runtime_lifecycle(retained, runtime)


# Exercise actual installed Skill registration and manager start on a streamed
# copy of each sealed tenant snapshot. No live mounts, secrets, Gateway, or
# scheduler tick. Discord permission and resource reconciliation are separate
# live acceptance gates; this is deliberately not a full Discord startup.
RESTORE_PROBE = r"""
import asyncio, json, os, shutil, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, '/app')
from database import db
from database.tenants import GuildTenantStore
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from hosts.gamerhq.skill_packages import load_external_skill_packages
import sqlite3
from contextlib import closing
from tools.staging_automation.policy import Denied
# RETENTION_HELPER

guild, primary = map(int, sys.argv[1:3])
version = sys.argv[3]
with tempfile.TemporaryDirectory(dir='/tmp', prefix='rc10-restore-') as scratch:
    root = Path(scratch)
    path = root / (str(guild) + '.sqlite')
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as output:
        shutil.copyfileobj(sys.stdin.buffer, output, length=1024*1024)
    store = GuildTenantStore(primary_guild=primary,
        primary_database=root / (str(primary) + '.sqlite'),
        tenant_directory=root,
        additional_guilds=() if guild == primary else (guild,))
    with store.scope(guild):
        db.verify_pilot_schema()
        before = retained_state(path, guild, require_event_manager=guild == primary)
        member = SimpleNamespace(id=guild)
        bot = SimpleNamespace(guilds=[member], get_guild=lambda i: member if i == guild else None)
        runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ('event-manager',))
        assert runtime.registry.get('event-manager').manifest.version == version

        async def exercise():
            await runtime.register_all()
            enabled = bool(before['installed'] and before['installed'][2])
            assert await runtime.state.is_enabled(guild_id=guild, skill_id='event-manager') == enabled
            started = await runtime.manager.start(guild_id=guild, skill_id='event-manager')
            assert started == enabled
            assert runtime.manager.is_running(guild_id=guild, skill_id='event-manager') == enabled
            assert not await runtime.manager.start(guild_id=guild, skill_id='event-manager')
        asyncio.run(exercise())
        require_retained(before, retained_state(path, guild, require_event_manager=guild == primary))
        db.verify_pilot_schema()
print(json.dumps({'state':'PASS','version':version,'gatewayStarted':False,'schedulerStarted':False}))
"""


def rehearse_restored_tenants(backend, candidate, fallback, preview, *, run=None):
    """Preserve the exact RC10 restore contract and its RC9 fallback."""
    from .pilot_generation import RC10_BASELINE_IMAGE
    from .host_promotion import BASELINE_SKILL_VERSION
    return _rehearse_restored_tenants(backend, candidate, fallback, preview,
        expected_fallback=RC10_BASELINE_IMAGE, fallback_version=BASELINE_SKILL_VERSION, run=run)


def _rehearse_restored_tenants(backend, candidate, fallback, preview, *, expected_fallback, fallback_version, candidate_version=SKILL_VERSION, run=None):
    """Shared sealed-copy probe; only reviewed generation wrappers choose pins."""
    import hashlib
    import re
    import subprocess
    from .pilot_generation import COHORT
    from .host_promotion import retained_state, require_retained
    import inspect
    probe = RESTORE_PROBE.replace('# RETENTION_HELPER', inspect.getsource(retained_state) + '\n' + inspect.getsource(require_retained))
    if (backend.profile.get('environment') != 'staging'
            or backend.policy.get('tenantPilot') != COHORT
            or not isinstance(candidate, str) or not IMAGE.fullmatch(candidate)
            or candidate == fallback or fallback != expected_fallback):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    batch = preview.get('backupBatch', '')
    if not isinstance(batch, str) or not re.fullmatch(r'tenant-pilot-[a-z0-9_]{8}', batch):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    root = Path(backend.profile['backupRoot']) / batch
    primary = str(backend.profile['stagingGuildId'])
    rows = preview.get('tenantRestores')
    # retain() returns a tuple before the protected response is JSON encoded.
    # A resumed/owner-local receipt supplies a list. Both must match the seal.
    if (not isinstance(rows, (tuple, list)) or len(rows) != 2 or
            any(not isinstance(row, dict) for row in rows) or
            {str(row.get('guildId')) for row in rows} != set(COHORT['guildIds'])
            or primary != COHORT['guildIds'][0]):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    try:
        manifest = root / 'verified.json'
        if root.is_symlink() or manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 16384:
            raise ValueError('invalid seal')
        raw = manifest.read_bytes()
        seal = json.loads(raw)
        if (hashlib.sha256(raw).hexdigest() != preview.get('backupReceiptSha256')
                or seal.get('schemaVersion') != 1
                or seal.get('rollbackRehearsal') != 'ACTIVE_PILOT_PASS'
                or seal.get('tenants') != list(rows)):
            raise ValueError('seal mismatch')
    except (OSError, ValueError, AttributeError):
        raise Denied('PILOT_CHECKPOINT_REJECTED') from None
    runner = run or subprocess.run
    for row in rows:
        guild = str(row['guildId'])
        path = root / (guild + '.sqlite')
        expected = row.get('backupSha256', '')
        if (root.is_symlink() or path.is_symlink() or not path.is_file()
                or row.get('restore') != 'PASS'
                or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)
                or not 0 < path.stat().st_size <= (256 if guild == primary else 16) * 1024**2):
            raise Denied('PILOT_CHECKPOINT_REJECTED')
        for image, version in ((candidate, candidate_version), (fallback, fallback_version)):
            argv = ['docker', 'run', '--rm', '--interactive', '--pull', 'never',
                    '--network', 'none', '--read-only', '--log-driver', 'none',
                    '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                    '--user', '10001:10001', '--memory', '512m', '--cpus', '0.5',
                    '--pids-limit', '32', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=320m,mode=1777',
                    '--entrypoint', 'python', image, '-I', '-B', '-c', probe,
                    guild, primary, version]
            try:
                with path.open('rb') as stream:
                    checksum = hashlib.sha256()
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        checksum.update(chunk)
                    if checksum.hexdigest() != expected:
                        raise Denied('PILOT_CHECKPOINT_REJECTED')
                    stream.seek(0)
                    result = runner(argv, stdin=stream, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=90, check=True)
                if len(result.stdout) > 1024:
                    raise ValueError('oversized response')
                proof = json.loads(result.stdout)
                if (proof != {'state': 'PASS', 'version': version, 'gatewayStarted': False,
                              'schedulerStarted': False} or proof.get('gatewayStarted') is not False
                        or proof.get('schedulerStarted') is not False):
                    raise ValueError('restore proof mismatch')
            except (OSError, ValueError, subprocess.SubprocessError):
                raise Denied('OFFLINE_PROBE_FAILED') from None
    return {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS', 'candidateImage': candidate,
            'fallbackImage': fallback, 'backupReceiptSha256': preview['backupReceiptSha256'],
            'tenantCount': 2, 'candidateVersion': candidate_version,
            'fallbackVersion': fallback_version, 'gatewayStarted': False,
            'schedulerStarted': False}


def verify_restore_rehearsal(prepared):
    from .pilot_generation import RC10_BASELINE_IMAGE
    from .host_promotion import BASELINE_SKILL_VERSION
    _verify_restore_rehearsal(prepared, expected_fallback=RC10_BASELINE_IMAGE,
                              fallback_version=BASELINE_SKILL_VERSION)


def _verify_restore_rehearsal(prepared, *, expected_fallback, fallback_version, candidate_version=SKILL_VERSION):
    proof = prepared.get('restoreStartupRehearsal')
    preview = prepared.get('preview')
    if (not isinstance(proof, dict) or not isinstance(preview, dict)
            or not isinstance(preview.get('backupReceiptSha256'), str)
            or proof != {'state': 'DUAL_TENANT_SKILL_RESTORE_PASS',
                         'candidateImage': prepared.get('candidateImage'),
                         'fallbackImage': expected_fallback,
                         'backupReceiptSha256': preview['backupReceiptSha256'],
                         'tenantCount': 2, 'candidateVersion': candidate_version,
                         'fallbackVersion': fallback_version,
                         'gatewayStarted': False, 'schedulerStarted': False}
            or proof.get('gatewayStarted') is not False
            or proof.get('schedulerStarted') is not False):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
