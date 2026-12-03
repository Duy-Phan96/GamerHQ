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
FILES = ('tools/event_recovery_snapshot.py', 'hosts/gamerhq/event_recovery.py', 'tools/event_recovery_collect.py')
APPLY_FILES = ('tools/event_recovery_maintenance.py', 'tools/event_recovery_claim.py', 'tools/event_recovery_launcher.py')
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
COHORT = {'applicationId': '1567098530525351976', 'guildIds': ['1567098041641738331', '1571908030532948129']}
_stage = 'OWNER_PREFLIGHT'
WORKER_STAGES = frozenset(('IMPORT_INSTALLED_SOURCE', 'ROOTLESS_DAEMON', 'ACTIVE_CONTAINER',
                          'CHECKPOINT', 'BACKUP_CAPACITY', 'GET_ONLY_COLLECTION', 'FINAL_CONTAINER', 'APPLY_LOCK', 'APPLY_PACKET', 'APPLY_QUALIFICATION'))
WORKER_REASONS = frozenset(('SANDBOX_CHECK_FAILED', 'ACTIVE_RC6_REQUIRED', 'PILOT_CHECKPOINT_REJECTED',
                           'STAGING_CONTAINER_CHANGED', 'RECOVERY_REQUIRES_OWNER', 'HOST_OPERATION_FAILED',
                           'IMPORT_ORIGIN_REJECTED', 'APPLY_PACKET_REJECTED', 'APPLY_LOCK_REJECTED',
                           'APPLY_LOCK_PATH_MISSING', 'APPLY_PACKET_MISSING',
                           'FRESH_PREVIEW_CHANGED', 'CONTAINER_INODE_MISMATCH', 'LIVE_INSTANCE_LOCK_NOT_HELD',
                           'MAINTENANCE_STORAGE_ACCESS_REJECTED', 'HOST_SNAPSHOT_MISMATCH',
                           'RECOVERY_BACKUP_ALREADY_EXISTS', 'OWNER_APPROVAL_REQUIRED', 'RECOVERY_PATH_BINDING_REJECTED',
                           'RC6_RUNNING_REQUIRED', 'INSTANCE_LOCK_BINDING_REJECTED'))
WORKER_IMPORT_STEPS = frozenset(('PACKET', 'TOOLS_NAMESPACE', 'DISPATCH', 'ENVIRONMENT', 'ROOTLESS_IMPORT',
                                 'BACKEND', 'GENERATION', 'CUTOVER', 'ACTIVATION', 'POLICY', 'PROFILE'))
WORKER_EXCEPTION_TYPES = frozenset(('AttributeError', 'ImportError', 'ModuleNotFoundError', 'OSError',
                                    'PermissionError', 'FileNotFoundError', 'ValueError', 'TypeError', 'KeyError',
                                    'RuntimeError', 'AssertionError', 'OtherError'))


class SandboxFailure(ValueError):
    def __init__(self, reason, stage, *, exception_type=None, import_step=None):
        super().__init__(reason)
        self.stage = stage
        self.exception_type = exception_type
        self.import_step = import_step

