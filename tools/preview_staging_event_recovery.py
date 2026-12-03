"""Owner-local, immutable GET-only preview using the existing Staging sandbox.

No installed controller, OIDC policy, workflow, journal or checkpoint is changed.
The enrolled Bridge has no recovery-preview operation and tenant-acceptance
requires HOST_READY. This narrowly scoped owner tool deliberately inspects a
degraded Skill without weakening enrollment or activation health gates.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import uuid

ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
HOST = '151acb38cfbea47184ed460525701ed8aeee90ce'
CONTROLLER = '15e8fc890cf903d1e46a0d5b40bcb81fb3a6ab5e'
REPAIR = 'pilot-rc6-controller-repair-transition.json'
ORIGINAL = 'pilot-rc6-upgrade-transition.json'
JOURNAL = 'tenant-pilot-cutover-rc6-v5.json'
FILES = ('hosts/gamerhq/event_recovery.py', 'tools/event_recovery_collect.py')
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
COHORT = {'applicationId': '1567098530525351976', 'guildIds': ['1567098041641738331', '1571908030532948129']}
_stage = 'OWNER_PREFLIGHT'
WORKER_STAGES = frozenset(('IMPORT_INSTALLED_SOURCE', 'ROOTLESS_DAEMON', 'ACTIVE_CONTAINER',
                          'CHECKPOINT', 'BACKUP_CAPACITY', 'GET_ONLY_COLLECTION', 'FINAL_CONTAINER'))
WORKER_REASONS = frozenset(('SANDBOX_CHECK_FAILED', 'ACTIVE_RC6_REQUIRED', 'PILOT_CHECKPOINT_REJECTED',
                           'STAGING_CONTAINER_CHANGED', 'RECOVERY_REQUIRES_OWNER', 'HOST_OPERATION_FAILED'))


class SandboxFailure(ValueError):
    def __init__(self, reason, stage):
        super().__init__(reason)
        self.stage = stage

CONTAINER = r'''
import sys,json,hashlib,types
sys.dont_write_bytecode=True
sys.path.insert(0,'/app')
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
packet=json.load(sys.stdin)
for path in ('hosts/gamerhq/event_recovery.py','tools/event_recovery_collect.py'):
 body=packet['sources'][path]
 if hashlib.sha256(body.encode()).hexdigest()!=packet['hashes'][path]:raise ValueError('SOURCE_REJECTED')
 name=path[:-3].replace('/','.')
 module=types.ModuleType(name);module.__file__='/app/'+path;sys.modules[name]=module
 exec(compile(body,module.__file__,'exec'),module.__dict__)
from database import db
try:
 with db.read_only():result=sys.modules['tools.event_recovery_collect'].main()
except Exception as error:
 from hosts.gamerhq.event_recovery import RecoveryRejected
 reason=str(error) if isinstance(error,RecoveryRejected) else 'GET_ONLY_COLLECTION_FAILED'
 result={'state':'EVENT_RECOVERY_PREVIEW_REJECTED','reason':reason,
 'databaseChanged':False,'discordResourcesChanged':False,'gatewayChanged':False,
 'productionChanged':False,'applyAuthorized':False}
print(json.dumps(result,separators=(',',':')))
'''

WORKER = r'''
import sys,json,os
from pathlib import Path
sys.dont_write_bytecode=True
stage='IMPORT_INSTALLED_SOURCE'
def failure(kind,error,trace):
 reason='SANDBOX_CHECK_FAILED'
 code=getattr(error,'code',None)
 if code in {'PILOT_CHECKPOINT_REJECTED','RECOVERY_REQUIRES_OWNER','HOST_OPERATION_FAILED'}:reason=code
 if type(error) is ValueError and error.args and error.args[0] in {
  'ACTIVE_RC6_REQUIRED','PILOT_CHECKPOINT_REJECTED','STAGING_CONTAINER_CHANGED'}:reason=error.args[0]
 print(json.dumps({'workerFailure':{'stage':stage,'reason':reason}}))
sys.excepthook=failure
packet=json.load(sys.stdin)
revision=Path(sys.argv[1])
sys.path[:0]=[str(revision/'pilot-source'),'/opt/gamerhq-staging/deployment-worker']
import tools
tools.__path__.insert(0,str(revision))
from tools.staging_dispatch import environment
values=environment();os.environ.clear();os.environ.update(values)
from hosts.gamerhq.staging_rootless import verify_rootless
from tools.staging_automation.backend import HostBackend
from tools.staging_automation.pilot_generation import effective_profile
from tools.staging_automation.pilot_cutover import PilotCutover
from tools.staging_automation.pilot_activation import require_backup_capacity
from tools.staging_automation.policy import Denied
p=effective_profile(packet['profile'],packet['policy'])
stage='ROOTLESS_DAEMON'
verify_rootless(p)
b=HostBackend(p,packet['policy'])
stage='ACTIVE_CONTAINER'
c=b.inspect()
if (c['State'].get('Running') is not True or c['State'].get('Health',{}).get('Status')!='healthy'
 or c['Image']!=packet['state']['approvedImage']
 or c['Config'].get('Labels',{}).get('org.opencontainers.image.revision')!=packet['host']):
 raise ValueError('ACTIVE_RC6_REQUIRED')
stage='CHECKPOINT'
tx=PilotCutover(b,packet['state']['tenantPilotActivationPrepared'],p['baseImage'],packet['journal']['activationRun'])
record=tx.load()
if record!=packet['journal'] or record.get('phase')!='PILOT_ACTIVE' or c['Image']!=tx.candidate:raise ValueError('PILOT_CHECKPOINT_REJECTED')
tx.verify_checkpoint(record,recovery=True)
stage='BACKUP_CAPACITY'
try:
 require_backup_capacity(b,4);capacity=True
except Denied as error:
 if error.code!='DISK_BUDGET_REQUIRES_OWNER':raise
 capacity=False
stage='GET_ONLY_COLLECTION'
raw=b.run(['docker','exec','--interactive','--user','10001:10001',c['Id'],
 'python','-I','-B','-c',packet['containerCode']],timeout=180,
 stdin=json.dumps({'sources':packet['sources'],'hashes':packet['hashes']}))
result=json.loads(raw)
stage='FINAL_CONTAINER'
after=b.inspect()
if after['Id']!=c['Id'] or after['Image']!=c['Image'] or after['State'].get('Running') is not True:
 raise ValueError('STAGING_CONTAINER_CHANGED')
result.update(hostCommit=packet['host'],controllerCommit=packet['controller'],
 checkpointVerified=True,capacityReady=capacity,controllerChanged=False,
 rc7EnrollmentAttempted=False,activationAuthorized=False)
print(json.dumps(result,separators=(',',':')))
'''


def sha(body):
    return hashlib.sha256(body).hexdigest()


def checked(path, uid=0, *, private=False):
    """Existing enrollment's no-follow, owner/mode/size discipline."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != uid
                or info.st_mode & (0o077 if private else 0o022) or info.st_size > 262144):
            raise ValueError('PROTECTED_FILE_REQUIRED')
        return stream.read(262145)


