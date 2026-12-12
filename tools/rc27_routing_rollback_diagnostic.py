"""Owner-local RC27 isolated routing and Compose diagnostics; never prepares or activates."""
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import uuid

ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
SOURCE = '5ff613742df9c6e73218aef71caf5c4e493062b0'
GENERATION = 'active-pilot-rc27-v26'
BASELINE = 'sha256:c04dadeb2b324415c6e97cbe3af30c89a77ec71494faa46c90a6ba22e785042e'
STAGES = ('environment', 'baseline', 'seal', 'candidate_routing', 'candidate_unbound',
          'container_rollback', 'fallback_routing', 'fallback_rollback', 'final_identity')

CHILD = r'''
import contextlib, hashlib, io, json, os, re, sqlite3, stat, sys, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])
stage = 'environment'
done = []
try:
    from tools.staging_dispatch import environment, protected_file, PROFILE, CONTROL
    from tools.staging_automation.policy import Denied, ERROR_CODES, validate_policy
    from tools.staging_automation.pilot_generation import effective_profile, RC27_GENERATION
    from tools.staging_automation.backend import HostBackend, verify_live_storage
    from tools.staging_automation.pilot_activation import (validate_pin, verify_candidate_ci,
        verify_fallback_ci, require_candidate_permissions)
    from tools.staging_automation.host_promotion import retained_state, require_runtime_lifecycle
    from tools.staging_automation.rc27_packages import verify_pair, require_retained_release, CANDIDATE_IMAGE, BASELINE_IMAGE
    from tools.staging_automation.rc27_restore import rehearse_restored_tenants
    from tools.staging_tenant_rehearsal import approved_binding, rehearsal_binding
    from hosts.gamerhq.skill_staging import verify_remote, validate_profile
    from hosts.gamerhq.staging_rootless import verify_rootless
    from tools.staging_configuration import validate_binding
    def require(ok):
        if not ok:
            raise Denied('PILOT_CHECKPOINT_REJECTED')
    def complete():
        done.append(stage)
    def digest(path):
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1024**2), b''):
                h.update(block)
        return h.hexdigest()
    def private(path, directory=False):
        st = path.lstat()
        require(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == (0o700 if directory else 0o600)
                and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1))
        return st
    # Keep credentials and internal output local. Only fixed stage names leave the child.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        require(os.geteuid() != 0)
        protected_file(CONTROL / 'automation-policy.json')
        protected_file(PROFILE, private=True, uid=os.geteuid())
        protected_file(CONTROL / 'policy.json')
        q = validate_policy(json.loads((CONTROL/'automation-policy.json').read_bytes()))
        p = json.loads(PROFILE.read_bytes())
        validate_profile(p)
        validate_binding(p, json.loads((CONTROL/'policy.json').read_text()))
        p = effective_profile(p, q)
        require(q['controllerCommit'] == '5ff613742df9c6e73218aef71caf5c4e493062b0'
                and q['tenantPilotGeneration'] == RC27_GENERATION
                and p['environment'] == 'staging'
                and p['hostSourceCommit'] == q['legacyWorkerCommit'])
        values = environment()
        os.environ.clear()
        os.environ.update(values)
        verify_rootless(p)
        b = HostBackend(p,q)
        cohort = approved_binding({**p,'tenantPilot':q['tenantPilot']}, q)
        require(cohort is not None and len(cohort) == 2)
        complete()
        stage = 'baseline'
        c = b.inspect()
        require(c['Image'] == BASELINE_IMAGE and b.health()['state'] == 'HOST_READY')
        actual = rehearsal_binding({**p,'tenantPilot':q['tenantPilot']},q,c)
        require(actual['baselineHostCommit'] == q['hostPromotion']['commit'])
        complete()
        stage = 'seal'
        batch = 'tenant-pilot-1y2y6vvd'
        folder = Path(p['backupRoot'])/batch
        private(folder, True)
        receipt = folder/'verified.json'
        require(private(receipt).st_size <= 16384)
        raw = receipt.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        require(sha == 'fe854526c6e4ed9f20e48becfa216b7b3565a880acfb9f22674dce3f6545bfe3')
        seal = json.loads(raw)
        rows = seal['tenants']
        require(seal['schemaVersion'] == 1 and seal['binding'] == actual
                and seal['rollbackRehearsal'] == 'ACTIVE_PILOT_PASS'
                and len(rows) == 2 and {str(row['guildId']) for row in rows} == set(q['tenantPilot']['guildIds']))
        for row in rows:
            guild = str(row['guildId'])
            path = folder/(guild+'.sqlite')
            require(row['restore'] == 'PASS' and 0 < private(path).st_size <=
                    (256 if guild == p['stagingGuildId'] else 16)*1024**2
                    and digest(path) == row['backupSha256'])
            with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
                require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='games'").fetchone() is not None)
        preview = {'backupBatch':batch,'backupReceiptSha256':sha,'tenantRestores':rows}
        complete()
        from tools.staging_tenant_rehearsal import startup_override
        from tools.staging_automation.pilot_activation import rehearse_container_rollback
        from services.tenant_routing import PILOT_ENV
        stage = 'candidate_routing'
        # Match prepare(): bind the exact policy cohort before constructing overrides.
        routing_profile = {**p,'tenantPilot':q['tenantPilot']}
        launch = startup_override(routing_profile,q,CANDIDATE_IMAGE)
        binding = launch['services'][p['service']]['environment'][PILOT_ENV]
        main = ('import os,sys; sys.path.insert(0,"/app"); from services.tenant_routing import pilot_routes; '
                'routes=pilot_routes(os.getenv(sys.argv[1]),primary=int(sys.argv[2]),database="/app/runtime/data/gamerhq.db",get_guild=lambda _:None); '
                'assert (routes is None) if len(sys.argv)==3 else routes.allowed==frozenset(map(int,sys.argv[3:])); print("PASS")')
        probe = ['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--user','10001:10001',
                 '--security-opt','no-new-privileges:true','--memory','128m','--pids-limit','32','--entrypoint','python']
        argv = [CANDIDATE_IMAGE,'-I','-B','-c',main,PILOT_ENV,p['stagingGuildId']]
        if b.run([*probe,'--env',f'{PILOT_ENV}={binding}',*argv,*map(str,cohort)]) != 'PASS':
            raise Denied('OFFLINE_PROBE_FAILED')
        complete()
        stage = 'candidate_unbound'
        if b.run([*probe,*argv]) != 'PASS':
            raise Denied('OFFLINE_PROBE_FAILED')
        complete()
        stage = 'container_rollback'
        rehearse_container_rollback(b,BASELINE_IMAGE,CANDIDATE_IMAGE)
        complete()
        stage = 'fallback_routing'
        fallback = startup_override(routing_profile,q,BASELINE_IMAGE,primary_only=False)
        value = fallback['services'][p['service']]['environment'][PILOT_ENV]
        probe_fallback = main.replace('print("PASS")','assert len(routes.membership)==2; print("PASS")')
        if b.run([*probe,'--env',f'{PILOT_ENV}={value}',BASELINE_IMAGE,'-I','-B','-c',
                  probe_fallback,PILOT_ENV,p['stagingGuildId'],*map(str,cohort)]) != 'PASS':
            raise Denied('OFFLINE_PROBE_FAILED')
        complete()
        stage = 'fallback_rollback'
        rehearse_container_rollback(b,BASELINE_IMAGE,CANDIDATE_IMAGE,BASELINE_IMAGE)
        complete()
        stage = 'final_identity'
        require(b.inspect()['Id'] == c['Id'] and b.health()['state'] == 'HOST_READY')
        complete()
    result = {'state':'RC27_ROUTING_DIAGNOSTIC_PASS','passed':done}
except Exception as error:
    code = getattr(error,'code',None)
    result = {'state':'RC27_ROUTING_DIAGNOSTIC_FAILED','passed':done,'failedStage':stage,
              'exceptionType':type(error).__name__,
              'denial':code if code in globals().get('ERROR_CODES',()) else 'REVIEW_REQUIRED',
              'frames':[{'file':Path(f.filename).name,'line':f.lineno}
                        for f in traceback.extract_tb(error.__traceback__)[-6:]]}
print(json.dumps(result))
'''

