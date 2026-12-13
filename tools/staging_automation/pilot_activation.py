"""Protected staging preparation for the exact tenant pilot. No live apply."""
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time

from .oidc import github
from .policy import Denied

PREVIEW_MAX_AGE = 3600  # Same lifetime as live Staging verification.


def preparation_state(evidence, pin, now):
    """Compute expiry from the live verification time, never the run completion time."""
    if not isinstance(evidence, dict) or evidence.get('state') != 'PILOT_ACTIVATION_PREPARED':
        return 'MISSING'
    preview = evidence.get('preview')
    if (not isinstance(preview, dict) or preview.get('state') != 'PILOT_PREVIEW_VERIFIED'
            or not isinstance(pin, dict) or evidence.get('candidateCommit') != pin.get('commit')
            or evidence.get('activationAuthorized') is not False or evidence.get('gatewayStarted') is not False
            or evidence.get('containerRollbackRehearsal') != 'PASS'):
        return 'REJECTED'
    from .pilot_generation import RC10_PIN, RC11_PIN, RC12_PIN, RC13_PIN, RC14_PIN, RC15_PIN, RC16_PIN, RC17_PIN, RC18_PIN, RC19_PIN, RC20_PIN, RC21_PIN, RC22_PIN, RC23_PIN, RC24_PIN, RC25_PIN, RC26_PIN, RC27_PIN, RC28_PIN, RC29_PIN, RC31_PIN, RC32_PIN, RC33_PIN
    if pin.get('commit') == RC33_PIN['commit']:
        from .rc33_packages import verify_prepared_packages
        from .rc33_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC32_PIN['commit']:
        from .rc32_packages import verify_prepared_packages
        from .rc32_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC31_PIN['commit']:
        from .rc31_packages import verify_prepared_packages
        from .rc31_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC29_PIN['commit']:
        from .rc29_packages import verify_prepared_packages
        from .rc29_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC28_PIN['commit']:
        from .rc28_packages import verify_prepared_packages
        from .rc28_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC27_PIN['commit']:
        from .rc27_packages import verify_prepared_packages
        from .rc27_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC26_PIN['commit']:
        from .rc26_packages import verify_prepared_packages
        from .rc26_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC25_PIN['commit']:
        from .rc25_packages import verify_prepared_packages
        from .rc25_restore import verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC24_PIN['commit']:
        from .rc24_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC23_PIN['commit']:
        from .rc23_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC22_PIN['commit']:
        from .rc22_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC21_PIN['commit']:
        from .rc21_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC20_PIN['commit']:
        from .rc20_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC19_PIN['commit']:
        from .rc19_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC18_PIN['commit']:
        from .rc18_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC17_PIN['commit']:
        from .rc17_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC16_PIN['commit']:
        from .rc16_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC15_PIN['commit']:
        from .rc15_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC14_PIN['commit']:
        from .rc14_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') in (RC11_PIN['commit'], RC12_PIN['commit'], RC13_PIN['commit']):
        if pin.get('commit') == RC13_PIN['commit']:
            from .rc13_packages import verify_prepared_packages, verify_restore_rehearsal
        elif pin.get('commit') == RC12_PIN['commit']:
            from .rc12_packages import verify_prepared_packages, verify_restore_rehearsal
        else:
            from .shallow_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    if pin.get('commit') == RC10_PIN['commit']:
        from .rc10_packages import verify_prepared_packages, verify_restore_rehearsal
        try:
            verify_prepared_packages(evidence)
            verify_restore_rehearsal(evidence)
        except Denied:
            return 'REJECTED'
    verified = preview.get('verifiedAt')
    if type(verified) is not int or now < verified:
        return 'REJECTED'
    return 'FRESH' if now - verified <= PREVIEW_MAX_AGE else 'EXPIRED'


def validate_pin(value):
    fields = {'commit': 40, 'archiveSha256': 64, 'workflowSha256': 64}
    if not isinstance(value, dict) or set(value) != {*fields, 'ciRun'}:
        raise Denied('PILOT_ACTIVATION_PIN_REJECTED')
    if any(not isinstance(value[key], str) or not re.fullmatch(r'[0-9a-f]{' + str(size) + '}', value[key])
           for key, size in fields.items()):
        raise Denied('PILOT_ACTIVATION_PIN_REJECTED')
    if not isinstance(value['ciRun'], str) or not re.fullmatch(r'[1-9][0-9]{0,19}', value['ciRun']):
        raise Denied('PILOT_ACTIVATION_PIN_REJECTED')


def require_backup_capacity(backend, slots):
    """Reserve the minimum full attempt budget under the existing operation lock."""
    from shutil import disk_usage
    from tools.staging_tenant_rehearsal import (_RETAINED_BATCH_LIMIT, _MINIMUM_FREE_BYTES,
                                               _TENANT_DATABASE_LIMIT, _CONTAINER_SNAPSHOT_LIMIT)
    root = Path(backend.profile['backupRoot'])
    scratch = Path(backend.profile['workRoot'])
    if any(p.is_symlink() or not p.is_dir() for p in (root, scratch)):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    if type(slots) is not int or not 1 <= slots <= 4:
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    if len(list(root.glob('tenant-pilot-*'))) + slots > _RETAINED_BATCH_LIMIT:
        raise Denied('DISK_BUDGET_REQUIRES_OWNER')
    # Budget every reserved batch at its maximum size plus a simultaneous restore,
    # even if the backup and scratch paths share the same filesystem.
    required = _MINIMUM_FREE_BYTES + (slots + 1) * (_TENANT_DATABASE_LIMIT + _CONTAINER_SNAPSHOT_LIMIT)
    if min(disk_usage(p).free for p in (root, scratch)) < required:
        raise Denied('DISK_BUDGET_REQUIRES_OWNER')


