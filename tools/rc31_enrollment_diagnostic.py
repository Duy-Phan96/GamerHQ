"""Diagnostic-only RC31 enrollment preflight; never enroll or activate."""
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
import traceback

sys.dont_write_bytecode = True
ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
PREVIOUS = '1b8cb41972498d3865c46477a5b31a9552a978d9'
SOURCE = '36a7a38419b4aaccdb481700e7e74d2a49b68b54'
INSTALLER_SHA256 = '82e7cd72c61db357f097cae5b68d2c005f81df8af6adce773ad4f361c1ee0bb7'
STAGE = 'INITIAL'

def progress(name):
    global STAGE
    STAGE = name
    print(json.dumps({'diagnosticStage':name}),flush=True)

MARKER = 'pilot-rc31-upgrade-transition.json'
RC29_MARKER = 'pilot-rc29-upgrade-transition.json'
RC29_JOURNAL = 'tenant-pilot-cutover-rc29-v28.json'
RC31_JOURNAL = 'tenant-pilot-cutover-rc31-v29.json'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
MODULES = frozenset(('bridge.py', 'pilot_generation.py', 'pilot_activation.py',
                     'pilot_cutover.py', 'oidc.py', 'tenant_acceptance.py'))
ADDED_MODULES = frozenset(('rc31_packages.py', 'rc31_restore.py'))
WORKFLOWS = ('staging-rc31-pilot-prepare.yml', 'staging-rc31-pilot-cutover.yml')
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
from tools.staging_automation.rc31_packages import verify_pair
from tools.staging_automation.rc31_restore import rehearse_restored_tenants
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
 if restore['state']!='DUAL_TENANT_RC31_RESTORE_PASS': raise ValueError('OFFLINE_PROBE_FAILED')
else:
 staged=None
 restore=None
if b.inspect()['Id'] != c['Id'] or b.health()['state'] != 'HOST_READY':
 raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual,
                  'checkpointVerified':True,'backupCount':count,'capacityReady':capacity,
                  'ciRuns':['49092273912','49091599610','49091599612','49033048537','49032288749','49032288711'],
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
    """Reuse the reviewed RC29 ancestor checks, then bind its committed plan."""
    repair = previous['repair']
    diagnostics = previous['diagnostics']
    prior = previous['installer']
    prior.ROOT, prior.CONTROL = ROOT, CONTROL
    previous['rc22'].CONTROL = CONTROL
    history, original, enrolled = prior.predecessor_binding(helper, {
        'repair': repair, 'diagnostics': diagnostics, 'rc22': previous['rc22'],
        'rc23': previous['rc23'], 'rc24': previous['rc24'], 'rc25': previous['rc25'],
        'rc26': previous['rc26'], 'rc27': previous['rc27'], 'installer': previous['rc28']})
    raw = helper.checked(CONTROL/RC29_MARKER)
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
    incident = helper.checked(ROOT/'worker/tenant-pilot-cutover-rc28-v27.json', uid, private=True)
    if digest(incident) != record.get('incidentSha256'):
        raise ValueError('INCIDENT_HISTORY_CHANGED')
    prior.verify_rc29_preflight(record.get('qualification',{}),
        json.loads(before['state'])['tenantPilotActivationPrepared'])
    history = {**history, RC29_MARKER:digest(raw)}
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