def main():
    if os.geteuid() != 0:
        raise ValueError('ROOT_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid = account.pw_uid
    worker = ROOT/'worker'
    with os.fdopen(os.open(worker/'operation.lock',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as lock:
        info = os.fstat(lock.fileno())
        if not (info.st_uid == uid and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600):
            raise ValueError('LOCK_REJECTED')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        policy = json.loads((CONTROL/'automation-policy.json').read_bytes())
        state = json.loads((worker/'automation-state.json').read_bytes())
        marker = json.loads((CONTROL/'pilot-rc27-upgrade-transition.json').read_bytes())
        if not (policy.get('controllerCommit') == SOURCE and marker.get('source') == SOURCE
                and marker.get('phase') == 'COMMITTED'
                and state.get('pilotGeneration') == GENERATION and state.get('approvedImage') == BASELINE
                and state.get('recoveryRequired') is False and state.get('enabled') is True
                and not state.get('tenantPilotActivationPrepared') and not state.get('tenantPilotPreview')
                and not os.path.lexists(worker/'access-revoked')
                and not os.path.lexists(worker/'tenant-pilot-cutover-rc27-v26.json')
                and len(list((ROOT/'backups').glob('tenant-pilot-*'))) == 17):
            raise ValueError('STATE_CHANGED')
        bundle = ROOT/'automation-controller/revisions'/SOURCE/'pilot-source'
        if not bundle.is_dir() or bundle.is_symlink():
            raise ValueError('BUNDLE_REJECTED')
        command = ['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                   'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                   'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                   'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                   '--unit=gamerhq-staging-rc27-diagnostic-'+uuid.uuid4().hex,
                   '--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes',
                   '--property=ReadWritePaths='+str(worker),
                   '--property=RestrictSUIDSGID=yes','--property=RuntimeMaxSec=1000s',
                   str(ROOT/'deployment-worker/.venv/bin/python'),'-I','-B','-c',CHILD,str(bundle)]
        response = subprocess.run(command,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=1030)
        if response.returncode != 0 or len(response.stdout)>8192:
            raise ValueError('DIAGNOSTIC_CHILD_REJECTED')
        report = json.loads(response.stdout)
        if report.get('state') not in ('RC27_ROUTING_DIAGNOSTIC_PASS','RC27_ROUTING_DIAGNOSTIC_FAILED') or any(
                name not in STAGES for name in report.get('passed',[])):
            raise ValueError('DIAGNOSTIC_REPORT_REJECTED')
        print(json.dumps({**report,'activationAuthorized':False,'prepareExecuted':False,'newBackupCreated':False},indent=2))

if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        code = error.args[0] if error.args else None
        print(json.dumps({'state':'RC27_ROUTING_DIAGNOSTIC_REJECTED','exceptionType':type(error).__name__,
                          'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED'}))
        raise SystemExit(1) from None
