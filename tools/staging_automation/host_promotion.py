"""Owner-pinned Host overlay using the existing staged deployment controller.

Never replaces the trusted worker, its dependencies, SSH policy or credentials.
The current immutable image supplies unchanged dependencies and the installed
Skill. Only exact, checksum-bound Git application source is overlaid.
"""
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
import sqlite3
import subprocess
import tarfile
import tempfile
from contextlib import closing

from .deployment import SkillUpdateController, application_fingerprint
from .policy import Denied

COMMIT = '6734b756685d90de8e56ddc299560ec13625300e'
ARCHIVE_SHA256 = '5f22a55a8d13d8a48fcb040d308bba240ba8d805939d9b51017a5f26efb368eb'
BASELINE = '89709625d9ea0c74c2b731436d1d13c9dcb453c4'
CI_RUN = '42834032907'
BASELINE_SKILL_VERSION = '0.1.2'
BASELINE_SKILL_COMMIT = '41a7d968852453d815a52f2f03e4ccac7e93eff9'
BASELINE_SKILL_SHA256 = '84121ae4e48c151ec9060faec70e1d262b3c961629c8cdaa535afcba96788465'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
DIRECTORIES = ('cogs', 'skill_runtime', 'hosts', 'skills', 'services', 'database', 'tools')
FILES = ('bot.py', 'config.py', 'release_info.py', 'VERSION', 'CHANGELOG.md', '.env.example',
         'data/games_seed.json', 'data/game_catalog_expansion.json')
COMPATIBILITY = ('requirements.txt', 'requirements.lock', 'requirements-skills.lock', 'pyproject.toml',
                 'database', 'skill_runtime', 'skills', 'hosts', 'data/games_seed.json')
REVIEWED_HOST_CHANGES = frozenset({
    'cogs/server_management.py', 'services/managed_message_service.py',
    'services/server_configuration_preview.py', 'services/server_operations.py',
    'tests/test_onboarding.py', 'tests/test_server_configuration_preview.py',
    'tests/test_server_operations.py',
})


def verify_compatibility(git):
    for path in COMPATIBILITY:
        if git('rev-parse', BASELINE + ':' + path) != git('rev-parse', COMMIT + ':' + path):
            raise Denied('MIGRATION_REQUIRES_OWNER')
    changed = git('diff', '--no-renames', '--name-only', '-z', BASELINE, COMMIT, '--')
    if frozenset(changed.decode().rstrip('\0').split('\0')) != REVIEWED_HOST_CHANGES:
        raise Denied('MIGRATION_REQUIRES_OWNER')

def extract_application(archive, destination):
    """No links, special files or runtime/configuration mounts in the build context."""
    total = 0
    with tarfile.open(archive) as source:
        for member in source:
            path = PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or '\\' in member.name or ':' in member.name:
                raise Denied('PAYLOAD_REJECTED')
            selected = member.name in FILES or path.parts[0] in DIRECTORIES
            if not selected:
                continue
            if member.isdir():
                continue
            if not member.isfile():
                raise Denied('PAYLOAD_REJECTED')
            total += member.size
            if total > 32 * 1024 * 1024:
                raise Denied('REQUEST_LIMIT')
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as incoming, target.open('xb') as output:
                output.write(incoming.read())


def write_overlay_context(archive, context, alias, commit):
    """Build the complete reviewed application context without invoking Docker."""
    if (not re.fullmatch(r'[0-9a-f]{40}', commit)
            or not re.fullmatch(r'gamerhq-host-promotion-base:[0-9a-f]{64}', alias)):
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    context.mkdir()
    application = context / 'application'
    application.mkdir()
    extract_application(archive, application)
    if (any(not (application / path).is_file() for path in FILES)
            or any(not (application / path).is_dir() for path in DIRECTORIES)):
        raise Denied('PAYLOAD_REJECTED')
    with (application / 'BUILD_COMMIT').open('x', encoding='utf-8') as marker:
        marker.write(commit + '\n')
    dockerfile = (f'FROM {alias}\n'
                  'COPY --chown=10001:10001 application/ /app/\n'
                  f'LABEL org.opencontainers.image.revision={commit}\n'
                  'USER 10001:10001\n')
    (context / 'Dockerfile').write_text(dockerfile, encoding='utf-8')


