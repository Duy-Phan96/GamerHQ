"""Offline-only RC10 package qualification building block.

No enrollment, policy mutation, profile replacement, DB access or activation.
The future protected caller must bind the overlay and this result to its exact
candidate, backup and rollback journal before authorizing a cutover.
"""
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
    probe = ['docker', 'run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges:true', '--user', '10001:10001', '--memory', '128m',
        '--pids-limit', '32', '--entrypoint', 'python', image, '-I', '-B', '-c', SDK_PROBE,
        '/opt/skill-release/' + SDK_FILENAME, SDK_VERSION, SDK_SHA256]
    if backend.run(probe, timeout=60).strip() != 'PASS':
        raise Denied('OFFLINE_PROBE_FAILED')
    return {'state': 'RC10_PACKAGES_OFFLINE_VERIFIED', 'candidateImage': image,
            'candidateCommit': CANDIDATE_COMMIT, 'sdkVersion': SDK_VERSION,
            'sdkSha256': SDK_SHA256, 'skillVersion': SKILL_VERSION, 'skillSha256': SKILL_SHA256,
            'gatewayStarted': False, 'activationAuthorized': False}
