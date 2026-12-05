"""Owner-local RC10 controller enrollment; no live application mutation."""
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
PREVIOUS = '1ade2b198cd2b479ec9ad2053eaaa1d95ee10010'
APPROVAL = 'ENROLL RC10 ACTIVE PILOT UPGRADE'
MARKER = 'pilot-rc10-upgrade-transition.json'
RC9_MARKER = 'pilot-rc9-upgrade-transition.json'
RC9_JOURNAL = 'tenant-pilot-cutover-rc9-v8.json'
RC10_JOURNAL = 'tenant-pilot-cutover-rc10-v9.json'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
MODULES = frozenset(('bridge.py', 'pilot_generation.py', 'pilot_activation.py',
                     'pilot_cutover.py', 'oidc.py', 'tenant_acceptance.py'))
ADDED_MODULES = frozenset(('rc10_packages.py',))
WORKFLOWS = ('staging-rc10-pilot-prepare.yml', 'staging-rc10-pilot-cutover.yml')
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
count = sum(item.is_dir() for item in Path(p['backupRoot']).glob('tenant-pilot-*'))
try:
 require_backup_capacity(b,4)
 capacity = True
except Denied as error:
 if error.code != 'DISK_BUDGET_REQUIRES_OWNER': raise
 capacity = False
if b.inspect()['Id'] != c['Id'] or b.health()['state'] != 'HOST_READY':
 raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual,
                  'checkpointVerified':True,'backupCount':count,'capacityReady':capacity}))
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


