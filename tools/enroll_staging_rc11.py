"""Owner-local RC11 controller enrollment; no live application mutation."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time
import types
import uuid

sys.dont_write_bytecode = True
ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
PREVIOUS = 'dae0f2d5c0e5167610f85c3d7e0d83bc72d81d13'
APPROVAL = 'ENROLL RC11 ACTIVE PILOT UPGRADE'
MARKER = 'pilot-rc11-upgrade-transition.json'
RC10_MARKER = 'pilot-rc10-receipt-repair-transition.json'
RC10_ENROLLMENT = 'pilot-rc10-upgrade-transition.json'
RC10_JOURNAL = 'tenant-pilot-cutover-rc10-v9.json'
RC11_JOURNAL = 'tenant-pilot-cutover-rc11-v10.json'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
MODULES = frozenset(('bridge.py', 'pilot_generation.py', 'pilot_activation.py',
                     'pilot_cutover.py', 'oidc.py', 'tenant_acceptance.py', 'rc10_packages.py'))
ADDED_MODULES = frozenset(('shallow_packages.py',))
WORKFLOWS = ('staging-rc11-pilot-prepare.yml', 'staging-rc11-pilot-cutover.yml')
CLIENT = '2a2b08b8d3c8165d7a70ced3c667024ba219b0ac'


PROBE_END = r'''
from pathlib import Path
from tools.staging_automation.pilot_cutover import PilotCutover
from tools.staging_automation.pilot_activation import require_backup_capacity
from tools.staging_automation.backend import verify_live_storage
from tools.staging_automation.policy import Denied
old = HostBackend(packet['oldProfile'],packet['oldPolicy'])
tx = PilotCutover(old,packet['prepared'],packet['oldProfile']['baseImage'],packet['journal']['activationRun'])
record = tx.load()
if record != packet['journal'] or record['phase'] != 'PILOT_ACTIVE':
 raise ValueError('PILOT_CHECKPOINT_REJECTED')
tx.verify_checkpoint(record,recovery=True)
verify_live_storage(b,c)
from tools.staging_automation.shallow_packages import (PUBLIC_PIN, preflight_public_inputs,
    stage_shallow_packages, rehearse_restored_tenants, verify_skill_image)
preflight_public_inputs(b,PUBLIC_PIN)
verify_skill_image(b,c['Image'])
count = sum(item.is_dir() for item in Path(p['backupRoot']).glob('tenant-pilot-*'))
try:
 require_backup_capacity(b,4)
 capacity = True
except Denied as error:
 if error.code != 'DISK_BUDGET_REQUIRES_OWNER': raise
 capacity = False
# Do not allocate a new backup on enrollment. Use the already sealed RC10
# prepare snapshots and the exact running RC10 fallback for isolated startup.
if capacity:
 staged=stage_shallow_packages(b,PUBLIC_PIN)
 restore=rehearse_restored_tenants(b,staged['candidateImage'],c['Image'],packet['prepared']['preview'])
 if restore['state']!='DUAL_TENANT_SKILL_RESTORE_PASS': raise ValueError('OFFLINE_PROBE_FAILED')
else:
 staged=None
 restore=None
if b.inspect()['Id'] != c['Id'] or b.health()['state'] != 'HOST_READY':
 raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual,
                  'checkpointVerified':True,'backupCount':count,'capacityReady':capacity,
                  'packageQualification':staged,'restoreStartupRehearsal':restore}))
'''


def digest(body):
    return hashlib.sha256(body).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def after_map(record):
    return {row['name']: bytes.fromhex(row['after']) for row in record['plan']['files']}


def copy_revision(previous, target, helper, gid, old, new):
    """Preserve the repaired builder and all collector bytes; replace only reviewed modules."""
    seen = set()
    replaced = set()
    helper.directory(previous)
    helper.directory(target, gid)
    for folder, dirs, files in os.walk(previous, followlinks=False):
        folder = Path(folder)
        helper.directory(folder)
        relative = folder.relative_to(previous)
        destination = target / relative
        helper.directory(destination, gid)
        for name in dirs:
            helper.directory(folder / name)
        for name in files:
            path = relative / name
            body = helper.checked(folder / name)
            if relative.as_posix() in ('staging_automation', 'pilot-source/tools/staging_automation') and name in MODULES:
                if body != old[name]:
                    raise ValueError('INSTALLED_CONTROLLER_CHANGED')
                body = new[name]
                replaced.add(path.as_posix())
            seen.add(path)
            output = target / path
            if os.path.lexists(output):
                if helper.checked(output) != body:
                    raise ValueError('REVISION_BYTES_CHANGED')
            else:
                helper.atomic(output, body, gid)
    required = {prefix + '/' + name for prefix in ('staging_automation', 'pilot-source/tools/staging_automation')
                for name in MODULES}
    if replaced != required:
        raise ValueError('CONTROLLER_MODULE_MISSING')
    for prefix in ('staging_automation', 'pilot-source/tools/staging_automation'):
        for name in ADDED_MODULES:
            path = Path(prefix) / name
            if path in seen or os.path.lexists(previous / path):
                raise ValueError('UNEXPECTED_REVISION_FILES')
            output = target / path
            if os.path.lexists(output):
                if helper.checked(output) != new[name]:
                    raise ValueError('REVISION_BYTES_CHANGED')
            else:
                helper.atomic(output, new[name], gid)
            seen.add(path)
    observed = set()
    for folder, dirs, files in os.walk(target, followlinks=False):
        folder = Path(folder)
        helper.directory(folder)
        for name in dirs:
            helper.directory(folder / name)
        observed.update((folder / name).relative_to(target) for name in files)
    if observed != seen:
        raise ValueError('UNEXPECTED_REVISION_FILES')


def enrollment_plan(original, desired):
    return {'files': [{'name': name, 'before': original[name].hex(), 'after': desired[name].hex()}
                      for name in ('entry', 'profile', 'state', 'policy')]}


# Public artifacts are pinned by the exact completed candidate build. The
# service user will recheck both archives before any Docker import.
PUBLIC_INPUTS = {
    'shallow-host-proof.json': ('a7dc4b3423e2beed21bb6f2beec134ae350a476bd11f1fc80a2b04ea6b79990c', 65536, False),
    'shallow-host-image.tar': ('5cb421d29a7ce70ef49baf8c4a608f3c92750289ac80515975c434caec6bdbff', 57162752, True),
}


def checked_public(path, owner, expected, limit, exact, *, output=None):
    """Bounded, no-follow copy of an exact public file; do not expose contents."""
    with os.fdopen(os.open(path, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1
                or info.st_mode & 0o022 or not 0 < info.st_size <= limit
                or (exact and info.st_size != limit)):
            raise ValueError('PUBLIC_ARTIFACT_REJECTED')
        checksum = hashlib.sha256()
        size = 0
        while True:
            chunk = stream.read(1024*1024)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise ValueError('PUBLIC_ARTIFACT_REJECTED')
            checksum.update(chunk)
            if output is not None:
                output.write(chunk)
        if size != info.st_size or checksum.hexdigest() != expected:
            raise ValueError('PUBLIC_ARTIFACT_REJECTED')


def install_public_inputs(public_dir, artifact_root, uid, gid):
    """Install only the two exact immutable public files; never replace existing bytes."""
    root = Path(artifact_root)
    info = root.lstat()
    if (root != ROOT/'artifacts' or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != uid or info.st_mode & 0o077):
        raise ValueError('ARTIFACT_ROOT_REJECTED')
    if public_dir is not None:
        incoming = Path(public_dir)
        info = incoming.lstat()
        if (not incoming.is_absolute() or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != 0 or info.st_mode & 0o022):
            raise ValueError('PUBLIC_ARTIFACT_REJECTED')
    for name,(expected,limit,exact) in PUBLIC_INPUTS.items():
        target = root/name
        if os.path.lexists(target):
            checked_public(target,uid,expected,limit,exact)
            continue
        if public_dir is None:
            raise ValueError('PUBLIC_ARTIFACT_REQUIRED')
        # Temporary file is root-owned while the bytes are checked. Link
        # without replacement so a concurrent destination cannot be clobbered.
        with tempfile.NamedTemporaryFile(dir=root,prefix='.rc11-public-',delete=False) as out:
            pending = Path(out.name)
            try:
                checked_public(incoming/name,0,expected,limit,exact,output=out)
                out.flush()
                os.fsync(out.fileno())
                os.fchown(out.fileno(),uid,gid)
                os.fchmod(out.fileno(),0o600)
                os.link(pending,target,follow_symlinks=False)
            finally:
                pending.unlink(missing_ok=True)
        if Path('/sys/fs/selinux/enforce').exists():
            subprocess.run(['/usr/sbin/restorecon','-F',str(target)],capture_output=True,check=True,timeout=45)
        checked_public(target,uid,expected,limit,exact)
        fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def verify_rc11_preflight(evidence, prepared):
    """No root-side import of app packages; verify exact isolated receipt fields."""
    package = evidence.get('packageQualification')
    restore = evidence.get('restoreStartupRehearsal')
    if not isinstance(package,dict) or not isinstance(restore,dict):
        raise ValueError('OFFLINE_PROBE_FAILED')
    image = package.get('candidateImage','')
    layers = package.get('candidateLayers')
    if (not re.fullmatch('sha256:[0-9a-f]{64}',image)
            or image in ('sha256:b8b6bc2a2366411e31307d02a3aa80c867cfd467fbabe3058a62677b2fcaa9e7',
                         'sha256:471c58138ebb967f0cd35468f53c9c8444b68115b7cc1627e37f729d379f6c0d')
            or type(layers) is not int or not 19<=layers<=22
            or package != {'state':'SHALLOW_PACKAGES_OFFLINE_VERIFIED','candidateImage':image,
                'candidateCommit':'51649ca374875bd0349ec0ab1059691aded2d341',
                'publicImage':'sha256:471c58138ebb967f0cd35468f53c9c8444b68115b7cc1627e37f729d379f6c0d',
                'publicLayers':18,'candidateLayers':layers,'sdkVersion':'0.3.2',
                'sdkSha256':'afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f',
                'skillVersion':'0.1.4','skillSha256':'df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68',
                'gatewayStarted':False,'activationAuthorized':False}
            or restore != {'state':'DUAL_TENANT_SKILL_RESTORE_PASS','candidateImage':image,
                'fallbackImage':'sha256:b8b6bc2a2366411e31307d02a3aa80c867cfd467fbabe3058a62677b2fcaa9e7',
                'backupReceiptSha256':prepared['preview']['backupReceiptSha256'],
                'tenantCount':2,'candidateVersion':'0.1.4','fallbackVersion':'0.1.4',
                'gatewayStarted':False,'schedulerStarted':False}):
        raise ValueError('OFFLINE_PROBE_FAILED')


def enroll(source, approval, *, public_dir=None, checkpoint=lambda _: None):
    if (os.geteuid() != 0 or approval != APPROVAL or not re.fullmatch('[0-9a-f]{40}', source)
            or source == PREVIOUS):
        raise ValueError('OWNER_APPROVAL_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc11-enrollment-') as scratch:
        env = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'GIT_CONFIG_GLOBAL': '/dev/null',
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0'}
        def git(*args):
            return subprocess.run(['git', '-C', scratch, '-c', 'gc.auto=0', *args], env=env,
                                  capture_output=True, check=True, timeout=180).stdout
        git('init', '--quiet')
        for pin in (PREVIOUS, source, 'refs/heads/main'):
            git('fetch', '--quiet', '--depth=1', REPOSITORY, pin)
            if pin != 'refs/heads/main' and git('rev-parse', 'FETCH_HEAD').decode().strip() != pin:
                raise ValueError('SOURCE_REJECTED')
        main = git('rev-parse', 'FETCH_HEAD').decode().strip()
        if git('show', source + ':tools/enroll_staging_rc11.py') != Path(__file__).read_bytes():
            raise ValueError('INSTALLER_SOURCE_MISMATCH')
        allowed = {'.github/workflows/rc11-source-qualification.yml',
                   '.github/workflows/staging-automation-regression.yml',
                   'tools/enroll_staging_rc11.py', 'tests/test_staging_pilot_generation.py',
                   'tests/test_staging_pilot_activation.py', 'tests/test_staging_pilot_enrollment_e2e.py',
                   'tests/test_staging_rc10_packages.py', 'tests/test_staging_shallow_packages.py',
                   'tests/test_staging_rc11_enrollment.py',
                   *('.github/workflows/'+name for name in WORKFLOWS),
                   *('tools/staging_automation/'+name for name in MODULES | ADDED_MODULES)}
        if set(git('diff','--name-only',PREVIOUS,source).decode().splitlines()) - allowed:
            raise ValueError('SOURCE_SCOPE_REJECTED')
        def load(path, name, pin=PREVIOUS):
            module = types.ModuleType(name)
            module.__file__ = str(Path(scratch) / (name + '.py'))
            exec(compile(git('show', pin + ':' + path), module.__file__, 'exec'), module.__dict__)
            return module
        helper = load('tools/enroll_staging_tenant_preview.py', 'reviewed_helper')
        installer = load('tools/enroll_staging_pilot_generation.py', 'reviewed_enrollment')
        installer.ROOT, installer.CONTROL, installer.ACTIVE_TRANSITION = ROOT, CONTROL, MARKER
        hashes = {}
        for name in WORKFLOWS:
            path = '.github/workflows/' + name
            body = git('show', source + ':' + path)
            if (git('show', main + ':' + path) != body or ('ref: ' + CLIENT + '\n').encode() not in body
                    or b'GAMERHQ_STAGING_PILOT_GENERATION: active-pilot-rc11-v10' not in body):
                raise ValueError('WORKFLOW_REGISTRATION_REQUIRED')
            hashes[name] = digest(body)
        old = {name: git('show', PREVIOUS + ':tools/staging_automation/' + name) for name in MODULES}
        new = {name: git('show', source + ':tools/staging_automation/' + name) for name in MODULES | ADDED_MODULES}
        revisions = ROOT / 'automation-controller/revisions'
        previous, target = revisions / PREVIOUS, revisions / source
        worker = ROOT / 'worker'
        for path in (ROOT, CONTROL, revisions.parent, revisions, previous):
            helper.directory(path)
        if git('-c', 'safe.directory=' + str(ROOT/'deployment-worker'), '-C',
               str(ROOT/'deployment-worker'), 'rev-parse', 'HEAD').decode().strip() != helper.WORKER:
            raise ValueError('LEGACY_WORKER_MISMATCH')
        info = worker.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o022:
            raise ValueError('WORKER_DIRECTORY_REJECTED')
        with os.fdopen(os.open(worker/'operation.lock', os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK), 'rb') as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
                raise ValueError('OPERATION_LOCK_REJECTED')
            deadline = time.monotonic() + 120
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ValueError('CONCURRENT_OPERATION_REJECTED')
                    time.sleep(1)
            if os.path.lexists(worker/'access-revoked'):
                raise ValueError('RECOVERY_REQUIRES_OWNER')
            prior_raw = helper.checked(CONTROL/RC10_MARKER)
            prior = json.loads(prior_raw)
            if prior.get('source') != PREVIOUS or prior.get('phase') != 'COMMITTED':
                raise ValueError('ENROLLED_GENERATION_REQUIRED')
            history = {**prior['ancestorSha256'], RC10_MARKER: digest(prior_raw)}
            for name, sha in history.items():
                if Path(name).name != name or digest(helper.checked(CONTROL/name)) != sha:
                    raise ValueError('ANCESTOR_CHANGED')
            enrollment_raw = helper.checked(CONTROL/RC10_ENROLLMENT)
            if history.get(RC10_ENROLLMENT) != digest(enrollment_raw):
                raise ValueError('ANCESTOR_CHANGED')
            enrolled = json.loads(enrollment_raw)
            if enrolled.get('phase') != 'COMMITTED':
                raise ValueError('ENROLLED_GENERATION_REQUIRED')
            original_rc10 = after_map(enrolled)
            original_rc10['entry'] = bytes.fromhex(prior['entryAfter'])
            original_rc10['policy'] = bytes.fromhex(prior['policyAfter'])
            if set(original_rc10) != {'entry','policy','profile','state'}:
                raise ValueError('GENERATION_BINDING_CHANGED')
            journal_raw = helper.checked(worker/RC10_JOURNAL, uid, private=True)
            journal = json.loads(journal_raw)
            marker = CONTROL/MARKER
            paths = {'entry': revisions.parent/'entry.py', 'policy': CONTROL/'automation-policy.json',
                     'profile': CONTROL/'settings/profile.json', 'state': worker/'automation-state.json'}
            def read(name):
                private = name in ('state','profile')
                return helper.checked(paths[name], uid if private else 0, private=private)
            def write(name, body):
                private = name in ('state','profile')
                installer.replace(paths[name], body, uid if private else 0, gid, 0o600 if private else 0o640)
                checkpoint(name)
            if os.path.lexists(marker):
                record = json.loads(helper.checked(marker))
                if (record.get('source') != source or record.get('phase') not in ('PREPARED','COMMITTED')
                        or record.get('ancestorSha256') != history or record.get('incidentSha256') != digest(journal_raw)):
                    raise ValueError('GENERATION_TRANSACTION_CHANGED')
                if record['phase'] == 'COMMITTED':
                    if any(read(row['name']) != bytes.fromhex(row['after']) for row in record['plan']['files'] if row['name'] != 'state'):
                        raise ValueError('GENERATION_STATE_CHANGED')
                    # Committed retries must preserve the new release descriptors
                    # and the historic descriptor bytes even after state advances.
                    before = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
                    old_profile = json.loads(before['profile'])
                    old_state = json.loads(before['state'])
                    verify_rc11_preflight(record.get('qualification',{}),old_state['tenantPilotActivationPrepared'])
                    for key,sha in record['previousReleaseSha256'].items():
                        if digest(helper.checked(Path(old_profile[key]),uid,private=True))!=sha:
                            raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
                    for key,name in (('sdkRelease','sdk.release.json'),('skillRelease','event-manager.release.json')):
                        if digest(helper.checked(CONTROL/'rc11-releases'/name))!=record['releaseSha256'][key]:
                            raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
                    return {'state':'RC11_ACTIVE_GENERATION_ENROLLED','alreadyEnrolled':True,
                            'controllerCommit':source,'activationAuthorized':False,'productionChanged':False}
                original = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
            else:
                original = {name:read(name) for name in paths}
            if os.path.lexists(worker/RC11_JOURNAL):
                raise ValueError('GENERATION_ALREADY_IN_USE')
            if (original['entry'] != original_rc10['entry'] or original['policy'] != original_rc10['policy']
                    or original['profile'] != original_rc10['profile']):
                raise ValueError('GENERATION_BINDING_CHANGED')
            old_policy, old_profile, old_state = (json.loads(original[name]) for name in ('policy','profile','state'))
            if old_policy.get('controllerCommit') != PREVIOUS or old_policy.get('legacyWorkerCommit') != helper.WORKER:
                raise ValueError('CONTROLLER_IDENTITY_REJECTED')
            copy_revision(previous, target, helper, gid, old, new)
            for name, sha in old_policy['tenantAcceptance']['sourceSha256'].items():
                if digest(helper.checked(target/'pilot-source'/name)) != sha:
                    raise ValueError('ACCEPTANCE_SOURCE_REJECTED')
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-RF',str(target)], capture_output=True, check=True, timeout=45)
            # Load only verified pure policy modules under a private package name.
            package = types.ModuleType('_rc11_enrollment_policy')
            package.__path__ = [str(target/'staging_automation')]
            sys.modules[package.__name__] = package
            import importlib
            # A process may retry with a new isolated revision directory.
            for name in tuple(sys.modules):
                if name.startswith(package.__name__ + '.'):
                    del sys.modules[name]
            generation = importlib.import_module(package.__name__ + '.pilot_generation')
            for pin in (generation.RC10_PIN, generation.RC11_PIN):
                git('fetch','--quiet','--depth=1',REPOSITORY,pin['commit'])
                if digest(git('archive','--format=tar',pin['commit'])) != pin['archiveSha256']:
                    raise ValueError('ARCHIVE_PIN_REJECTED')
            policy, profile, state = generation.rc11_upgrade_documents(old_policy, old_profile, old_state, journal,
                source=source, preparation_digest=hashes[WORKFLOWS[0]], cutover_digest=hashes[WORKFLOWS[1]])
            # Keep original RC10 descriptor paths and bytes immutable for the
            # old checkpoint. New generation uses root-owned release files.
            previous_releases = {}
            for key in ('releaseFile', 'sdkReleaseFile'):
                path = Path(old_profile[key])
                if path.parent != CONTROL/'settings':
                    raise ValueError('PROFILE_CHANGED')
                previous_releases[key] = digest(helper.checked(path,uid,private=True))
            profile, releases = generation.rc11_release_documents(profile,CONTROL)
            install_public_inputs(public_dir,profile['artifactRoot'],uid,gid)
            helper.directory(CONTROL/'rc11-releases',gid)
            for path, body in releases.values():
                if os.path.lexists(path):
                    if helper.checked(path) != body:
                        raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
                else:
                    helper.atomic(path,body,gid)
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-RF',str(CONTROL/'rc11-releases')],capture_output=True,check=True,timeout=45)
            desired = {'entry':installer.active_gate(target,history),'policy':encode(policy),
                       'profile':encode(profile),'state':encode(state)}
            plan = enrollment_plan(original,desired)
            expected = {'source':source,'phase':'PREPARED','ancestorSha256':history,
                        'incidentSha256':digest(journal_raw),'previousReleaseSha256':previous_releases,
                        'releaseSha256':{name:digest(body) for name,(_,body) in releases.items()},'plan':plan}
            if os.path.lexists(marker) and record != expected:
                raise ValueError('GENERATION_TRANSACTION_CHANGED')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            # Reuse the reviewed live identity probe; verify the sealed RC10
            # checkpoint and capacity before changing any active binding.
            probe_code = installer.ACTIVE_PROBE
            end = "print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            if probe_code.count(end) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            old_check = "require_baseline_skill(json.loads(open(p['releaseFile']).read()),runtime['version'])"
            if probe_code.count(old_check) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            probe_code = probe_code.replace(old_check,
                "from tools.staging_automation.shallow_packages import require_retained_release\n"
                "require_retained_release(json.loads(open(p['releaseFile']).read()),runtime['version'])")
            probe_code = probe_code.replace(end, PROBE_END)
            probe = ['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                     'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                     'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                     'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                     '--unit=gamerhq-staging-automation-rc11-enrollment-'+uuid.uuid4().hex,
                     '--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes',
                     '--property=ReadWritePaths='+str(worker)+' '+str(ROOT/'backups'),
                     '--property=RestrictSUIDSGID=yes','--property=RuntimeMaxSec=1000s',
                     str(ROOT/'deployment-worker/.venv/bin/python'),'-I','-B','-c',probe_code,str(target)]
            proof = subprocess.run(probe,input=json.dumps({
                'profile':generation.effective_profile(profile,policy),'policy':policy,
                'oldProfile':generation.effective_profile(old_profile,old_policy),'oldPolicy':old_policy,
                'prepared':old_state['tenantPilotActivationPrepared'],'journal':journal}),
                capture_output=True,text=True,check=True,timeout=1030)
            if len(proof.stdout)>4096:
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            evidence = json.loads(proof.stdout)
            if (evidence.get('state') != 'ACTIVE_PILOT_VERIFIED' or evidence.get('admissionPreserved') is not True
                    or evidence.get('hostCommit') != generation.RC10_PIN['commit']
                    or evidence.get('checkpointVerified') is not True
                    or type(evidence.get('backupCount')) is not int
                    or not 0 <= evidence['backupCount'] <= 20):
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            if evidence.get('capacityReady') is not True:
                print(json.dumps({'state':'RC11_CAPACITY_PREFLIGHT_BLOCKED',
                                  'backupCount':evidence['backupCount'],'retentionLimit':20,
                                  'requiredFreeSlots':4,'activationAuthorized':False,'productionChanged':False}))
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            if evidence['backupCount'] > 16:
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            # Verify probe output with the pure immutable package/restore contract.
            verify_rc11_preflight(evidence,old_state['tenantPilotActivationPrepared'])
            if any(digest(helper.checked(Path(old_profile[key]),uid,private=True))!=sha
                   for key,sha in previous_releases.items()):
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            if len(encode(expected)) > 262144:
                raise ValueError('SOURCE_LIMIT')
            installer.replace(marker,encode(expected),0,gid,0o640)
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-F',str(marker)],capture_output=True,check=True,timeout=45)
            checkpoint('PREPARED')
            transition_digest = generation.transition(plan,read,write)
            if (any(digest(helper.checked(Path(old_profile[key]),uid,private=True))!=sha for key,sha in previous_releases.items()) or
                    any(helper.checked(path)!=body for path,body in releases.values()) or
                    helper.checked(worker/RC10_JOURNAL,uid,private=True)!=journal_raw or
                    any(digest(helper.checked(CONTROL/name))!=sha for name,sha in history.items())):
                raise ValueError('INCIDENT_HISTORY_CHANGED')
            installer.replace(marker,encode({**expected,'phase':'COMMITTED','qualification':evidence}),0,gid,0o640)
            checkpoint('COMMITTED')
    return {'state':'RC11_ACTIVE_GENERATION_ENROLLED','controllerCommit':source,
            'generation':'active-pilot-rc11-v10','transitionSha256':transition_digest,
            'incidentPreserved':True,'backupCapacityVerified':True,'offlinePackagesVerified':True,'restoreRehearsalVerified':True,'activationAuthorized':False,'gatewayChanged':False,
            'databaseChanged':False,'discordResourcesChanged':False,'productionChanged':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--approval', required=True)
    parser.add_argument('--public-dir',type=Path,help='Root-owned directory with the two exact downloaded public artifacts')
    args = parser.parse_args()
    try:
        print(json.dumps(enroll(args.commit,args.approval,public_dir=args.public_dir)))
    except Exception as error:
        code = error.args[0] if error.args else None
        print(json.dumps({'state':'RC11_ENROLLMENT_REJECTED','exceptionType':type(error).__name__,
                          'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED',
                          'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