def directory(path, uid=0):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o022:
        raise ValueError('PROTECTED_DIRECTORY_REQUIRED')


def binding(policy, profile, state):
    if (policy.get('repository') != 'Duy-Phan96/GamerHQ' or policy.get('controllerCommit') != CONTROLLER
            or policy.get('tenantPilot') != COHORT
            or profile.get('environment') != 'staging' or profile.get('container') != 'gamerhq-staging-bot'
            or profile.get('stagingGuildId') != COHORT['guildIds'][0]
            or profile.get('stagingBotId') != COHORT['applicationId']
            or profile.get('productionGuildId') in policy['tenantPilot']['guildIds']
            or profile.get('productionBotId') == profile['stagingBotId']
            or state.get('enabled') is not True or state.get('bootstrapVerified') is not True
            or state.get('recoveryRequired') is not False):
        raise ValueError('ACTIVE_STAGING_BINDING_REQUIRED')
    for key, path in {'database': ROOT/'data/gamerhq.db', 'backupRoot': ROOT/'backups', 'workRoot': ROOT/'worker'}.items():
        if profile.get(key) != str(path) or path.resolve(strict=True) != path:
            raise ValueError('STAGING_PATH_REJECTED')
    if not re.fullmatch('sha256:[0-9a-f]{64}', state.get('approvedImage', '')):
        raise ValueError('BASELINE_IMAGE_REJECTED')