def require_candidate_permissions(backend, candidate, cohort):
    """Read the exact reviewed candidate's mask without credentials or network.

    Apply it to the same fresh REST evidence used by the existing verifier.
    No token or Discord response crosses into the candidate probe.
    """
    import discord
    from hosts.gamerhq.skill_staging import discord_read, verify_remote
    from services.tenant_routing import GuildCorePermissionsError
    from hosts.gamerhq.skill_deployment_docker import IMAGE

    if not IMAGE.fullmatch(candidate):
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    code = ('import sys; sys.path.insert(0,"/app"); import discord; '
            'from services.discord_permissions import CORE_INSTALL; '
            'print(discord.Permissions(**dict.fromkeys(CORE_INSTALL, True)).value)')
    raw = backend.run(['docker', 'run', '--rm', '--pull', 'never', '--network', 'none',
                       '--read-only', '--cap-drop', 'ALL', '--user', '10001:10001',
                       '--security-opt', 'no-new-privileges:true', '--memory', '128m',
                       '--pids-limit', '32', '--entrypoint', 'python', candidate, '-I', '-B', '-c', code])
    if not re.fullmatch(r'[1-9][0-9]{0,19}', raw):
        raise Denied('OFFLINE_PROBE_FAILED')
    mask = int(raw)
    if mask & discord.Permissions(administrator=True).value or mask & ~discord.Permissions.all().value:
        raise Denied('PRIVILEGE_EXPANSION_REQUIRES_OWNER')
    observed = {}
    application = str(backend.profile['stagingBotId'])
    paths = {f'/guilds/{g}{suffix}' for g in cohort
             for suffix in ('', f'/members/{application}', '/roles')}

    def read(path, token):
        result = discord_read(path, token)
        if path in paths:
            observed[path] = result
        return result

    try:
        verify_remote({**backend.profile, 'tenantPilot': backend.policy['tenantPilot']},
                      read=read, approved_pilot=cohort, read_only_artifacts=True, probe_storage=False)
    except GuildCorePermissionsError:
        raise Denied('PRIVILEGE_EXPANSION_REQUIRES_OWNER') from None
    if set(observed) != paths:
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    for guild in cohort:
        path = f'/guilds/{guild}'
        member = observed[path + f'/members/{application}']
        roles = observed[path + '/roles']
        try:
            grants = {str(role['id']): int(role['permissions']) for role in roles}
            if len(grants) != len(roles):
                raise ValueError()
            assigned = {str(guild), *map(str, member['roles'])}
            flags = 0
            for role in assigned:
                flags |= grants[role]
        except (KeyError, TypeError, ValueError):
            raise Denied('PILOT_CHECKPOINT_REJECTED') from None
        if flags & mask != mask:
            raise Denied('PRIVILEGE_EXPANSION_REQUIRES_OWNER')


