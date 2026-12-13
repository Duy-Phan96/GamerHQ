"""Owner-local RC33 controller enrollment; no live application mutation."""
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
PREVIOUS = '903c92b3cba6c85b17be76a43fe0eb6fddb812d8'
APPROVAL = 'ENROLL RC33 ACTIVE PILOT UPGRADE'
MARKER = 'pilot-rc33-upgrade-transition.json'
RC32_MARKER = 'pilot-rc32-upgrade-transition.json'
RC32_JOURNAL = 'tenant-pilot-cutover-rc32-v30.json'
RC33_JOURNAL = 'tenant-pilot-cutover-rc33-v31.json'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
MODULES = frozenset(('bridge.py', 'pilot_generation.py', 'pilot_activation.py',
                     'pilot_cutover.py', 'oidc.py', 'tenant_acceptance.py'))
ADDED_MODULES = frozenset(('rc33_packages.py', 'rc33_restore.py'))
WORKFLOWS = ('staging-rc33-pilot-prepare.yml', 'staging-rc33-pilot-cutover.yml')
CLIENT = '2a2b08b8d3c8165d7a70ced3c667024ba219b0ac'


PROBE_END = r'''
from pathlib import Path
from tools.staging_automation.pilot_cutover import PilotCutover
from tools.staging_automation.pilot_activation import require_backup_capacity, verify_candidate_ci
from staging_automation.bridge import prepare_failure_evidence
from tools.staging_automation.backend import verify_live_storage
from tools.staging_automation.policy import Denied
old = HostBackend(packet['oldProfile'],packet['oldPolicy'])
tx = PilotCutover(old,packet['prepared'],packet['oldProfile']['baseImage'],packet['journal']['activationRun'])
record = tx.load()
if record != packet['journal'] or record['phase'] != 'PILOT_ACTIVE':
 raise ValueError('PILOT_CHECKPOINT_REJECTED')
tx.verify_checkpoint(record,recovery=True)
verify_live_storage(b,c)
verify_candidate_ci(q,q['tenantPilotActivation'])
verify_candidate_ci(packet['oldPolicy'],packet['oldPolicy']['tenantPilotActivation'])
try:
 raise TypeError('not-for-audit')
except TypeError as error:
 if prepare_failure_evidence(error)!=[{'exceptionType':'TypeError','frames':[]}]:
  raise ValueError('DIAGNOSTIC_CONTRACT_REJECTED')
from tools.staging_automation.rc33_packages import verify_pair
from tools.staging_automation.rc33_restore import rehearse_restored_tenants
count = sum(item.is_dir() for item in Path(p['backupRoot']).glob('tenant-pilot-*'))
try:
 require_backup_capacity(b,4)
 capacity = True
except Denied as error:
 if error.code != 'DISK_BUDGET_REQUIRES_OWNER': raise
 capacity = False
# Re-attest the exact already built candidate; do not rebuild or load private artifacts.
if capacity:
 staged=verify_pair(b)
 restore=rehearse_restored_tenants(b,staged['candidateImage'],c['Image'],packet['prepared']['preview'])
 if restore['state']!='DUAL_TENANT_RC33_RESTORE_PASS': raise ValueError('OFFLINE_PROBE_FAILED')
else:
 staged=None
 restore=None
if b.inspect()['Id'] != c['Id'] or b.health()['state'] != 'HOST_READY':
 raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual,
                  'checkpointVerified':True,'backupCount':count,'capacityReady':capacity,
                  'ciRuns':['49143579401','49142368371','49142368402','49110860052','49110649073','49110649089'],
                  'diagnosticContractVerified':True,
                  'packageQualification':staged,'restoreStartupRehearsal':restore}))
'''


def digest(body):
    return hashlib.sha256(body).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def after_map(record):
    rows = record['plan']['files']
    if len(rows) != 4 or {row['name'] for row in rows} != {'entry','policy','profile','state'}:
        raise ValueError('GENERATION_BINDING_CHANGED')
    return {row['name']: bytes.fromhex(row['after']) for row in rows}