CONTAINER = r'''
import sys,json,hashlib,types
sys.dont_write_bytecode=True
sys.path.insert(0,'/app')
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
packet=json.load(sys.stdin)
for path in ('tools/event_recovery_snapshot.py','hosts/gamerhq/event_recovery.py','tools/event_recovery_collect.py'):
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
step='PACKET'
def failure(kind,error,trace):
 reason='SANDBOX_CHECK_FAILED'
 code=getattr(error,'code',None)
 if code in {'PILOT_CHECKPOINT_REJECTED','RECOVERY_REQUIRES_OWNER','HOST_OPERATION_FAILED'}:reason=code
 if type(error) is ValueError and error.args and error.args[0] in {
  'ACTIVE_RC6_REQUIRED','PILOT_CHECKPOINT_REJECTED','STAGING_CONTAINER_CHANGED','IMPORT_ORIGIN_REJECTED',
  'APPLY_PACKET_REJECTED','APPLY_LOCK_REJECTED','APPLY_LOCK_PATH_MISSING','APPLY_PACKET_MISSING'}:reason=error.args[0]
 if type(error).__name__=='MaintenanceRejected' and error.args and error.args[0] in {
  'FRESH_PREVIEW_CHANGED','CONTAINER_INODE_MISMATCH','LIVE_INSTANCE_LOCK_NOT_HELD','MAINTENANCE_STORAGE_ACCESS_REJECTED',
  'HOST_SNAPSHOT_MISMATCH','RECOVERY_BACKUP_ALREADY_EXISTS','OWNER_APPROVAL_REQUIRED','RECOVERY_PATH_BINDING_REJECTED',
  'RC6_RUNNING_REQUIRED','INSTANCE_LOCK_BINDING_REJECTED'}:reason=error.args[0]
 allowed={'AttributeError','ImportError','ModuleNotFoundError','OSError','PermissionError',
          'FileNotFoundError','ValueError','TypeError','KeyError','RuntimeError','AssertionError'}
 detail={'stage':stage,'reason':reason,'exceptionType':kind.__name__ if kind.__name__ in allowed else 'OtherError'}
 if stage=='IMPORT_INSTALLED_SOURCE':detail['importStep']=step
 print(json.dumps({'workerFailure':detail}))
sys.excepthook=failure
apply_mode=len(sys.argv)==4
if apply_mode:
 import fcntl,stat,hashlib,types
 stage='APPLY_LOCK'
 path=Path(sys.argv[2])
 try:named=Path('/opt/gamerhq-staging/worker/operation.lock').lstat()
 except FileNotFoundError:raise ValueError('APPLY_LOCK_PATH_MISSING') from None
 actual=os.fstat(0)
 if (not stat.S_ISREG(named.st_mode) or named.st_uid!=os.geteuid()
     or named.st_nlink!=1 or stat.S_IMODE(named.st_mode)!=0o600 or not os.path.samestat(named,actual)):
  raise ValueError('APPLY_LOCK_REJECTED')
 try:fcntl.flock(0,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise ValueError('APPLY_LOCK_REJECTED') from None
 stage='APPLY_PACKET'
 # Use the protected Staging tree, not the caller's TMPDIR or /tmp namespace.
 parent=path.parent
 if (parent.parent!=Path('/etc/gamerhq-staging') or not parent.name.startswith('event-recovery-handoff-')
     or path.name!='packet.json'):
  raise ValueError('APPLY_PACKET_REJECTED')
 try:
  parent_info=parent.lstat()
  if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid!=0 or stat.S_IMODE(parent_info.st_mode)!=0o750:
   raise ValueError('APPLY_PACKET_REJECTED')
  descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 except FileNotFoundError:raise ValueError('APPLY_PACKET_MISSING') from None
 with os.fdopen(descriptor,'rb') as stream:
  info=os.fstat(stream.fileno())
  if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o440 or info.st_size>2*1024**2:
   raise ValueError('APPLY_PACKET_REJECTED')
  body=stream.read(2*1024**2+1)
 if hashlib.sha256(body).hexdigest()!=sys.argv[3]:raise ValueError('APPLY_PACKET_REJECTED')
 packet=json.loads(body)
 if packet.get('mode') not in ('qualify','recover'):raise ValueError('APPLY_PACKET_REJECTED')
 stage='IMPORT_INSTALLED_SOURCE'
else:
 packet=json.load(sys.stdin)
revision=Path(sys.argv[1])
legacy=Path('/opt/gamerhq-staging/deployment-worker')
bundle=revision/'pilot-source'
step='TOOLS_NAMESPACE'
sys.path[:0]=[str(revision),str(bundle),str(legacy)]
import tools
# tools is a PEP 420 namespace package on the enrolled Host; _NamespacePath
# has no insert(). Use a plain, explicit search path, retaining overlay priority.
tools.__path__=[str(revision),str(bundle/'tools'),str(legacy/'tools')]
def origin(name,*expected):
 actual=getattr(sys.modules[name],'__file__',None)
 if actual is None or Path(actual).resolve() not in {path.resolve() for path in expected}:
  raise ValueError('IMPORT_ORIGIN_REJECTED')
def controller_origin(name):
 origin('tools.staging_automation.'+name,revision/'staging_automation'/(name+'.py'))
step='DISPATCH'
from tools.staging_dispatch import environment
origin('tools.staging_dispatch',revision/'staging_dispatch.py',bundle/'tools/staging_dispatch.py',legacy/'tools/staging_dispatch.py')
step='ENVIRONMENT'
values=environment();os.environ.clear();os.environ.update(values)
step='ROOTLESS_IMPORT'
from hosts.gamerhq.staging_rootless import verify_rootless
origin('hosts.gamerhq.staging_rootless',bundle/'hosts/gamerhq/staging_rootless.py',legacy/'hosts/gamerhq/staging_rootless.py')
step='BACKEND'
from tools.staging_automation.backend import HostBackend
controller_origin('backend')
step='GENERATION'
from tools.staging_automation.pilot_generation import effective_profile
controller_origin('pilot_generation')
step='CUTOVER'
from tools.staging_automation.pilot_cutover import PilotCutover
controller_origin('pilot_cutover')
step='ACTIVATION'
from tools.staging_automation.pilot_activation import require_backup_capacity
controller_origin('pilot_activation')
step='POLICY'
from tools.staging_automation.policy import Denied
controller_origin('policy')
step='PROFILE'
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
if apply_mode:
 stage='APPLY_QUALIFICATION'
 if not capacity:raise ValueError('APPLY_PACKET_REJECTED')
 for name in ('tools/event_recovery_snapshot.py','tools/event_recovery_maintenance.py','tools/event_recovery_claim.py','tools/event_recovery_launcher.py'):
  body=packet['applySources'][name]
  if hashlib.sha256(body.encode()).hexdigest()!=packet['applyHashes'][name]:raise ValueError('APPLY_PACKET_REJECTED')
  module_name=name[:-3].replace('/','.')
  module=types.ModuleType(module_name);module.__file__='<verified:'+name+'>';sys.modules[module_name]=module
  exec(compile(body,module.__file__,'exec'),module.__dict__)
 result=sys.modules['tools.event_recovery_launcher'].execute(b,c,packet['approvedPlan'],packet['approval'],result,
     operation_lock=0,qualification_only=packet['mode']=='qualify')
 result.update(hostCommit=packet['host'],controllerCommit=packet['controller'],checkpointVerified=True,
               capacityReady=True,controllerChanged=False,rc7EnrollmentAttempted=False)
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


def preview(source, *, mode='preview', confirm=None):
    global _stage
    import fcntl
    import pwd
    _stage = 'OWNER_PREFLIGHT'
    if mode not in ('preview', 'qualify', 'recover'):
        raise ValueError('OWNER_MODE_REJECTED')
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
                if (set(receipt) == {'workerFailure'} and isinstance(failure, dict)
                        and set(failure) <= {'stage', 'reason', 'exceptionType', 'importStep'}
                        and failure.get('stage') in WORKER_STAGES and failure.get('reason') in WORKER_REASONS
                        and ('exceptionType' not in failure or failure['exceptionType'] in WORKER_EXCEPTION_TYPES)
                        and ('importStep' not in failure or (failure['stage'] == 'IMPORT_INSTALLED_SOURCE'
                             and failure['importStep'] in WORKER_IMPORT_STEPS))):
                    raise SandboxFailure(failure['reason'], failure['stage'],
                                         exception_type=failure.get('exceptionType'), import_step=failure.get('importStep'))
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
            if mode == 'preview' or receipt['state'] != 'EVENT_RECOVERY_PREVIEW':
                return receipt
            if receipt['capacityReady'] is not True:
                raise ValueError('BACKUP_CAPACITY_REQUIRED')
            approval = 'RECOVER STAGING EVENT ' + receipt['planHash']
            if mode == 'recover':
                if confirm is None or confirm(receipt, approval) != approval:
                    raise ValueError('OWNER_APPROVAL_REQUIRED')
            # Keep the original root-held flock through both sandbox calls.
            apply_sources = {name: git('show', source + ':' + name).decode()
                             for name in (FILES[0], *APPLY_FILES)}
            packet.update(mode=mode, approvedPlan=receipt['plan'], approval=approval,
                          applySources=apply_sources,
                          applyHashes={name: sha(body.encode()) for name, body in apply_sources.items()})
            if any(checked(path, owner, private=private) != raw[name]
                   for name, (path, owner, private) in paths.items()):
                raise ValueError('CONTROL_STATE_CHANGED')
            if os.path.lexists(worker/'access-revoked') or os.path.lexists(CONTROL/'pilot-rc7-upgrade-transition.json'):
                raise ValueError('BASELINE_CHANGED_OR_REVOKED')
            with tempfile.TemporaryDirectory(prefix='event-recovery-handoff-', dir=CONTROL) as handoff:
                handoff = Path(handoff)
                os.chown(handoff, 0, account.pw_gid)
                handoff.chmod(0o750)
                payload = handoff/'packet.json'
                body = json.dumps(packet).encode()
                if len(body) > 2*1024**2:
                    raise ValueError('APPLY_PACKET_REJECTED')
                payload.write_bytes(body)
                os.chown(payload, 0, account.pw_gid)
                payload.chmod(0o440)
                apply_command = [
                    '--unit=gamerhq-staging-event-apply-'+uuid.uuid4().hex if item.startswith('--unit=') else
                    '--property=RuntimeMaxSec=900s' if item.startswith('--property=RuntimeMaxSec=') else
                    item+' '+str(ROOT/'data') if item.startswith('--property=ReadWritePaths=') else item
                    for item in command
                ]
                _stage = 'APPLY_SANDBOX'
                result = subprocess.run([*apply_command, str(payload), sha(body)], stdin=lock,
                                        capture_output=True, text=True, check=False, timeout=960)
            if len(result.stdout.encode()) > 32768:
                raise ValueError('APPLY_OUTPUT_LIMIT')
            applied = json.loads(result.stdout)
            if result.returncode != 0:
                failure = applied.get('workerFailure', {})
                if (set(applied) == {'workerFailure'} and isinstance(failure, dict)
                        and set(failure) <= {'stage', 'reason', 'exceptionType', 'importStep'}
                        and failure.get('stage') in WORKER_STAGES and failure.get('reason') in WORKER_REASONS
                        and ('exceptionType' not in failure or failure['exceptionType'] in WORKER_EXCEPTION_TYPES)
                        and ('importStep' not in failure or (failure['stage'] == 'IMPORT_INSTALLED_SOURCE'
                             and failure['importStep'] in WORKER_IMPORT_STEPS))):
                    raise SandboxFailure(failure['reason'], failure['stage'],
                                         exception_type=failure.get('exceptionType'), import_step=failure.get('importStep'))
                raise ValueError('APPLY_OUTCOME_UNCONFIRMED')
            allowed = {'EVENT_RECOVERY_LAUNCHER_QUALIFIED'} if mode == 'qualify' else {
                'RECONCILIATION_REQUIRED', 'RECOVERY_APPLY_UNCONFIRMED', 'RECOVERY_RESTART_REQUIRES_OWNER'}
            if (applied.get('state') not in allowed or applied.get('hostCommit') != HOST
                    or applied.get('controllerCommit') != CONTROLLER
                    or applied.get('checkpointVerified') is not True or applied.get('capacityReady') is not True
                    or applied.get('skillHealthVerified') is not False
                    or type(applied.get('sameRC6ContainerHealthy')) is not bool
                    or any(applied.get(key) is not False for key in ('productionChanged', 'activationAuthorized',
                              'controllerChanged', 'rc7EnrollmentAttempted'))):
                raise ValueError('APPLY_RECEIPT_REJECTED')
            if any(checked(path, owner, private=private) != raw[name]
                   for name, (path, owner, private) in paths.items()):
                raise ValueError('CONTROL_STATE_CHANGED')
            return applied


def confirm_owner(receipt, approval):
    print(json.dumps(receipt), flush=True)
    print('Type the exact approval to stop RC6, back up and release one claim:', flush=True)
    print(approval, flush=True)
    with open('/dev/tty', 'r') as tty:
        return tty.readline().strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--qualify', action='store_true', help='Verify live lock/inode binding without stopping RC6')
    modes.add_argument('--recover', action='store_true', help='Interactive owner-approved claim-only maintenance')
    args = parser.parse_args()
    mode = 'recover' if args.recover else 'qualify' if args.qualify else 'preview'
    try:
        receipt = preview(args.source) if mode == 'preview' else preview(args.source, mode=mode, confirm=confirm_owner)
        print(json.dumps(receipt))
        return 0 if receipt.get('state') in ('EVENT_RECOVERY_PREVIEW', 'EVENT_RECOVERY_LAUNCHER_QUALIFIED',
                                              'RECONCILIATION_REQUIRED') else 1
    except Exception as error:
        # Never echo subprocess output, credentials, event data or private paths.
        reason = error.args[0] if isinstance(error, ValueError) and error.args and re.fullmatch('[A-Z_]{1,80}', str(error.args[0])) else 'PREVIEW_COLLECTION_FAILED'
        report = {'state': 'EVENT_RECOVERY_PREVIEW_REJECTED' if mode != 'recover' else 'EVENT_RECOVERY_OWNER_ACTION_REQUIRED',
                  'reason': reason, 'stage': getattr(error, 'stage', _stage),
                  'applyAuthorized': False, 'productionChanged': False}
        if mode == 'recover':
            report['recoveryOutcomeVerified'] = False
        if isinstance(error, SandboxFailure):
            if error.exception_type in WORKER_EXCEPTION_TYPES:
                report['exceptionType'] = error.exception_type
            if error.stage == 'IMPORT_INSTALLED_SOURCE' and error.import_step in WORKER_IMPORT_STEPS:
                report['importStep'] = error.import_step
        print(json.dumps(report))
        return 1


if __name__ == '__main__':
    sys.exit(main())