def preview(source):
    global _stage
    import fcntl
    import pwd
    _stage = 'OWNER_PREFLIGHT'
    if os.geteuid() != 0 or not re.fullmatch('[0-9a-f]{40}', source):
        raise ValueError('OWNER_LOCAL_SOURCE_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid = account.pw_uid
    revision = ROOT/'automation-controller/revisions'/CONTROLLER
    worker = ROOT/'worker'
    for path in (ROOT, CONTROL, revision.parent.parent, revision.parent, revision):
        directory(path)
    directory(worker, uid)
    with tempfile.TemporaryDirectory(prefix='gamerhq-event-preview-') as scratch:
        _stage = 'SOURCE_VERIFICATION'
        env = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'GIT_CONFIG_GLOBAL': '/dev/null',
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0'}
        def git(*args):
            return subprocess.run(['git', '-C', scratch, '-c', 'gc.auto=0', *args], env=env,
                                  capture_output=True, check=True, timeout=180).stdout
        git('init', '--quiet')
        for pin in (source, CONTROLLER):
            git('fetch', '--quiet', '--depth=1', REPOSITORY, pin)
            if git('rev-parse', 'FETCH_HEAD').decode().strip() != pin:
                raise ValueError('SOURCE_REJECTED')
        if git('show', source + ':tools/preview_staging_event_recovery.py') != Path(__file__).read_bytes():
            raise ValueError('INSTALLER_SOURCE_MISMATCH')
        sources = {path: git('show', source + ':' + path).decode() for path in FILES}
        # Preserve the enrolled builder overlay; validate the modules used by
        # this preview against the exact installed repaired RC6 source.
        for name in ('pilot_generation.py', 'pilot_cutover.py', 'pilot_activation.py', 'policy.py'):
            for path in (revision/'staging_automation'/name, revision/'pilot-source/tools/staging_automation'/name):
                if checked(path) != git('show', CONTROLLER + ':tools/staging_automation/' + name):
                    raise ValueError('INSTALLED_CONTROLLER_CHANGED')
        for folder, dirs, names in os.walk(revision, followlinks=False):
            directory(Path(folder))
            for name in dirs:
                directory(Path(folder)/name)
            for name in names:
                checked(Path(folder)/name)
        with os.fdopen(os.open(worker/'operation.lock', os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK), 'rb') as lock:
            _stage = 'ENROLLED_STATE'
            info = os.fstat(lock.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError('OPERATION_LOCK_REJECTED')
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            if os.path.lexists(worker/'access-revoked') or os.path.lexists(CONTROL/'pilot-rc7-upgrade-transition.json'):
                raise ValueError('BASELINE_CHANGED_OR_REVOKED')
            paths = {'policy': (CONTROL/'automation-policy.json', 0, False),
                     'profile': (CONTROL/'settings/profile.json', uid, True),
                     'state': (worker/'automation-state.json', uid, True),
                     'journal': (worker/JOURNAL, uid, True), 'repair': (CONTROL/REPAIR, 0, False),
                     'original': (CONTROL/ORIGINAL, 0, False)}
            raw = {name: checked(path, owner, private=private) for name, (path, owner, private) in paths.items()}
            documents = {name: json.loads(body) for name, body in raw.items()}
            repair, original = documents['repair'], documents['original']
            if repair.get('source') != CONTROLLER or repair.get('phase') != 'COMMITTED' or original.get('phase') != 'COMMITTED':
                raise ValueError('ENROLLED_RC6_REQUIRED')
            history = repair['ancestorSha256']
            if ORIGINAL not in history:
                raise ValueError('ANCESTOR_CHANGED')
            for name, digest in history.items():
                if Path(name).name != name or sha(checked(CONTROL/name)) != digest:
                    raise ValueError('ANCESTOR_CHANGED')
            old = {row['name']: bytes.fromhex(row['after']) for row in original['plan']['files']}
            if (raw['profile'] != old['profile'] or raw['policy'] != bytes.fromhex(repair['policyAfter'])
                    or checked(revision.parent.parent/'entry.py') != bytes.fromhex(repair['entryAfter'])):
                raise ValueError('ENROLLED_BINDING_CHANGED')
            binding(documents['policy'], documents['profile'], documents['state'])
            packet = {name: documents[name] for name in ('profile', 'policy', 'state', 'journal')}
            packet.update(host=HOST, controller=CONTROLLER, containerCode=CONTAINER, sources=sources,
                          hashes={path: sha(body.encode()) for path, body in sources.items()})
            command = ['/usr/sbin/runuser', '-u', account.pw_name, '--', '/usr/bin/env', '-i',
                'PATH=/usr/local/bin:/usr/bin:/bin', 'HOME='+account.pw_dir,
                'XDG_RUNTIME_DIR=/run/user/'+str(uid), 'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                'systemd-run', '--user', '--pipe', '--wait', '--collect', '--quiet',
                '--unit=gamerhq-staging-event-preview-'+uuid.uuid4().hex,
                '--property=NoNewPrivileges=yes', '--property=ProtectSystem=strict', '--property=ProtectHome=yes',
                '--property=ReadWritePaths='+str(worker)+' '+str(ROOT/'backups'),
                '--property=RestrictSUIDSGID=yes', '--property=RuntimeMaxSec=240s',
                str(ROOT/'deployment-worker/.venv/bin/python'), '-I', '-B', '-c', WORKER, str(revision)]
            _stage = 'SANDBOX_PREVIEW'
            result = subprocess.run(command, input=json.dumps(packet), capture_output=True, text=True, check=False, timeout=270)
            if len(result.stdout.encode()) > 32768:
                raise ValueError('PREVIEW_OUTPUT_LIMIT')
            receipt = json.loads(result.stdout)
            if result.returncode != 0:
                failure = receipt.get('workerFailure', {})
                if (set(receipt) == {'workerFailure'} and failure.get('stage') in WORKER_STAGES
                        and failure.get('reason') in WORKER_REASONS):
                    raise SandboxFailure(failure['reason'], failure['stage'])
                raise ValueError('SANDBOX_EXECUTION_REJECTED')
            if any(receipt.get(key) is not False for key in ('databaseChanged', 'discordResourcesChanged',
                    'gatewayChanged', 'productionChanged', 'applyAuthorized', 'activationAuthorized', 'controllerChanged')):
                raise ValueError('PREVIEW_RESPONSE_REJECTED')
            if (receipt.get('state') not in ('EVENT_RECOVERY_PREVIEW', 'EVENT_RECOVERY_PREVIEW_REJECTED')
                    or receipt.get('hostCommit') != HOST or receipt.get('controllerCommit') != CONTROLLER
                    or receipt.get('checkpointVerified') is not True or type(receipt.get('capacityReady')) is not bool
                    or receipt.get('rc7EnrollmentAttempted') is not False):
                raise ValueError('PREVIEW_RESPONSE_REJECTED')
            if receipt['state'] == 'EVENT_RECOVERY_PREVIEW':
                plan = receipt.get('plan')
                if (not isinstance(plan, dict) or receipt.get('quiescenceVerified') is not False
                        or sha(json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()) != receipt.get('planHash')):
                    raise ValueError('PREVIEW_PLAN_REJECTED')
            if any(checked(path, owner, private=private) != raw[name]
                   for name, (path, owner, private) in paths.items()):
                raise ValueError('CONTROL_STATE_CHANGED')
            return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    args = parser.parse_args()
    try:
        receipt = preview(args.source)
        print(json.dumps(receipt))
        return 0 if receipt.get('state') == 'EVENT_RECOVERY_PREVIEW' else 1
    except Exception as error:
        # Never echo subprocess output, credentials, event data or private paths.
        reason = error.args[0] if isinstance(error, ValueError) and error.args and re.fullmatch('[A-Z_]{1,80}', str(error.args[0])) else 'PREVIEW_COLLECTION_FAILED'
        print(json.dumps({'state': 'EVENT_RECOVERY_PREVIEW_REJECTED', 'reason': reason,
                          'stage': getattr(error, 'stage', _stage),
                          'applyAuthorized': False, 'productionChanged': False}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