def predecessor_binding(helper, previous):
    """Reuse the reviewed RC32 ancestor checks, then bind its committed plan."""
    prior = previous['installer']
    prior.ROOT, prior.CONTROL = ROOT, CONTROL
    history, original, enrolled = prior.predecessor_binding(helper, {
        'repair': previous['repair'], 'diagnostics': previous['diagnostics'],
        'rc22': previous['rc22'], 'rc23': previous['rc23'], 'rc24': previous['rc24'],
        'rc25': previous['rc25'], 'rc26': previous['rc26'], 'rc27': previous['rc27'],
        'rc28': previous['rc28'], 'rc29': previous['rc29'], 'installer': previous['rc31']})
    raw = helper.checked(CONTROL/RC32_MARKER)
    record = json.loads(raw)
    if (record.get('source') != PREVIOUS or record.get('phase') != 'COMMITTED'
            or record.get('ancestorSha256') != history
            or record.get('previousReleaseSha256') != enrolled.get('previousReleaseSha256')):
        raise ValueError('ANCESTOR_CHANGED')
    before = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
    after = after_map(record)
    if (set(before) != set(after)
            or any(before[name] != original[name] for name in ('entry','policy','profile'))
            or json.loads(after['policy']).get('controllerCommit') != PREVIOUS):
        raise ValueError('GENERATION_BINDING_CHANGED')
    uid = pwd.getpwnam('gamerhq-staging-bridge').pw_uid
    incident = helper.checked(ROOT/'worker/tenant-pilot-cutover-rc31-v29.json', uid, private=True)
    if digest(incident) != record.get('incidentSha256'):
        raise ValueError('INCIDENT_HISTORY_CHANGED')
    prior.verify_rc32_preflight(record.get('qualification',{}),
        json.loads(before['state'])['tenantPilotActivationPrepared'])
    history = {**history, RC32_MARKER:digest(raw)}
    return history, after, record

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


def verify_rc33_preflight(evidence, prepared):
    """Pure root-side check of the exact paired receipt; no application imports."""
    package = evidence.get('packageQualification')
    restore = evidence.get('restoreStartupRehearsal')
    image = 'sha256:3631517490007141a87da56a1d7fa9521952c3f33bb157178244b6b646d78424'
    fallback = 'sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7'
    sdk = '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57'
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    expected = {'state':'RC33_PAIR_VERIFIED','candidateImage':image,
        'candidateCommit':'de5ad4f6be004494e6b20d4da11b18260c8c9613','fallbackImage':fallback,
        'candidateLayers':21,'sdkVersion':'0.3.3','sdkSha256':sdk,
        'fallbackSdkVersion':'0.3.3','fallbackSdkSha256':sdk,
        'candidateVersion':'0.1.12','fallbackVersion':'0.1.11',
        'skillSha256':'3171a854321c49133bd04565e795dffd38a26673d664ae720cd99b259c93b685',
        'fallbackSkillSha256':'66a11b0d338c9d9f15b3484ac13018ff8848993a27f8de05aa17ed76958641e3',
        'progressionVersion':'0.3.0','fallbackProgressionVersion':'0.3.0',
        'progressionSha256':'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved':True,'progressionFallbackPayloadPreserved':True,
        'unrelatedSkillPayloadsPreserved':True,'expectedSkillInventoryDeltaVerified':True,
        'gatewayStarted':False,'activationAuthorized':False}
    expected_restore = {'state':'DUAL_TENANT_RC33_RESTORE_PASS','candidateImage':image,
        'fallbackImage':fallback,'backupReceiptSha256':receipt,'tenantCount':2,
        'candidateVersion':'0.1.12','fallbackVersion':'0.1.11',
        'candidateProgressionVersion':'0.3.0','fallbackProgressionVersion':'0.3.0',
        'eventStatePreserved':True,'progressionStatePreserved':True,'gatewayStarted':False,'schedulerStarted':False}
    if (not isinstance(package,dict) or not isinstance(restore,dict)
            or not isinstance(receipt,str) or not re.fullmatch('[0-9a-f]{64}',receipt)
            or evidence.get('ciRuns') != ['49143579401','49142368371','49142368402','49110860052','49110649073','49110649089']
            or evidence.get('diagnosticContractVerified') is not True
            or type(package.get('candidateLayers')) is not int
            or type(restore.get('tenantCount')) is not int
            or package != expected or restore != expected_restore
            or any(package.get(key) is not value for key,value in expected.items() if isinstance(value,bool))
            or any(restore.get(key) is not value for key,value in expected_restore.items() if isinstance(value,bool))):
        raise ValueError('OFFLINE_PROBE_FAILED')


def release_hashes(profile, helper):
    """Both retained RC14 release descriptors are root-owned and reused byte-for-byte."""
    result = {}
    for key, name, sha in (
        ('releaseFile','event-manager.release.json','df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68'),
        ('sdkReleaseFile','sdk.release.json','afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f'),
    ):
        path = CONTROL/'rc11-releases'/name
        if Path(profile[key]) != path:
            raise ValueError('PROFILE_CHANGED')
        body = helper.checked(path)
        if json.loads(body).get('sha256') != sha:
            raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
        result[key] = digest(body)
    return result