def retained_state(path, guild):
    """Private comparison only; return no participant/configuration values publicly."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise Denied('RECOVERY_REQUIRES_OWNER')
        authority = conn.execute("SELECT * FROM skill_domain_authority WHERE guild_id=? AND domain='event-manager'", (guild,)).fetchall()
        installed = conn.execute("SELECT installed,configured,enabled,version FROM skill_guild_state WHERE guild_id=? AND skill_id='event-manager'", (guild,)).fetchone()
        if len(authority) != 1 or authority[0][2] != 'event-manager' or not installed or installed[0] != 1:
            raise Denied('RECOVERY_REQUIRES_OWNER')
        # The persisted version belongs to the guild lifecycle row. Retain it
        # verbatim; the approved package version is verified against the Host API.
        rows = {}
        for key, raw in conn.execute("SELECT storage_key,value_json FROM skill_storage WHERE guild_id=? AND skill_id='event-manager'", (guild,)):
            value = json.loads(raw)
            if key.startswith('event.v2:'):
                value = {k: v for k, v in value.items() if k != 'revision'}
            elif key.startswith('occurrence.v2:'):
                # Status/revision can naturally advance at startup; preserve
                # all membership, attendance, configuration and identity fields.
                value = {k: v for k, v in value.items() if k not in ('revision', 'status', 'voice')}
            rows[key] = value
        mappings = {}
        for key, kind, raw in conn.execute("SELECT resource_key,kind,state_json FROM skill_managed_resources "
                "WHERE guild_id=? AND skill_id='event-manager'", (guild,)):
            value = json.loads(raw)
            mappings[key] = {'kind': kind, **{field: value[field] for field in ('channelId', 'messageId', 'marker')
                                              if value.get(field) is not None}}
        settings = dict(conn.execute(
            "SELECT key,value FROM settings WHERE key GLOB 'managed_channel:*' "
            "OR key GLOB 'managed_category:*' OR key GLOB 'skill_resources:*'"))
        roles = set(conn.execute("SELECT * FROM managed_roles"))
        games = set(conn.execute("SELECT id,role_id,channel_id,chat_channel_id,memes_channel_id,"
                                 "clips_channel_id,lfg_channel_id,create_voice_channel_id FROM games"))
        return {'authority': authority, 'installed': installed, 'rows': rows, 'mappings': mappings,
                'settings': settings, 'roles': roles, 'games': games}


def require_retained(before, after):
    if (before['authority'] != after['authority'] or before['installed'] != after['installed']
            or any(after['rows'].get(k) != v for k, v in before['rows'].items())
            or any(after['settings'].get(k) != v for k, v in before['settings'].items())
            or not before['roles'] <= after['roles'] or not before['games'] <= after['games']
            or any(after['mappings'].get(key, {}).get(field) != value
                   for key, mapping in before['mappings'].items() for field, value in mapping.items())):
        raise Denied('RECOVERY_REQUIRES_OWNER')


def require_baseline_skill(release, installed_version):
    if (release.get('version') != BASELINE_SKILL_VERSION or release.get('reviewedCommit') != BASELINE_SKILL_COMMIT
            or release.get('sha256') != BASELINE_SKILL_SHA256 or installed_version != BASELINE_SKILL_VERSION):
        raise Denied('VERSION_REQUIRES_OWNER')


def require_runtime_lifecycle(retained, runtime):
    state = runtime.get('state', {})
    fields = ('installed', 'configured', 'enabled')
    if any(state.get(field) is not bool(value) for field, value in zip(fields, retained['installed'][:3])):
        raise Denied('RECOVERY_REQUIRES_OWNER')


class PromotionDocker:
    """Reuse the existing Docker adapter with stronger Host/backup health gates."""
    def __init__(self, backend, docker, commit):
        self.backend, self.docker, self.commit = backend, docker, commit
        self.before = None

    def __getattr__(self, name):
        return getattr(self.docker, name)

    def verify_backup(self, backup):
        self.before = retained_state(backup, self.backend.profile['stagingGuildId'])
        with tempfile.TemporaryDirectory(dir=self.backend.profile['workRoot'], prefix='host-restore-probe-') as tmp:
            clone = Path(tmp) / 'restore.sqlite'
            with closing(sqlite3.connect(Path(backup).resolve().as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(clone)) as target:
                source.backup(target)
            require_retained(self.before, retained_state(clone, self.backend.profile['stagingGuildId']))
            if application_fingerprint(clone) != application_fingerprint(backup):
                raise Denied('RECOVERY_REQUIRES_OWNER')
        return {'integrity': 'PASS', 'restoreProbe': 'PASS', 'skillAuthority': 'event-manager'}

    def healthy(self, *, expected_version):
        if not self.docker.healthy(expected_version=expected_version):
            return False
        # Rollback uses the unchanged previous image; require retention then too.
        require_retained(self.before, retained_state(self.backend.profile['database'], self.backend.profile['stagingGuildId']))
        return self.backend.health()['state'] == 'HOST_READY'


def source_commit(backend, image):
    # No Gateway, mounts, credentials, network or Docker socket in this probe.
    return backend.run(['docker', 'run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges:true', '--user', '10001:10001', '--memory', '128m', '--cpus', '0.5', '--pids-limit', '32',
        '--entrypoint', 'python', image, '-c', "from pathlib import Path; print(Path('/app/BUILD_COMMIT').read_text().strip())"])


def build_overlay(backend, current):
    policy = backend.policy['hostPromotion']
    if policy['commit'] != COMMIT or policy['archiveSha256'] != ARCHIVE_SHA256:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    return build_reviewed_overlay(backend, current, COMMIT, ARCHIVE_SHA256, BASELINE, verify_compatibility)


def build_reviewed_overlay(backend, current, commit, archive_sha256, baseline, check_compatibility):
    from hosts.gamerhq.skill_deployment_docker import IMAGE
    from .package_verification import (file_tree, image_evidence, locked_sources, require_copy_compatible,
                                       require_package_preservation, require_single_layer, require_tree)

    p = backend.profile
    if (not isinstance(current, str) or not IMAGE.fullmatch(current)
            or any(not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision) for revision in (commit, baseline))
            or not isinstance(archive_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', archive_sha256)):
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    if source_commit(backend, current) != baseline:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    with tempfile.TemporaryDirectory(dir=p['workRoot'], prefix='host-source-') as directory:
        root = Path(directory)
        repo = root / 'repository'; repo.mkdir()
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/nonexistent', 'GIT_CONFIG_GLOBAL': '/dev/null',
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0'}
        def git(*args):
            result = subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', '-C', str(repo), *args], env=env, capture_output=True, check=True, timeout=180)
            if len(result.stdout) > 262144:
                raise Denied('PUBLIC_METADATA_LIMIT')
            return result.stdout
        git('init', '--quiet'); git('remote', 'add', 'origin', REPOSITORY)
        for revision in (commit, baseline):
            git('fetch', '--quiet', '--depth=1', 'origin', revision)
        if any(git('rev-parse', revision).decode().strip() != revision for revision in (commit, baseline)):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        check_compatibility(git)
        archive = root / 'source.tar'
        git('archive', '--format=tar', '--output=' + str(archive), commit)
        if archive.stat().st_size > 32 * 1024 * 1024 or hashlib.sha256(archive.read_bytes()).hexdigest() != archive_sha256:
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        context = root / 'context'
        alias = 'gamerhq-host-promotion-base:' + current.split(':')[-1]
        write_overlay_context(archive, context, alias, commit)
        # Independently derive both expected effective trees from exact Git
        # objects, not a candidate-generated manifest or image self-report.
        previous_archive = root / 'baseline.tar'
        git('archive', '--format=tar', '--output=' + str(previous_archive), baseline)
        previous = root / 'baseline'; previous.mkdir()
        extract_application(previous_archive, previous)
        (previous / 'BUILD_COMMIT').write_text(baseline + '\n', encoding='utf-8')
        application = context / 'application'
        unchanged = {}
        for filename in ('requirements.txt', 'requirements.lock', 'requirements-skills.lock'):
            content = git('show', baseline + ':' + filename)
            if content != git('show', commit + ':' + filename):
                raise Denied('MIGRATION_REQUIRES_OWNER')
            (previous / filename).write_bytes(content)
            unchanged[filename] = hashlib.sha256(content).hexdigest()
        expected_old = file_tree(previous)
        expected_new = {**file_tree(application), **unchanged}
        require_copy_compatible(expected_old, expected_new)
        sources = locked_sources(git('show', baseline + ':requirements-skills.lock').decode('utf-8'))
        before = image_evidence(backend, current, sources)
        require_tree(expected_old, before['application'])
        backend.run(['docker', 'tag', current, alias])
        if backend.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', alias]) != current:
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        identity = root / 'image-id'
        backend.run(['docker', 'build', '--network', 'none', '--iidfile', str(identity), str(context)], timeout=600)
        image = identity.read_text().strip()
        if not IMAGE.fullmatch(image) or backend.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', alias]) != current or source_commit(backend, image) != commit:
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        require_single_layer(backend, current, image)
        after = image_evidence(backend, image, sources)
        require_tree(expected_new, after['application'])
        require_package_preservation(before, after)
        return image


def promote(backend, *, expected_image):
    from database import db
    from tools.skill_staging import backend_for
    from tools.skill_deployment_worker import health_probe
    from hosts.gamerhq.skill_staging import verify_local_artifacts
    from tools.staging_configuration import atomic_json
    from .oidc import github
    if 'hostPromotion' not in backend.policy:
        raise Denied('OPERATION_NOT_ALLOWED')
    p = backend.profile
    backend.storage_budget(); backend.fresh_verify()
    current = backend.inspect()['Image']
    if current != expected_image:
        raise Denied('UNKNOWN_IMAGE_REQUIRES_OWNER')
    if backend.health()['state'] != 'HOST_READY':
        raise Denied('HOST_NOT_READY')
    retained = retained_state(p['database'], p['stagingGuildId'])
    verify_local_artifacts(p)
    release = json.loads(Path(p['releaseFile']).read_text())
    runtime = backend.skill()
    require_baseline_skill(release, runtime['version'])
    require_runtime_lifecycle(retained, runtime)
    # Source trust includes private-wheel CI in the reviewed Host PR. Verify
    # public Host CI live without assuming private GitHub token permissions.
    run = github(backend.policy, '/actions/runs/' + CI_RUN)
    if run.get('head_sha') != COMMIT or run.get('conclusion') != 'success':
        raise Denied('OFFLINE_PROBE_FAILED')
    if source_commit(backend, current) == COMMIT:
        if p.get('applicationHostCommit') != COMMIT or p['baseImage'] != current:
            raise Denied('RECOVERY_REQUIRES_OWNER')
        return {'state': 'ALREADY_CURRENT', 'hostCommit': COMMIT, 'skillVersion': BASELINE_SKILL_VERSION, 'image': current, 'health': 'HOST_READY'}
    if p.get('applicationHostCommit') != BASELINE:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    db.DB_PATH = Path(p['database']).resolve(strict=True)
    with db.connect() as conn:
        pending = conn.execute("SELECT evidence_json FROM skill_deployments WHERE state IN ('APPLYING','RECOVERY_REQUIRED')").fetchall()
        if any(json.loads(row[0]).get('hostSourceCommit') for row in pending):
            raise Denied('RECOVERY_REQUIRES_OWNER')
    try:
        overlay = build_overlay(backend, current)
    except Denied:
        raise
    except Exception:
        raise Denied('HOST_SOURCE_BUILD_FAILED') from None
    candidate = {**p, 'baseImage': overlay}
    docker = backend_for(candidate, lambda version: health_probe(p, {**release, 'version': version}))
    deployed = PromotionDocker(backend, docker, COMMIT)
    controller = SkillUpdateController(deployed, backup_root=p['backupRoot'])
    wheel = Path(p['artifactRoot']) / (release['distribution'].replace('-', '_') + f'-{BASELINE_SKILL_VERSION}-py3-none-any.whl')
    ready = controller.stage(release=release, wheel=wheel, current_version=BASELINE_SKILL_VERSION, current_capabilities=p['approvedCapabilities']['event-manager'],
        manual_review=True, host_source_commit=COMMIT)
    if source_commit(backend, ready['image']) != COMMIT:
        raise Denied('IMMUTABLE_RELEASE_CHANGED')
    try:
        applied = controller.apply(ready['id'], approval='APPROVE ' + ready['id'])
        if backend.inspect()['Image'] != applied['image'] or source_commit(backend, applied['image']) != COMMIT:
            raise Denied('RECOVERY_REQUIRES_OWNER')
        # Future Skill updates inherit this accepted Host, never the old UI.
        updated = {**p, 'baseImage': applied['image'], 'applicationHostCommit': COMMIT}
        from tools.staging_dispatch import PROFILE
        atomic_json(PROFILE, updated)
        backend.profile = updated
        backend.fresh_verify()
    except Exception:
        if controller.get(ready['id'])['state'] == 'ROLLED_BACK':
            raise Denied('UPDATE_FAILED') from None
        raise Denied('RECOVERY_REQUIRES_OWNER') from None
    return {'state': 'APPLIED', 'hostCommit': COMMIT, 'skillVersion': BASELINE_SKILL_VERSION, 'health': 'HOST_READY',
        'deploymentId': ready['id'], 'backupVerified': True, 'restoreProbe': 'PASS', 'authorityPreserved': True, 'image': applied['image']}