def prepare_session(backend, approved_image):
    """Called under the protected operation lock after owner-approved OIDC."""
    from .pilot_generation import strict_upgrade_preflight, is_rc10_upgrade, is_rc11_upgrade, is_rc12_upgrade, is_rc13_upgrade, RC10_BASELINE_IMAGE, RC11_BASELINE_IMAGE, RC12_BASELINE_IMAGE, RC13_BASELINE_IMAGE, is_rc14_upgrade, RC14_BASELINE_IMAGE, is_rc15_upgrade, RC15_BASELINE_IMAGE, is_rc16_upgrade, RC16_BASELINE_IMAGE, is_rc17_upgrade, RC17_BASELINE_IMAGE, is_rc18_upgrade, RC18_BASELINE_IMAGE, is_rc19_upgrade, RC19_BASELINE_IMAGE, is_rc20_upgrade, RC20_BASELINE_IMAGE, is_rc21_upgrade, RC21_BASELINE_IMAGE, is_rc22_upgrade, RC22_BASELINE_IMAGE, is_rc23_upgrade, is_rc24_upgrade, RC23_BASELINE_IMAGE, RC24_BASELINE_IMAGE, RC25_BASELINE_IMAGE, is_rc25_upgrade, is_rc26_upgrade, RC26_BASELINE_IMAGE, is_rc27_upgrade, RC27_BASELINE_IMAGE, is_rc28_upgrade, RC28_BASELINE_IMAGE, is_rc29_upgrade, RC29_BASELINE_IMAGE, RC31_BASELINE_IMAGE, is_rc31_upgrade, is_rc32_upgrade, RC32_BASELINE_IMAGE, is_rc33_upgrade, RC33_BASELINE_IMAGE
    policy = getattr(backend, 'policy', {})
    if strict_upgrade_preflight(policy):
        require_backup_capacity(backend, 4)
    if is_rc33_upgrade(policy):
        from .rc33_packages import verify_pair
        if (approved_image != RC33_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc32_upgrade(policy):
        from .rc32_packages import verify_pair
        if (approved_image != RC32_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc31_upgrade(policy):
        from .rc31_packages import verify_pair
        if (approved_image != RC31_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc29_upgrade(policy):
        from .rc29_packages import verify_pair
        if (approved_image != RC29_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc28_upgrade(policy):
        from .rc28_packages import verify_pair
        if (approved_image != RC28_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc27_upgrade(policy):
        from .rc27_packages import verify_pair
        if (approved_image != RC27_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc26_upgrade(policy):
        from .rc26_packages import verify_pair
        if (approved_image != RC26_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc25_upgrade(policy):
        from .rc25_packages import verify_pair
        if (approved_image != RC25_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc24_upgrade(policy):
        from .rc24_packages import verify_pair
        if (approved_image != RC24_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc23_upgrade(policy):
        from .rc23_packages import verify_pair
        if (approved_image != RC23_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc22_upgrade(policy):
        from .rc22_packages import verify_pair
        if (approved_image != RC22_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc21_upgrade(policy):
        from .rc21_packages import verify_pair
        if (approved_image != RC21_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc20_upgrade(policy):
        from .rc20_packages import verify_pair
        if (approved_image != RC20_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc19_upgrade(policy):
        from .rc19_packages import verify_pair
        if (approved_image != RC19_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc18_upgrade(policy):
        from .rc18_packages import verify_pair
        if (approved_image != RC18_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc17_upgrade(policy):
        from .rc17_packages import verify_pair
        if (approved_image != RC17_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc16_upgrade(policy):
        from .rc16_packages import verify_pair
        if (approved_image != RC16_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc15_upgrade(policy):
        from .rc15_packages import verify_pair
        if (approved_image != RC15_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc14_upgrade(policy):
        from .rc14_packages import verify_pair
        if (approved_image != RC14_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        verify_pair(backend)
    if is_rc10_upgrade(policy):
        from .rc10_packages import fetch_rc10_packages
        if (approved_image != RC10_BASELINE_IMAGE or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        # Check the immutable releases before allocating a new backup batch.
        fetch_rc10_packages(backend.profile)
    if is_rc11_upgrade(policy) or is_rc12_upgrade(policy) or is_rc13_upgrade(policy):
        if is_rc13_upgrade(policy):
            from .rc13_packages import preflight_public_inputs, PUBLIC_PIN, verify_skill_image
            expected_baseline = RC13_BASELINE_IMAGE
        elif is_rc12_upgrade(policy):
            from .rc12_packages import preflight_public_inputs, PUBLIC_PIN, verify_skill_image
            expected_baseline = RC12_BASELINE_IMAGE
        else:
            from .shallow_packages import preflight_public_inputs, PUBLIC_PIN, verify_skill_image
            expected_baseline = RC11_BASELINE_IMAGE
        if (approved_image != expected_baseline or backend.inspect()['Image'] != approved_image
                or backend.health()['state'] != 'HOST_READY'):
            raise Denied('PILOT_BASELINE_CHANGED')
        preflight_public_inputs(backend, PUBLIC_PIN)
        verify_skill_image(backend, approved_image)
    preview = backend._verify_tenant_pilot(expected_image=approved_image)
    if preview.get('state') != 'PILOT_PREVIEW_VERIFIED':
        return preview
    return prepare(backend, preview, approved_image, now=int(time.time()))


def rehearse_container_rollback(backend, baseline, candidate, fallback=None):
    """Run the real Compose switch and rollback against an isolated service."""
    from hosts.gamerhq.skill_deployment_docker import DockerSkillDeployment

    with tempfile.TemporaryDirectory(dir=backend.profile['workRoot'], prefix='pilotrehearsal') as directory:
        root = Path(directory)
        name = root.name
        compose = root / 'compose.json'
        compose.write_text(json.dumps({'name': name, 'services': {'probe': {
            'image': baseline, 'container_name': name, 'network_mode': 'none', 'read_only': True,
            'user': '10001:10001', 'restart': 'no', 'cap_drop': ['ALL'],
            'security_opt': ['no-new-privileges:true'], 'pids_limit': 32, 'mem_limit': '128m',
            'entrypoint': ['python', '-I', '-B', '-c'], 'command': ['import time; time.sleep(300)'],
        }}}))
        docker = DockerSkillDeployment(base_image=baseline, sdk_wheel=root / 'unused.whl',
                                       sdk_version='', sdk_sha256='', compose_file=compose,
                                       service='probe', container=name, work_root=root, run=backend.run)
        try:
            docker.activate(baseline)
            if docker.current_image() != baseline:
                raise Denied('OFFLINE_PROBE_FAILED')
            docker.stop()
            docker.activate(candidate)
            if docker.current_image() != candidate:
                raise Denied('OFFLINE_PROBE_FAILED')
            docker.stop()
            target = fallback or baseline
            docker.activate(target)
            if docker.current_image() != target:
                raise Denied('OFFLINE_PROBE_FAILED')
        finally:
            backend.run(['docker', 'compose', '--file', str(compose), 'down', '--timeout', '5'])


def verify_candidate_ci(policy, pin, *, read=github):
    """RC21 requires both its pinned public-image proof and exact offline CI.

    Earlier generations retain their original offline-only run binding.
    Keep the already enrolled RC21 policy and source/archive pins immutable.
    """
    from .pilot_generation import is_rc21_upgrade, is_rc22_upgrade, is_rc23_upgrade, is_rc24_upgrade, is_rc25_upgrade, RC21_PIN, RC22_PIN, RC23_PIN, RC24_PIN, RC25_PIN, is_rc26_upgrade, RC26_PIN, is_rc27_upgrade, RC27_PIN, is_rc28_upgrade, RC28_PIN, RC29_PIN, is_rc29_upgrade, RC31_PIN, is_rc31_upgrade, is_rc32_upgrade, RC32_PIN, RC33_PIN, is_rc33_upgrade
    if is_rc33_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC33_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('49142368371', 361334574), ('49142368402', 442191026))
    elif is_rc32_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC32_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('49110649073', 361334574), ('49110649089', 442191026))
    elif is_rc31_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC31_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('49091599610', 361334574), ('49091599612', 442191026))
    elif is_rc29_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC29_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('49032288749', 361334574), ('49032288711', 442191026))
    elif is_rc28_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC28_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48992231374', 361334574), ('48992231277', 442191026))
    elif is_rc27_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC27_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48972107385', 361334574), ('48972107272', 442191026))
    elif is_rc26_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC26_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48955442901', 361334574), ('48955442910', 442191026))
    elif is_rc25_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC25_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48887569864', 361334574), ('48887569839', 426278587))
    elif is_rc24_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC24_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48823064105', 361334574))
    elif is_rc23_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC23_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48789093038', 361334574))
    elif is_rc22_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC22_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48767601169', 361334574))
    elif is_rc21_upgrade(policy):
        if any(pin.get(key) != value for key, value in RC21_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        runs = ((pin['ciRun'], 442191026), ('48636071496', 361334574))
    else:
        runs = ((pin['ciRun'], 361334574),)
    for run_id, workflow_id in runs:
        result = read(policy, '/actions/runs/' + run_id)
        if (result.get('workflow_id'), result.get('head_sha'), result.get('conclusion')) != (
                workflow_id, pin['commit'], 'success'):
            raise Denied('OFFLINE_PROBE_FAILED')


def verify_fallback_ci(policy, pin, *, read=github):
    """RC22's retained RC21 fallback is pinned by both export and offline CI."""
    from .pilot_generation import is_rc22_upgrade, is_rc23_upgrade, is_rc24_upgrade, is_rc25_upgrade, RC21_GENERATION, RC22_GENERATION, RC23_GENERATION, RC24_GENERATION, is_rc26_upgrade, RC25_GENERATION, is_rc27_upgrade, RC26_GENERATION, is_rc28_upgrade, RC27_GENERATION, is_rc29_upgrade, RC28_GENERATION, RC29_GENERATION, is_rc31_upgrade, is_rc32_upgrade, RC31_GENERATION, is_rc33_upgrade, RC32_GENERATION
    if is_rc33_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC32_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc32_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC31_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc31_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC29_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc29_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC28_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc28_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC27_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc27_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC26_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc26_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC25_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc25_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC24_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc24_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC23_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc23_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC22_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    elif is_rc22_upgrade(policy):
        verify_candidate_ci({**policy, 'tenantPilotGeneration': RC21_GENERATION}, pin,
                            read=lambda _, path: read(policy, path))
    else:
        ci = read(policy, '/actions/runs/' + pin['ciRun'])
        if (ci.get('workflow_id'), ci.get('head_sha'), ci.get('conclusion')) != (
                361334574, pin['commit'], 'success'):
            raise Denied('OFFLINE_PROBE_FAILED')

def prepare(backend, preview, approved_image, *, now, read=github):
    from hosts.gamerhq.skill_staging import verify_remote
    from tools.staging_tenant_rehearsal import approved_binding, rehearsal_binding, startup_override, verify_activation_checkpoint
    from .host_promotion import build_reviewed_overlay, require_baseline_skill, require_runtime_lifecycle, retained_state

    started = time.monotonic()
    policy = backend.policy
    pin = policy['tenantPilotActivation']
    validate_pin(pin)
    baseline = policy['hostPromotion']['commit']
    profile = {**backend.profile, 'tenantPilot': policy['tenantPilot']}
    cohort = approved_binding(profile, policy)
    if preview.get('state') != 'PILOT_PREVIEW_VERIFIED' or preview.get('gatewayStarted') is not False:
        raise Denied('PILOT_CHECKPOINT_REJECTED')
    verified_at = preview.get('verifiedAt')
    verify_candidate_ci(policy, pin, read=read)
    container = backend.inspect()
    if container['Image'] != approved_image or backend.health()['state'] != 'HOST_READY':
        raise Denied('PILOT_BASELINE_CHANGED')
    actual = rehearsal_binding(profile, policy, container)
    if actual['baselineHostCommit'] != baseline:
        raise Denied('PILOT_BASELINE_CHANGED')
    def recheck(checked_at):
        try:
            verify_activation_checkpoint(profile['backupRoot'], preview, policy['tenantPilot'], actual,
                                         verified_at=verified_at, now=checked_at)
        except (ValueError, OSError) as error:
            code = str(error)
            raise Denied(code if code in {'PILOT_PREVIEW_EXPIRED', 'PILOT_BASELINE_CHANGED'} else 'PILOT_CHECKPOINT_REJECTED') from None

    recheck(now)
    from .backend import verify_live_storage
    verify_live_storage(backend, container)
    verify_remote(profile, approved_pilot=cohort, read_only_artifacts=True, probe_storage=False)
    release = json.loads(Path(profile['releaseFile']).read_text())
    runtime = backend.skill()
    from .pilot_generation import is_rc11_upgrade, is_rc12_upgrade, is_rc13_upgrade, is_rc14_upgrade, is_rc15_upgrade, is_rc16_upgrade, is_rc17_upgrade, is_rc18_upgrade, is_rc19_upgrade, is_rc20_upgrade, is_rc21_upgrade, is_rc22_upgrade, is_rc23_upgrade, is_rc24_upgrade, is_rc25_upgrade, is_rc26_upgrade, is_rc27_upgrade, is_rc28_upgrade, is_rc29_upgrade, is_rc31_upgrade, is_rc32_upgrade, is_rc33_upgrade
    rc33 = is_rc33_upgrade(policy)
    rc32 = is_rc32_upgrade(policy)
    rc31 = is_rc31_upgrade(policy)
    rc29 = is_rc29_upgrade(policy)
    rc28 = is_rc28_upgrade(policy)
    rc27 = is_rc27_upgrade(policy)
    rc26 = is_rc26_upgrade(policy)
    rc25 = is_rc25_upgrade(policy)
    rc24 = is_rc24_upgrade(policy)
    rc23 = is_rc23_upgrade(policy)
    rc22 = is_rc22_upgrade(policy)
    rc21 = is_rc21_upgrade(policy)
    rc20 = is_rc20_upgrade(policy)
    rc19 = is_rc19_upgrade(policy)
    rc18 = is_rc18_upgrade(policy)
    rc17 = is_rc17_upgrade(policy)
    rc16 = is_rc16_upgrade(policy)
    rc15 = is_rc15_upgrade(policy)
    rc14 = is_rc14_upgrade(policy)
    rc13 = is_rc13_upgrade(policy)
    rc11 = is_rc11_upgrade(policy)
    rc12 = is_rc12_upgrade(policy)
    if rc33:
        from .rc33_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc32:
        from .rc32_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc31:
        from .rc31_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc29:
        from .rc29_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc28:
        from .rc28_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc27:
        from .rc27_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc26:
        from .rc26_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc25:
        from .rc25_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc24:
        from .rc24_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc23:
        from .rc23_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc22:
        from .rc22_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc21:
        from .rc21_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc20:
        from .rc20_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc19:
        from .rc19_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc18:
        from .rc18_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc17:
        from .rc17_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc16:
        from .rc16_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc15:
        from .rc15_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    elif rc11 or rc12 or rc13 or rc14:
        from .shallow_packages import require_retained_release
        require_retained_release(release, runtime['version'])
    else:
        require_baseline_skill(release, runtime['version'])
    require_runtime_lifecycle(retained_state(profile['database'], profile['stagingGuildId']), runtime)

    from .pilot_generation import is_rc10_upgrade
    rc10 = is_rc10_upgrade(policy)

    def compatibility(git):
        if rc33:
            from .pilot_generation import verify_rc33_source_delta
            verify_rc33_source_delta(git)
            return
        if rc32:
            from .pilot_generation import verify_rc32_source_delta
            verify_rc32_source_delta(git)
            return
        if rc31:
            from .pilot_generation import verify_rc31_source_delta
            verify_rc31_source_delta(git)
            return
        if rc29:
            from .pilot_generation import verify_rc29_source_delta
            verify_rc29_source_delta(git)
            return
        if rc28:
            from .pilot_generation import verify_rc28_source_delta
            verify_rc28_source_delta(git)
            return
        if rc27:
            from .pilot_generation import verify_rc27_source_delta
            verify_rc27_source_delta(git)
            return
        if rc26:
            from .pilot_generation import verify_rc26_source_delta
            verify_rc26_source_delta(git)
            return
        if rc25:
            from .pilot_generation import verify_rc25_source_delta
            verify_rc25_source_delta(git)
            return
        if rc24:
            from .pilot_generation import verify_rc24_source_delta
            verify_rc24_source_delta(git)
            return
        if rc23:
            from .pilot_generation import verify_rc23_source_delta
            verify_rc23_source_delta(git)
            return
        if rc22:
            from .pilot_generation import verify_rc22_source_delta
            verify_rc22_source_delta(git)
            return
        if rc21:
            from .pilot_generation import verify_rc21_source_delta
            verify_rc21_source_delta(git)
            return
        if rc20:
            from .pilot_generation import verify_rc20_source_delta
            verify_rc20_source_delta(git)
            return
        if rc10:
            from .rc10_packages import verify_rc10_source_delta
            verify_rc10_source_delta(git, baseline, pin['commit'])
            return
        from .pilot_generation import is_active_upgrade, is_rc5_upgrade, is_rc6_upgrade, is_rc7_upgrade, is_rc8_upgrade, is_rc9_upgrade
        paths = ('requirements.txt', 'requirements.lock', 'requirements-skills.lock', 'pyproject.toml')
        if is_active_upgrade(policy):
            paths += ('Dockerfile', 'database', 'skill_runtime', 'skills', 'hosts', 'bot.py', 'config.py',
                      'data/games_seed.json', 'data/game_catalog_expansion.json')
            if is_rc5_upgrade(policy):
                from .host_promotion import DIRECTORIES, FILES
                if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
                paths = tuple(path for path in paths if path != 'hosts')
                changed_hosts = git('diff', '--no-renames', '--name-only', baseline, pin['commit'],
                                    '--', 'hosts').decode().splitlines()
                if changed_hosts != ['hosts/gamerhq/skill_resources.py', 'hosts/gamerhq/skill_runtime.py']:
                    raise Denied('MIGRATION_REQUIRES_OWNER')
            elif is_rc9_upgrade(policy):
                from .host_promotion import DIRECTORIES, FILES
                # One explicitly qualified Host adapter change; every other
                # runtime path remains subject to exact equality or allowlist.
                paths = tuple(path for path in paths if path != 'hosts')
                paths += ('tools', 'release_info.py', '.env.example')
                if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
                expected = ["CHANGELOG.md","VERSION","cogs/server_management.py","cogs/tickets.py","hosts/gamerhq/skill_resources.py","services/member_onboarding_service.py","services/role_panel_service.py","services/role_service.py","services/server_templates.py","services/template_system_messages.py","services/ticket_service.py"]
                if git('diff', '--no-renames', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES).decode().splitlines() != expected:
                    raise Denied('MIGRATION_REQUIRES_OWNER')
            elif is_rc8_upgrade(policy):
                from .host_promotion import DIRECTORIES, FILES
                paths += ('tools', 'release_info.py', '.env.example')
                if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
                expected = ['CHANGELOG.md', 'VERSION', 'cogs/event_manager.py', 'cogs/server.py',
                            'cogs/server_management.py', 'cogs/tickets.py', 'services/community_structure_service.py',
                            'services/health_service.py', 'services/member_onboarding_service.py',
                            'services/onboarding_service.py', 'services/public_event_cards.py',
                            'services/server_operations.py', 'services/server_setup_service.py',
                            'services/server_templates.py', 'services/shared_event_category.py',
                            'services/ticket_service.py']
                if git('diff', '--no-renames', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES).decode().splitlines() != expected:
                    raise Denied('MIGRATION_REQUIRES_OWNER')
            elif is_rc7_upgrade(policy):
                from .host_promotion import DIRECTORIES, FILES
                paths = tuple(p for p in paths if p not in ('database', 'config.py'))
                paths += ('tools', 'release_info.py', '.env.example')
                if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
                expected = ['CHANGELOG.md', 'VERSION', 'cogs/game_channels.py', 'config.py',
                            'database/db.py', 'services/game_channel_service.py',
                            'services/game_visibility_service.py', 'services/health_service.py']
                if (git('diff', '--no-renames', '--name-only', baseline, pin['commit'],
                        '--', *DIRECTORIES, *FILES).decode().splitlines() != expected
                        or git('rev-parse', pin['commit'] + ':database/db.py').decode().strip() !=
                        '69353fdcb0464293f54f37595952f1f7e0d8bf78'
                        or git('rev-parse', pin['commit'] + ':config.py').decode().strip() !=
                        'fd8b51138b1cdc03ef1038548df08a3f71597967'):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
            elif is_rc6_upgrade(policy):
                from .host_promotion import DIRECTORIES, FILES
                paths += ('tools', 'release_info.py', '.env.example')
                if git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES):
                    raise Denied('MIGRATION_REQUIRES_OWNER')
                expected = ['CHANGELOG.md', 'VERSION', 'cogs/event_editor.py', 'cogs/event_manager.py',
                            'cogs/game_channels.py', 'cogs/roles.py', 'cogs/server_management.py',
                            'cogs/ticket_entry_repair.py', 'cogs/voice.py', 'services/discord_permissions.py',
                            'services/game_channel_service.py', 'services/game_readiness_service.py',
                            'services/game_visibility_service.py', 'services/health_service.py',
                            'services/member_onboarding_service.py', 'services/public_event_cards.py',
                            'services/role_service.py', 'services/server_operations.py', 'services/server_templates.py',
                            'services/temp_voice_service.py', 'services/ticket_service.py']
                if git('diff', '--no-renames', '--name-only', baseline, pin['commit'],
                       '--', *DIRECTORIES, *FILES).decode().splitlines() != expected:
                    raise Denied('MIGRATION_REQUIRES_OWNER')
            elif git('diff', '--no-renames', '--diff-filter=D', '--name-only', baseline, pin['commit'], '--'):
                raise Denied('MIGRATION_REQUIRES_OWNER')
        for filename in paths:
            if git('rev-parse', baseline + ':' + filename) != git('rev-parse', pin['commit'] + ':' + filename):
                raise Denied('MIGRATION_REQUIRES_OWNER')

    package_evidence = {}
    if rc33:
        from .rc33_packages import verify_pair
        from .pilot_generation import RC33_PIN
        if any(pin.get(key) != value for key, value in RC33_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc32:
        from .rc32_packages import verify_pair
        from .pilot_generation import RC32_PIN, RC32_PIN, RC33_PIN
        if any(pin.get(key) != value for key, value in RC32_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc31:
        from .rc31_packages import verify_pair
        from .pilot_generation import RC31_PIN, RC32_PIN, RC33_PIN
        if any(pin.get(key) != value for key, value in RC31_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc29:
        from .rc29_packages import verify_pair
        from .pilot_generation import RC29_PIN
        if any(pin.get(key) != value for key, value in RC29_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc28:
        from .rc28_packages import verify_pair
        from .pilot_generation import RC28_PIN
        if any(pin.get(key) != value for key, value in RC28_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc27:
        from .rc27_packages import verify_pair
        from .pilot_generation import RC27_PIN
        if any(pin.get(key) != value for key, value in RC27_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc26:
        from .rc26_packages import verify_pair
        from .pilot_generation import RC26_PIN
        if any(pin.get(key) != value for key, value in RC26_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc25:
        from .rc25_packages import verify_pair
        from .pilot_generation import RC25_PIN
        if any(pin.get(key) != value for key, value in RC25_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc24:
        from .rc24_packages import verify_pair
        from .pilot_generation import RC24_PIN
        if any(pin.get(key) != value for key, value in RC24_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc23:
        from .rc23_packages import verify_pair
        from .pilot_generation import RC23_PIN
        if any(pin.get(key) != value for key, value in RC23_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc22:
        from .rc22_packages import verify_pair
        from .pilot_generation import RC22_PIN
        if any(pin.get(key) != value for key, value in RC22_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc21:
        from .rc21_packages import verify_pair
        from .pilot_generation import RC21_PIN
        if any(pin.get(key) != value for key, value in RC21_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc20:
        from .rc20_packages import verify_pair
        from .pilot_generation import RC20_PIN
        if any(pin.get(key) != value for key, value in RC20_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc19:
        from .rc19_packages import verify_pair
        from .pilot_generation import RC19_PIN
        if any(pin.get(key) != value for key, value in RC19_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc18:
        from .rc18_packages import verify_pair
        from .pilot_generation import RC18_PIN
        if any(pin.get(key) != value for key, value in RC18_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc17:
        from .rc17_packages import verify_pair
        from .pilot_generation import RC17_PIN
        if any(pin.get(key) != value for key, value in RC17_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc16:
        from .rc16_packages import verify_pair
        from .pilot_generation import RC16_PIN
        if any(pin.get(key) != value for key, value in RC16_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc15:
        from .rc15_packages import verify_pair
        from .pilot_generation import RC15_PIN
        if any(pin.get(key) != value for key, value in RC15_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc14:
        from .rc14_packages import verify_pair
        from .pilot_generation import RC14_PIN
        if any(pin.get(key) != value for key, value in RC14_PIN.items()):
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = verify_pair(backend)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc11 or rc12 or rc13:
        if rc13:
            from .rc13_packages import stage_shallow_packages, PUBLIC_PIN
        elif rc12:
            from .rc12_packages import stage_shallow_packages, PUBLIC_PIN
        else:
            from .shallow_packages import stage_shallow_packages, PUBLIC_PIN
        if pin['commit'] != PUBLIC_PIN['commit'] or pin['archiveSha256'] != PUBLIC_PIN['sourceArchiveSha256']:
            raise Denied('IMMUTABLE_RELEASE_CHANGED')
        proof = stage_shallow_packages(backend, PUBLIC_PIN)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    elif rc10:
        from .rc10_packages import build_rc10_candidate
        proof = build_rc10_candidate(backend, approved_image, pin, baseline, compatibility)
        candidate = proof['candidateImage']
        package_evidence = {'packageQualification': proof}
    else:
        candidate = build_reviewed_overlay(backend, approved_image, pin['commit'], pin['archiveSha256'], baseline, compatibility)
    from .pilot_generation import strict_upgrade_preflight
    if strict_upgrade_preflight(policy):
        require_candidate_permissions(backend, candidate, cohort)
    launch = startup_override(profile, policy, candidate)
    canonical = json.dumps(launch, sort_keys=True, separators=(',', ':')).encode()
    # Both variants are checked with no mounts, no credentials and no network.
    from services.tenant_routing import PILOT_ENV
    binding = launch['services'][profile['service']]['environment'][PILOT_ENV]
    main = ('import os,sys; sys.path.insert(0,"/app"); from services.tenant_routing import pilot_routes; '
            'routes=pilot_routes(os.getenv(sys.argv[1]),primary=int(sys.argv[2]),database="/app/runtime/data/gamerhq.db",get_guild=lambda _:None); '
            'assert (routes is None) if len(sys.argv)==3 else routes.allowed==frozenset(map(int,sys.argv[3:])); print("PASS")')
    probe = ['docker', 'run', '--rm', '--network', 'none', '--read-only', '--cap-drop', 'ALL', '--user', '10001:10001',
             '--security-opt', 'no-new-privileges:true', '--memory', '128m', '--pids-limit', '32', '--entrypoint', 'python']
    argv = [candidate, '-I', '-B', '-c', main, PILOT_ENV, profile['stagingGuildId']]
    if backend.run([*probe, '--env', f'{PILOT_ENV}={binding}', *argv, *map(str, cohort)]) != 'PASS' or backend.run([*probe, *argv]) != 'PASS':
        raise Denied('OFFLINE_PROBE_FAILED')
    rehearse_container_rollback(backend, approved_image, candidate)
    fallback_evidence = {}
    if 'tenantPilotCutover' in policy:
        pin = policy['tenantPilotCutover']['fallback']
        verify_fallback_ci(policy, pin, read=read)
        if 'tenantPilotGeneration' in policy:
            from .pilot_generation import validate_generation
            validate_generation(policy)
            fallback = approved_image
        else:
            fallback = build_reviewed_overlay(backend, approved_image, pin['commit'], pin['archiveSha256'], baseline, compatibility)
        from .pilot_generation import is_active_upgrade
        active = is_active_upgrade(policy)
        fallback_override = startup_override(profile, policy, fallback, primary_only=not active)
        value = fallback_override['services'][profile['service']]['environment'][PILOT_ENV]
        probe_fallback = main.replace('print("PASS")', 'assert len(routes.membership)==2; print("PASS")')
        admitted = list(map(str, cohort)) if active else [profile['stagingGuildId']]
        if backend.run([*probe, '--env', f'{PILOT_ENV}={value}', fallback, '-I', '-B', '-c', probe_fallback,
                        PILOT_ENV, profile['stagingGuildId'], *admitted]) != 'PASS':
            raise Denied('OFFLINE_PROBE_FAILED')
        from .pilot_cutover import digest
        rehearse_container_rollback(backend, approved_image, candidate, fallback)
        fallback_evidence = {'fallbackImage': fallback, 'fallbackCommit': pin['commit'],
                             'fallbackStartupOverrideSha256': digest(fallback_override), 'fallbackRollbackRehearsal': 'PASS'}
    if rc33 or rc32 or rc31 or rc29 or rc28 or rc27 or rc26 or rc25 or rc24 or rc23 or rc22 or rc21 or rc20 or rc19 or rc18 or rc17 or rc16 or rc15 or rc14 or rc11 or rc12 or rc13:
        if rc33:
            from .rc33_restore import rehearse_restored_tenants
        elif rc32:
            from .rc32_restore import rehearse_restored_tenants
        elif rc31:
            from .rc31_restore import rehearse_restored_tenants
        elif rc29:
            from .rc29_restore import rehearse_restored_tenants
        elif rc28:
            from .rc28_restore import rehearse_restored_tenants
        elif rc27:
            from .rc27_restore import rehearse_restored_tenants
        elif rc26:
            from .rc26_restore import rehearse_restored_tenants
        elif rc25:
            from .rc25_restore import rehearse_restored_tenants
        elif rc24:
            from .rc24_packages import rehearse_restored_tenants
        elif rc23:
            from .rc23_packages import rehearse_restored_tenants
        elif rc22:
            from .rc22_packages import rehearse_restored_tenants
        elif rc21:
            from .rc21_packages import rehearse_restored_tenants
        elif rc20:
            from .rc20_packages import rehearse_restored_tenants
        elif rc19:
            from .rc19_packages import rehearse_restored_tenants
        elif rc18:
            from .rc18_packages import rehearse_restored_tenants
        elif rc17:
            from .rc17_packages import rehearse_restored_tenants
        elif rc16:
            from .rc16_packages import rehearse_restored_tenants
        elif rc15:
            from .rc15_packages import rehearse_restored_tenants
        elif rc14:
            from .rc14_packages import rehearse_restored_tenants
        elif rc13:
            from .rc13_packages import rehearse_restored_tenants
        elif rc12:
            from .rc12_packages import rehearse_restored_tenants
        else:
            from .shallow_packages import rehearse_restored_tenants
        recheck(now + int(time.monotonic() - started))
        package_evidence['restoreStartupRehearsal'] = rehearse_restored_tenants(
            backend, candidate, fallback_evidence['fallbackImage'], preview)
    elif rc10:
        from .rc10_packages import rehearse_restored_tenants
        recheck(now + int(time.monotonic() - started))
        package_evidence['restoreStartupRehearsal'] = rehearse_restored_tenants(
            backend, candidate, fallback_evidence['fallbackImage'], preview)
    if backend.inspect()['Id'] != container['Id'] or backend.health()['state'] != 'HOST_READY':
        raise Denied('PILOT_BASELINE_CHANGED')
    recheck(now + int(time.monotonic() - started))
    return {'state': 'PILOT_ACTIVATION_PREPARED', 'candidateCommit': policy['tenantPilotActivation']['commit'], 'candidateImage': candidate,
            'startupOverrideSha256': hashlib.sha256(canonical).hexdigest(), 'containerRollbackRehearsal': 'PASS',
            'preview': preview,
            'backupReceiptSha256': preview['backupReceiptSha256'], 'gatewayStarted': False, 'activationAuthorized': False,
            **({'generation': policy['tenantPilotGeneration']['id']} if 'tenantPilotGeneration' in policy else {}),
            **package_evidence, **fallback_evidence}