def enroll(source, approval, *, checkpoint=lambda _: None):
    if (os.geteuid() != 0 or approval != APPROVAL or not re.fullmatch('[0-9a-f]{40}', source)
            or source == PREVIOUS):
        raise ValueError('OWNER_APPROVAL_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc33-enrollment-') as scratch:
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
        if git('show', source + ':tools/enroll_staging_rc33.py') != Path(__file__).read_bytes():
            raise ValueError('INSTALLER_SOURCE_MISMATCH')
        allowed = {'.github/workflows/staging-automation-regression.yml',
                   'tools/enroll_staging_rc33.py', 'tests/test_staging_pilot_enrollment_e2e.py',
                   'tests/test_staging_rc33_packages.py', 'tests/test_staging_rc33_source.py',
                   'tests/test_staging_rc33_restore.py',
                   'tests/test_staging_rc33_transition.py', 'tests/test_staging_rc33_enrollment.py',
                   *('.github/workflows/'+name for name in WORKFLOWS),
                   *('tools/staging_automation/'+name for name in MODULES | ADDED_MODULES)}
        if (set(git('diff','--no-renames','--name-only',PREVIOUS,source).decode().splitlines()) != allowed
                or git('diff','--no-renames','--diff-filter=D','--name-only',PREVIOUS,source)):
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
                    or b'GAMERHQ_STAGING_PILOT_GENERATION: active-pilot-rc33-v31' not in body):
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
            repair = load('tools/enroll_staging_rc21_prepare_repair.py', 'reviewed_rc21_repair')
            diagnostics = load('tools/enroll_staging_rc21_prepare_diagnostics.py', 'reviewed_rc21_diagnostics')
            rc22 = load('tools/enroll_staging_rc22.py', 'reviewed_rc22_installer')
            rc23 = load('tools/enroll_staging_rc23.py', 'reviewed_rc23_installer')
            rc24 = load('tools/enroll_staging_rc24.py', 'reviewed_rc24_installer')
            rc25 = load('tools/enroll_staging_rc25.py', 'reviewed_rc25_installer')
            rc26 = load('tools/enroll_staging_rc26.py', 'reviewed_rc26_installer')
            rc27 = load('tools/enroll_staging_rc27.py', 'reviewed_rc27_installer')
            rc28 = load('tools/enroll_staging_rc28.py', 'reviewed_rc28_installer')
            rc29 = load('tools/enroll_staging_rc29.py', 'reviewed_rc29_installer')
            rc31 = load('tools/enroll_staging_rc31.py', 'reviewed_rc31_installer')
            prior = load('tools/enroll_staging_rc32.py', 'reviewed_rc32_installer')
            history, original_rc32, enrolled = predecessor_binding(helper, {
                'repair':repair,'diagnostics':diagnostics,'rc22':rc22,'rc23':rc23,'rc24':rc24,'rc25':rc25,'rc26':rc26,'rc27':rc27,'rc28':rc28,'rc29':rc29,'rc31':rc31,'installer':prior})
            recorded_releases = enrolled.get('previousReleaseSha256', {})
            if set(recorded_releases) != {'releaseFile', 'sdkReleaseFile'}:
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if any(not isinstance(sha,str) or not re.fullmatch('[0-9a-f]{64}',sha)
                   for sha in recorded_releases.values()):
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if set(original_rc32) != {'entry','policy','profile','state'}:
                raise ValueError('GENERATION_BINDING_CHANGED')
            journal_raw = helper.checked(worker/RC32_JOURNAL, uid, private=True)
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
                    before = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
                    old_profile = json.loads(before['profile'])
                    old_state = json.loads(before['state'])
                    verify_rc33_preflight(record.get('qualification',{}),old_state['tenantPilotActivationPrepared'])
                    if release_hashes(old_profile,helper) != record['previousReleaseSha256'] or record['previousReleaseSha256'] != recorded_releases:
                        raise ValueError('RELEASE_DESCRIPTOR_CHANGED')

                    return {'state':'RC33_ACTIVE_GENERATION_ENROLLED','alreadyEnrolled':True,
                            'controllerCommit':source,'activationAuthorized':False,'productionChanged':False}
                original = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
            else:
                original = {name:read(name) for name in paths}
            if os.path.lexists(worker/RC33_JOURNAL):
                raise ValueError('GENERATION_ALREADY_IN_USE')
            if (original['entry'] != original_rc32['entry'] or original['policy'] != original_rc32['policy']
                    or original['profile'] != original_rc32['profile']):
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
            package = types.ModuleType('_rc33_enrollment_policy')
            package.__path__ = [str(target/'staging_automation')]
            sys.modules[package.__name__] = package
            import importlib
            # A process may retry with a new isolated revision directory.
            for name in tuple(sys.modules):
                if name.startswith(package.__name__ + '.'):
                    del sys.modules[name]
            generation = importlib.import_module(package.__name__ + '.pilot_generation')
            for pin in (generation.RC32_PIN, generation.RC33_PIN):
                git('fetch','--quiet','--depth=1',REPOSITORY,pin['commit'])
                if digest(git('archive','--format=tar',pin['commit'])) != pin['archiveSha256']:
                    raise ValueError('ARCHIVE_PIN_REJECTED')
            generation.verify_rc33_source_delta(git)
            if any(digest(helper.checked(CONTROL/name)) != sha for name, sha in history.items()):
                raise ValueError('ANCESTOR_CHANGED')
            policy, profile, state = generation.rc33_upgrade_documents(old_policy, old_profile, old_state, journal,
                source=source, preparation_digest=hashes[WORKFLOWS[0]], cutover_digest=hashes[WORKFLOWS[1]])
            # Preserve the exact accepted RC32 descriptors and both private wheels.
            previous_releases = release_hashes(old_profile,helper)
            if previous_releases != recorded_releases:
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if any(profile[key] != old_profile[key] for key in ('releaseFile','sdkReleaseFile')):
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')

            desired = {'entry':installer.active_gate(target,history),'policy':encode(policy),
                       'profile':encode(profile),'state':encode(state)}
            plan = enrollment_plan(original,desired)
            expected = {'source':source,'phase':'PREPARED','ancestorSha256':history,
                        'incidentSha256':digest(journal_raw),'previousReleaseSha256':previous_releases,'plan':plan}
            if os.path.lexists(marker) and record != expected:
                raise ValueError('GENERATION_TRANSACTION_CHANGED')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            # Reuse the reviewed live identity probe; verify the sealed RC32
            # checkpoint and capacity before changing any active binding.
            probe_code = installer.ACTIVE_PROBE
            end = "print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            if probe_code.count(end) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            old_check = "require_baseline_skill(json.loads(open(p['releaseFile']).read()),runtime['version'])"
            if probe_code.count(old_check) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            probe_code = probe_code.replace(old_check,
                "from tools.staging_automation.rc33_packages import require_retained_release\n"
                "require_retained_release(json.loads(open(p['releaseFile']).read()),runtime['version'])")
            probe_code = probe_code.replace(end, PROBE_END)
            probe = ['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                     'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                     'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                     'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                     '--unit=gamerhq-staging-automation-rc33-enrollment-'+uuid.uuid4().hex,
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
                    or evidence.get('hostCommit') != generation.RC32_PIN['commit']
                    or evidence.get('checkpointVerified') is not True
                    or type(evidence.get('backupCount')) is not int
                    or not 0 <= evidence['backupCount'] <= 20):
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            if evidence.get('capacityReady') is not True:
                print(json.dumps({'state':'RC33_CAPACITY_PREFLIGHT_BLOCKED',
                                  'backupCount':evidence['backupCount'],'retentionLimit':20,
                                  'requiredFreeSlots':4,'activationAuthorized':False,'productionChanged':False}))
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            if evidence['backupCount'] > 16:
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            # Verify probe output with the pure immutable package/restore contract.
            verify_rc33_preflight(evidence,old_state['tenantPilotActivationPrepared'])
            if release_hashes(old_profile,helper) != previous_releases:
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
            if (release_hashes(old_profile,helper) != previous_releases or
                    helper.checked(worker/RC32_JOURNAL,uid,private=True)!=journal_raw or
                    any(digest(helper.checked(CONTROL/name))!=sha for name,sha in history.items())):
                raise ValueError('INCIDENT_HISTORY_CHANGED')
            installer.replace(marker,encode({**expected,'phase':'COMMITTED','qualification':evidence}),0,gid,0o640)
            checkpoint('COMMITTED')
    return {'state':'RC33_ACTIVE_GENERATION_ENROLLED','controllerCommit':source,
            'generation':'active-pilot-rc33-v31','transitionSha256':transition_digest,
            'incidentPreserved':True,'backupCapacityVerified':True,'offlinePackagesVerified':True,'restoreRehearsalVerified':True,'ciBindingVerified':True,
            'diagnosticContractVerified':True,'activationAuthorized':False,'gatewayChanged':False,
            'databaseChanged':False,'discordResourcesChanged':False,'productionChanged':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--approval', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(enroll(args.commit,args.approval)))
    except Exception as error:
        code = error.args[0] if error.args else None
        print(json.dumps({'state':'RC33_ENROLLMENT_REJECTED','exceptionType':type(error).__name__,
                          'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED',
                          'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