def verify_rc31_preflight(evidence, prepared):
    """Pure root-side check of the exact paired receipt; no application imports."""
    package = evidence.get('packageQualification')
    restore = evidence.get('restoreStartupRehearsal')
    image = 'sha256:1d2d5710579f85e51c14db1765731e1d6e0bc383862506331ec5507558a02d05'
    fallback = 'sha256:2c20ed09a4c3a201e93b162cf62da5b63e6937fcd1590776dd54215bfdda9c89'
    sdk = '5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57'
    receipt = prepared.get('preview', {}).get('backupReceiptSha256')
    expected = {'state':'RC31_PAIR_VERIFIED','candidateImage':image,
        'candidateCommit':'24cd87a970870076402d337a421e723ca6cf80b6','fallbackImage':fallback,
        'candidateLayers':21,'sdkVersion':'0.3.3','sdkSha256':sdk,
        'fallbackSdkVersion':'0.3.3','fallbackSdkSha256':sdk,
        'candidateVersion':'0.1.10','fallbackVersion':'0.1.10',
        'skillSha256':'2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'fallbackSkillSha256':'2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293',
        'progressionVersion':'0.3.0','fallbackProgressionVersion':'0.3.0',
        'progressionSha256':'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d',
        'progressionPublicPayloadPreserved':True,'progressionFallbackPayloadPreserved':True,
        'unrelatedSkillPayloadsPreserved':True,'expectedSkillInventoryUnchanged':True,
        'gatewayStarted':False,'activationAuthorized':False}
    expected_restore = {'state':'DUAL_TENANT_RC31_RESTORE_PASS','candidateImage':image,
        'fallbackImage':fallback,'backupReceiptSha256':receipt,'tenantCount':2,
        'candidateVersion':'0.1.10','fallbackVersion':'0.1.10',
        'candidateProgressionVersion':'0.3.0','fallbackProgressionVersion':'0.3.0',
        'eventStatePreserved':True,'progressionStatePreserved':True,'gatewayStarted':False,'schedulerStarted':False}
    if (not isinstance(package,dict) or not isinstance(restore,dict)
            or not isinstance(receipt,str) or not re.fullmatch('[0-9a-f]{64}',receipt)
            or evidence.get('ciRuns') != ['49092273912','49091599610','49091599612','49033048537','49032288749','49032288711']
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


def diagnose():
    source = SOURCE
    if os.geteuid() != 0:
        raise ValueError('ROOT_REQUIRED')
    progress('SOURCE_FETCH')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc31-enrollment-') as scratch:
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
        if digest(git('show', source + ':tools/enroll_staging_rc31.py')) != INSTALLER_SHA256:
            raise ValueError('INSTALLER_SOURCE_MISMATCH')
        allowed = {'.github/workflows/staging-automation-regression.yml',
                   'tools/enroll_staging_rc31.py', 'tests/test_staging_pilot_enrollment_e2e.py',
                   'tests/test_staging_rc31_packages.py', 'tests/test_staging_rc31_source.py',
                   'tests/test_staging_rc31_restore.py',
                   'tests/test_staging_rc31_transition.py', 'tests/test_staging_rc31_enrollment.py',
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
        progress('REGISTERED_WORKFLOW_AND_REVISION_SOURCE')
        helper = load('tools/enroll_staging_tenant_preview.py', 'reviewed_helper')
        original_directory = helper.directory
        def existing_directory(path, gid=None):
            if not os.path.lexists(path):
                raise ValueError('DIAGNOSTIC_REVISION_MISSING')
            original_directory(path)
        def no_write(*args, **kwargs):
            raise ValueError('DIAGNOSTIC_REVISION_INCOMPLETE')
        helper.directory = existing_directory
        helper.atomic = no_write
        installer = load('tools/enroll_staging_pilot_generation.py', 'reviewed_enrollment')
        installer.ROOT, installer.CONTROL, installer.ACTIVE_TRANSITION = ROOT, CONTROL, MARKER
        hashes = {}
        for name in WORKFLOWS:
            path = '.github/workflows/' + name
            body = git('show', source + ':' + path)
            if (git('show', main + ':' + path) != body or ('ref: ' + CLIENT + '\n').encode() not in body
                    or b'GAMERHQ_STAGING_PILOT_GENERATION: active-pilot-rc31-v29' not in body):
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
            progress('LOCKED_PREDECESSOR_AND_STATE')
            if os.path.lexists(CONTROL/MARKER) or os.path.lexists(worker/RC31_JOURNAL):
                raise ValueError('EXISTING_TRANSITION_REQUIRES_REVIEW')
            repair = load('tools/enroll_staging_rc21_prepare_repair.py', 'reviewed_rc21_repair')
            diagnostics = load('tools/enroll_staging_rc21_prepare_diagnostics.py', 'reviewed_rc21_diagnostics')
            rc22 = load('tools/enroll_staging_rc22.py', 'reviewed_rc22_installer')
            rc23 = load('tools/enroll_staging_rc23.py', 'reviewed_rc23_installer')
            rc24 = load('tools/enroll_staging_rc24.py', 'reviewed_rc24_installer')
            rc25 = load('tools/enroll_staging_rc25.py', 'reviewed_rc25_installer')
            rc26 = load('tools/enroll_staging_rc26.py', 'reviewed_rc26_installer')
            rc27 = load('tools/enroll_staging_rc27.py', 'reviewed_rc27_installer')
            rc28 = load('tools/enroll_staging_rc28.py', 'reviewed_rc28_installer')
            prior = load('tools/enroll_staging_rc29.py', 'reviewed_rc29_installer')
            history, original_rc29, enrolled = predecessor_binding(helper, {
                'repair':repair,'diagnostics':diagnostics,'rc22':rc22,'rc23':rc23,'rc24':rc24,'rc25':rc25,'rc26':rc26,'rc27':rc27,'rc28':rc28,'installer':prior})
            recorded_releases = enrolled.get('previousReleaseSha256', {})
            if set(recorded_releases) != {'releaseFile', 'sdkReleaseFile'}:
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if any(not isinstance(sha,str) or not re.fullmatch('[0-9a-f]{64}',sha)
                   for sha in recorded_releases.values()):
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if set(original_rc29) != {'entry','policy','profile','state'}:
                raise ValueError('GENERATION_BINDING_CHANGED')
            journal_raw = helper.checked(worker/RC29_JOURNAL, uid, private=True)
            journal = json.loads(journal_raw)
            marker = CONTROL/MARKER
            paths = {'entry': revisions.parent/'entry.py', 'policy': CONTROL/'automation-policy.json',
                     'profile': CONTROL/'settings/profile.json', 'state': worker/'automation-state.json'}
            def read(name):
                private = name in ('state','profile')
                return helper.checked(paths[name], uid if private else 0, private=private)
            original = {name:read(name) for name in paths}
            if (original['entry'] != original_rc29['entry'] or original['policy'] != original_rc29['policy']
                    or original['profile'] != original_rc29['profile']):
                raise ValueError('GENERATION_BINDING_CHANGED')
            old_policy, old_profile, old_state = (json.loads(original[name]) for name in ('policy','profile','state'))
            if old_policy.get('controllerCommit') != PREVIOUS or old_policy.get('legacyWorkerCommit') != helper.WORKER:
                raise ValueError('CONTROLLER_IDENTITY_REJECTED')
            progress('VERIFY_EXISTING_REVISION_BYTES')
            copy_revision(previous, target, helper, gid, old, new)
            for name, sha in old_policy['tenantAcceptance']['sourceSha256'].items():
                if digest(helper.checked(target/'pilot-source'/name)) != sha:
                    raise ValueError('ACCEPTANCE_SOURCE_REJECTED')
            # Diagnostic does not alter SELinux labels or installed files.
            progress('HOST_SOURCE_AND_GENERATION')
            # Load only verified pure policy modules under a private package name.
            package = types.ModuleType('_rc31_enrollment_policy')
            package.__path__ = [str(target/'staging_automation')]
            sys.modules[package.__name__] = package
            import importlib
            # A process may retry with a new isolated revision directory.
            for name in tuple(sys.modules):
                if name.startswith(package.__name__ + '.'):
                    del sys.modules[name]
            generation = importlib.import_module(package.__name__ + '.pilot_generation')
            for pin in (generation.RC29_PIN, generation.RC31_PIN):
                git('fetch','--quiet','--depth=1',REPOSITORY,pin['commit'])
                if digest(git('archive','--format=tar',pin['commit'])) != pin['archiveSha256']:
                    raise ValueError('ARCHIVE_PIN_REJECTED')
            generation.verify_rc31_source_delta(git)
            if any(digest(helper.checked(CONTROL/name)) != sha for name, sha in history.items()):
                raise ValueError('ANCESTOR_CHANGED')
            policy, profile, state = generation.rc31_upgrade_documents(old_policy, old_profile, old_state, journal,
                source=source, preparation_digest=hashes[WORKFLOWS[0]], cutover_digest=hashes[WORKFLOWS[1]])
            # Preserve the exact accepted RC29 descriptors and both private wheels.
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
            if os.path.lexists(marker):
                raise ValueError('EXISTING_TRANSITION_REQUIRES_REVIEW')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            # Reuse the reviewed live identity probe; verify the sealed RC29
            # checkpoint and capacity before changing any active binding.
            probe_code = installer.ACTIVE_PROBE
            end = "print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            if probe_code.count(end) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            old_check = "require_baseline_skill(json.loads(open(p['releaseFile']).read()),runtime['version'])"
            if probe_code.count(old_check) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            probe_code = probe_code.replace(old_check,
                "from tools.staging_automation.rc31_packages import require_retained_release\n"
                "require_retained_release(json.loads(open(p['releaseFile']).read()),runtime['version'])")
            probe_code = probe_code.replace(end, PROBE_END)
            progress('ISOLATED_BRIDGE_PROBE')
            for anchor, name in (
                ('validate_policy(q)', 'POLICY'),
                ('verify_rootless(p)', 'ROOTLESS'),
                ('c=b.inspect()', 'BASELINE_INSPECT'),
                ('verify_local_artifacts(p)', 'LOCAL_ARTIFACTS'),
                ('runtime=b.skill()', 'SKILL_HEALTH'),
                ('tx.verify_checkpoint(record,recovery=True)', 'CHECKPOINT'),
                ('verify_live_storage(b,c)', 'LIVE_STORAGE'),
                ("verify_candidate_ci(q,q['tenantPilotActivation'])", 'CANDIDATE_CI'),
                ("verify_candidate_ci(packet['oldPolicy'],packet['oldPolicy']['tenantPilotActivation'])", 'FALLBACK_CI'),
                ('require_backup_capacity(b,4)', 'CAPACITY'),
                ('staged=verify_pair(b)', 'PACKAGE_PAIR'),
                ("restore=rehearse_restored_tenants(b,staged['candidateImage'],c['Image'],packet['prepared']['preview'])", 'RESTORE')):
                pattern = re.compile(r'^([ ]*)'+re.escape(anchor)+r'$',re.M)
                probe_code, count = pattern.subn(lambda m:m[1]+"print('DIAG_STAGE="+name+"',file=sys.stderr,flush=True)\n"+m[0],probe_code)
                if count != 1:
                    raise ValueError('PROBE_SOURCE_CHANGED')
            probe = ['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                     'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                     'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                     'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                     '--unit=gamerhq-staging-automation-rc31-enrollment-'+uuid.uuid4().hex,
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
                    or evidence.get('hostCommit') != generation.RC29_PIN['commit']
                    or evidence.get('checkpointVerified') is not True
                    or type(evidence.get('backupCount')) is not int
                    or not 0 <= evidence['backupCount'] <= 20):
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            if evidence.get('capacityReady') is not True:
                print(json.dumps({'state':'RC31_CAPACITY_PREFLIGHT_BLOCKED',
                                  'backupCount':evidence['backupCount'],'retentionLimit':20,
                                  'requiredFreeSlots':4,'activationAuthorized':False,'productionChanged':False}))
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            if evidence['backupCount'] > 16:
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            # Verify probe output with the pure immutable package/restore contract.
            verify_rc31_preflight(evidence,old_state['tenantPilotActivationPrepared'])
            if release_hashes(old_profile,helper) != previous_releases:
                raise ValueError('RELEASE_DESCRIPTOR_CHANGED')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            if any(read(name) != body for name,body in original.items()) or os.path.lexists(marker) or os.path.lexists(worker/RC31_JOURNAL):
                raise ValueError('DIAGNOSTIC_STATE_CHANGED')
            return {'state':'RC31_ENROLLMENT_DIAGNOSTIC_PASS','generation':'active-pilot-rc29-v28',
                    'backupCount':evidence['backupCount'],'activationAuthorized':False,'productionChanged':False}

def failure(error):
    out={'state':'RC31_ENROLLMENT_DIAGNOSTIC_FAILED','stage':STAGE,
         'exceptionType':type(error).__name__,'activationAuthorized':False,'productionChanged':False}
    code=error.args[0] if error.args else None
    if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code):
        out['reason']=code
    out['frames']=[{'file':Path(f.filename).name,'line':f.lineno,'function':f.name}
                   for f in traceback.extract_tb(error.__traceback__)[-8:]]
    if isinstance(error,subprocess.CalledProcessError):
        out['returnCode']=error.returncode
        raw=error.stderr or ''
        if isinstance(raw,bytes):
            raw=raw.decode('utf-8','replace')
        markers=re.findall(r'^DIAG_STAGE=([A-Z_]{3,32})$',raw,re.M)
        if markers:
            out['lastProbeStage']=markers[-1]
        codes=re.findall(r'^(?:[\w.]+\.)?(?:Denied|ValueError|HostHealthFailure|RuntimeError): ([A-Z_]{3,64})$',raw,re.M)
        if codes:
            out['childReason']=codes[-1]
        out['childFrames']=[{'file':Path(f).name,'line':int(n)}
                            for f,n in re.findall(r'File "([^"\n]+)", line (\d+)',raw)[-12:]
                            if re.fullmatch(r'[A-Za-z0-9_.<>-]+',Path(f).name)]
        lower=raw.lower()
        for tag,words in {
            'GIT_AUTH':['could not read username','authentication failed','repository not found'],
            'GIT_REF':['could not find remote ref','not our ref','bad object','invalid object name'],
            'NETWORK':['could not resolve host','connection timed out','failed to connect'],
            'USER_BUS':['failed to connect to bus','no medium found','failed to start transient service'],
            'PERMISSION':['permission denied','operation not permitted'],
            'SELINUX':['restorecon','selinux'],
        }.items():
            if any(w in lower for w in words):
                out.setdefault('categories',[]).append(tag)
    return out

if __name__ == '__main__':
    try:
        print(json.dumps(diagnose(),indent=2))
    except Exception as error:
        print(json.dumps(failure(error),indent=2))
        raise SystemExit(1) from None