def enroll(source, approval, *, checkpoint=lambda _: None):
    if (os.geteuid() != 0 or approval != APPROVAL or not re.fullmatch('[0-9a-f]{40}', source)
            or source == PREVIOUS):
        raise ValueError('OWNER_APPROVAL_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc10-enrollment-') as scratch:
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
        if git('show', source + ':tools/enroll_staging_rc10.py') != Path(__file__).read_bytes():
            raise ValueError('INSTALLER_SOURCE_MISMATCH')
        allowed = {'.github/workflows/rc10-source-qualification.yml',
                   '.github/workflows/staging-automation-regression.yml',
                   'tools/enroll_staging_rc10.py', 'tests/test_staging_pilot_generation.py',
                   'tests/test_staging_pilot_activation.py', 'tests/test_staging_pilot_enrollment_e2e.py',
                   'tests/test_staging_rc10_packages.py',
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
                    or b'GAMERHQ_STAGING_PILOT_GENERATION: active-pilot-rc10-v9' not in body):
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
            prior_raw = helper.checked(CONTROL/RC9_MARKER)
            prior = json.loads(prior_raw)
            if prior.get('source') != PREVIOUS or prior.get('phase') != 'COMMITTED':
                raise ValueError('ENROLLED_GENERATION_REQUIRED')
            history = {**prior['ancestorSha256'], RC9_MARKER: digest(prior_raw)}
            for name, sha in history.items():
                if Path(name).name != name or digest(helper.checked(CONTROL/name)) != sha:
                    raise ValueError('ANCESTOR_CHANGED')
            original_rc9 = after_map(prior)
            if set(original_rc9) != {'entry','policy','profile','state'}:
                raise ValueError('GENERATION_BINDING_CHANGED')
            journal_raw = helper.checked(worker/RC9_JOURNAL, uid, private=True)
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
                    return {'state':'RC10_ACTIVE_GENERATION_ENROLLED','alreadyEnrolled':True,
                            'controllerCommit':source,'activationAuthorized':False,'productionChanged':False}
                original = {row['name']:bytes.fromhex(row['before']) for row in record['plan']['files']}
            else:
                original = {name:read(name) for name in paths}
            if os.path.lexists(worker/RC10_JOURNAL):
                raise ValueError('GENERATION_ALREADY_IN_USE')
            if (original['entry'] != original_rc9['entry'] or original['policy'] != original_rc9['policy']
                    or original['profile'] != original_rc9['profile']):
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
            package = types.ModuleType('_rc10_enrollment_policy')
            package.__path__ = [str(target/'staging_automation')]
            sys.modules[package.__name__] = package
            import importlib
            # A process may retry with a new isolated revision directory.
            for name in tuple(sys.modules):
                if name.startswith(package.__name__ + '.'):
                    del sys.modules[name]
            generation = importlib.import_module(package.__name__ + '.pilot_generation')
            for pin in (generation.RC9_PIN, generation.RC10_PIN):
                git('fetch','--quiet','--depth=1',REPOSITORY,pin['commit'])
                if digest(git('archive','--format=tar',pin['commit'])) != pin['archiveSha256']:
                    raise ValueError('ARCHIVE_PIN_REJECTED')
            policy, profile, state = generation.rc10_upgrade_documents(old_policy, old_profile, old_state, journal,
                source=source, preparation_digest=hashes[WORKFLOWS[0]], cutover_digest=hashes[WORKFLOWS[1]])
            desired = {'entry':installer.active_gate(target,history),'policy':encode(policy),
                       'profile':encode(profile),'state':encode(state)}
            plan = enrollment_plan(original,desired)
            expected = {'source':source,'phase':'PREPARED','ancestorSha256':history,
                        'incidentSha256':digest(journal_raw),'plan':plan}
            if os.path.lexists(marker) and record != expected:
                raise ValueError('GENERATION_TRANSACTION_CHANGED')
            if any(read(row['name']) not in (bytes.fromhex(row['before']),bytes.fromhex(row['after'])) for row in plan['files']):
                raise ValueError('GENERATION_STATE_CHANGED')
            # Reuse the reviewed live identity probe; verify the sealed RC9
            # checkpoint and capacity before changing any active binding.
            probe_code = installer.ACTIVE_PROBE
            end = "print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            if probe_code.count(end) != 1:
                raise ValueError('PROBE_SOURCE_CHANGED')
            probe_code = probe_code.replace(end, PROBE_END)
            probe = ['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                     'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                     'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                     'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                     '--unit=gamerhq-staging-automation-rc10-enrollment-'+uuid.uuid4().hex,
                     '--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes',
                     '--property=ReadWritePaths='+str(worker)+' '+str(ROOT/'backups'),
                     '--property=RestrictSUIDSGID=yes','--property=RuntimeMaxSec=300s',
                     str(ROOT/'deployment-worker/.venv/bin/python'),'-I','-B','-c',probe_code,str(target)]
            proof = subprocess.run(probe,input=json.dumps({
                'profile':generation.effective_profile(profile,policy),'policy':policy,
                'oldProfile':generation.effective_profile(old_profile,old_policy),'oldPolicy':old_policy,
                'prepared':old_state['tenantPilotActivationPrepared'],'journal':journal}),
                capture_output=True,text=True,check=True,timeout=330)
            if len(proof.stdout)>4096:
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            evidence = json.loads(proof.stdout)
            if (evidence.get('state') != 'ACTIVE_PILOT_VERIFIED' or evidence.get('admissionPreserved') is not True
                    or evidence.get('hostCommit') != generation.RC9_PIN['commit']
                    or evidence.get('checkpointVerified') is not True
                    or type(evidence.get('backupCount')) is not int
                    or not 0 <= evidence['backupCount'] <= 20):
                raise ValueError('PILOT_CHECKPOINT_REJECTED')
            if evidence.get('capacityReady') is not True:
                print(json.dumps({'state':'RC10_CAPACITY_PREFLIGHT_BLOCKED',
                                  'backupCount':evidence['backupCount'],'retentionLimit':20,
                                  'requiredFreeSlots':4,'activationAuthorized':False,'productionChanged':False}))
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            if evidence['backupCount'] > 16:
                raise ValueError('DISK_BUDGET_REQUIRES_OWNER')
            if len(encode(expected)) > 262144:
                raise ValueError('SOURCE_LIMIT')
            installer.replace(marker,encode(expected),0,gid,0o640)
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-F',str(marker)],capture_output=True,check=True,timeout=45)
            checkpoint('PREPARED')
            transition_digest = generation.transition(plan,read,write)
            if (helper.checked(worker/RC9_JOURNAL,uid,private=True)!=journal_raw or
                    any(digest(helper.checked(CONTROL/name))!=sha for name,sha in history.items())):
                raise ValueError('INCIDENT_HISTORY_CHANGED')
            installer.replace(marker,encode({**expected,'phase':'COMMITTED'}),0,gid,0o640)
            checkpoint('COMMITTED')
    return {'state':'RC10_ACTIVE_GENERATION_ENROLLED','controllerCommit':source,
            'generation':'active-pilot-rc10-v9','transitionSha256':transition_digest,
            'incidentPreserved':True,'backupCapacityVerified':True,'activationAuthorized':False,'gatewayChanged':False,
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
        print(json.dumps({'state':'RC10_ENROLLMENT_REJECTED','exceptionType':type(error).__name__,
                          'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED',
                          'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
