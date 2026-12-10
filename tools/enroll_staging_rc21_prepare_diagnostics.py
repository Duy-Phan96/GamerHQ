"""Owner-local RC21 prepare failure diagnostic enrollment.

No Gateway, Discord mutation, database restore, backup deletion or policy expansion.
The exact qualified candidate and both CI identities must pass again under the
reviewed bundle; a fresh protected prepare and separate cutover remain mandatory.
"""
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
import tempfile
import types
import uuid

ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
PREVIOUS = '5be06fad5730986edf52849339cd50af49bddf19'
ORIGINAL = 'ff1c38d82564c946d22d6af2107b737459c0a85a'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
APPROVAL = 'ENABLE RC21 PREPARE FAILURE DIAGNOSTICS'
MARKER = 'pilot-rc21-prepare-diagnostics-transition.json'
ANCESTOR = 'pilot-rc21-prepare-repair-transition.json'
ENROLLMENT = 'pilot-rc21-upgrade-transition.json'
JOURNAL = 'tenant-pilot-cutover-rc21-v20.json'
GENERATION = 'active-pilot-rc21-v20'
BASELINE = 'sha256:ce44137209db3d4789f1b4d57c4f0efc03bf2a74d4e29fab6440da95e7a9ae7a'
CANDIDATE = 'sha256:eec44fa7ae1ebf94f5da2d9910577a1376a6faa7b8444139193fba118b12933b'
MODULES = ('bridge.py',)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def eligible(state, policy):
    require(policy.get('controllerCommit') == PREVIOUS
            and policy.get('tenantPilotGeneration', {}).get('id') == GENERATION
            and policy['tenantPilotGeneration'].get('baselineImage') == BASELINE
            and state.get('pilotGeneration') == GENERATION
            and state.get('approvedImage') == BASELINE
            and state.get('enabled') is True and state.get('bootstrapVerified') is True
            and state.get('recoveryRequired') is False
            and not state.get('tenantPilotActivationPrepared')
            and not state.get('challenge'), 'REPAIR_STATE_REJECTED')


PROOF = r'''
from tools.staging_automation.pilot_activation import verify_candidate_ci
from staging_automation.bridge import prepare_failure_evidence
try:
 raise TypeError('not-for-audit')
except TypeError as error:
 if prepare_failure_evidence(error)!=[{'exceptionType':'TypeError','frames':[]}]:
  raise ValueError('DIAGNOSTIC_CONTRACT_REJECTED')
from tools.staging_automation.rc21_packages import verify_pair
from tools.staging_automation.backend import verify_live_storage
verify_candidate_ci(q,q['tenantPilotActivation'])
verify_live_storage(b,c)
pair=verify_pair(b)
if pair['candidateImage']!=packet['candidate'] or pair['fallbackImage']!=c['Image']:
 raise ValueError('OFFLINE_PROBE_FAILED')
if b.inspect()['Id']!=c['Id'] or b.health()['state']!='HOST_READY': raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'RC21_PREPARE_DIAGNOSTICS_PREFLIGHT_PASS','candidateImage':pair['candidateImage'],
                  'fallbackImage':pair['fallbackImage'],'candidateCommit':pair['candidateCommit'],
                  'ciRuns':['48636793624','48636071496'],'diagnosticContractVerified':True,'gatewayStarted':False}))
'''


def expected_proof():
    return {'state':'RC21_PREPARE_DIAGNOSTICS_PREFLIGHT_PASS','candidateImage':CANDIDATE,
            'fallbackImage':BASELINE,'candidateCommit':'f4bedf775716601a373260da0201df489743e4a6',
            'ciRuns':['48636793624','48636071496'],'diagnosticContractVerified':True,'gatewayStarted':False}


def enroll(source, approval, *, checkpoint=lambda _: None):
    require(os.geteuid()==0 and approval==APPROVAL and
            re.fullmatch('[0-9a-f]{40}',source) and source!=PREVIOUS,'OWNER_APPROVAL_REQUIRED')
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    worker=ROOT/'worker'
    revisions=ROOT/'automation-controller/revisions'
    previous,target=revisions/PREVIOUS,revisions/source
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc21-prepare-diagnostics-') as scratch:
        env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','GIT_CONFIG_GLOBAL':'/dev/null',
             'GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0'}
        def git(*args):
            return subprocess.run(['git','-C',scratch,'-c','gc.auto=0',*args],env=env,
                                  capture_output=True,check=True,timeout=180).stdout
        git('init','--quiet')
        for pin in (PREVIOUS,source,'refs/heads/main'):
            git('fetch','--quiet','--depth=1',REPOSITORY,pin)
            if pin!='refs/heads/main':
                require(git('rev-parse','FETCH_HEAD').decode().strip()==pin,'SOURCE_REJECTED')
        main=git('rev-parse','FETCH_HEAD').decode().strip()
        require(git('show',source+':tools/enroll_staging_rc21_prepare_diagnostics.py')==Path(__file__).read_bytes(),
                'INSTALLER_SOURCE_MISMATCH')
        allowed={'tools/staging_automation/'+name for name in MODULES} | {
            'tools/enroll_staging_rc21_prepare_diagnostics.py','tests/test_staging_rc21_prepare_diagnostics.py',
            'tests/test_staging_pilot_enrollment_e2e.py','.github/workflows/staging-automation-regression.yml'}
        require(set(git('diff','--name-only',PREVIOUS,source).decode().splitlines())==allowed,'SOURCE_SCOPE_REJECTED')
        def module(path,name):
            loaded=types.ModuleType(name)
            loaded.__file__=str(Path(scratch)/(name+'.py'))
            exec(compile(git('show',PREVIOUS+':'+path),loaded.__file__,'exec'),loaded.__dict__)
            return loaded
        helper=module('tools/enroll_staging_tenant_preview.py','reviewed_helper')
        installer=module('tools/enroll_staging_pilot_generation.py','reviewed_enrollment')
        copier=module('tools/enroll_staging_rc6_repair.py','reviewed_copy')
        installer.ROOT,installer.CONTROL,installer.ACTIVE_TRANSITION=ROOT,CONTROL,MARKER
        for path in (ROOT,CONTROL,revisions.parent,revisions,previous):
            helper.directory(path)
        require(git('-c','safe.directory='+str(ROOT/'deployment-worker'),'-C',str(ROOT/'deployment-worker'),
                    'rev-parse','HEAD').decode().strip()==helper.WORKER,'LEGACY_WORKER_MISMATCH')
        info=worker.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid==uid and not info.st_mode&0o022,'WORKER_DIRECTORY_REJECTED')
        with os.fdopen(os.open(worker/'operation.lock',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as lock:
            info=os.fstat(lock.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid==uid and info.st_nlink==1
                    and stat.S_IMODE(info.st_mode)==0o600,'OPERATION_LOCK_REJECTED')
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            require(not os.path.lexists(worker/'access-revoked'),'ACCESS_REVOKED')
            prior_raw=helper.checked(CONTROL/ANCESTOR)
            prior=json.loads(prior_raw)
            require(prior.get('source')==PREVIOUS and prior.get('phase')=='COMMITTED','ENROLLED_GENERATION_REQUIRED')
            history={**prior['ancestorSha256'],ANCESTOR:digest(prior_raw)}
            enrollment_raw=helper.checked(CONTROL/ENROLLMENT)
            require(history.get(ENROLLMENT)==digest(enrollment_raw),'ANCESTOR_CHANGED')
            enrollment=json.loads(enrollment_raw)
            require(enrollment.get('source')==ORIGINAL and enrollment.get('phase')=='COMMITTED','ENROLLED_GENERATION_REQUIRED')
            for name,sha in history.items():
                require(Path(name).name==name and digest(helper.checked(CONTROL/name))==sha,'ANCESTOR_CHANGED')
            enrolled={row['name']:bytes.fromhex(row['after']) for row in enrollment['plan']['files']}
            require(set(enrolled)=={'entry','policy','profile','state'},'GENERATION_BINDING_CHANGED')
            old_entry,old_policy=bytes.fromhex(prior['entryAfter']),bytes.fromhex(prior['policyAfter'])
            policy=json.loads(old_policy)
            require(bytes.fromhex(prior['entryBefore'])==enrolled['entry']
                    and bytes.fromhex(prior['policyBefore'])==enrolled['policy']
                    and policy=={**json.loads(enrolled['policy']),'controllerCommit':PREVIOUS},'GENERATION_BINDING_CHANGED')
            profile_raw=helper.checked(CONTROL/'settings/profile.json',uid,private=True)
            require(profile_raw==enrolled['profile'],'PROFILE_CHANGED')
            profile=json.loads(profile_raw)
            require(profile.get('environment')=='staging' and Path(profile['workRoot'])==worker
                    and Path(profile['backupRoot'])==ROOT/'backups'
                    and policy.get('legacyWorkerCommit')==helper.WORKER,'POLICY_REJECTED')
            for name,key in (('staging-rc21-pilot-prepare.yml','tenantPilotActivation'),
                             ('staging-rc21-pilot-cutover.yml','tenantPilotCutover')):
                path='.github/workflows/'+name
                body=git('show',source+':'+path)
                require(git('show',main+':'+path)==body
                        and digest(body)==policy[key]['workflowSha256'],'WORKFLOW_REGISTRATION_REQUIRED')
            marker=CONTROL/MARKER
            entry_path,policy_path=revisions.parent/'entry.py',CONTROL/'automation-policy.json'
            new_policy={**policy,'controllerCommit':source}
            new_entry=installer.active_gate(target,history)
            policy_after=encode(new_policy)
            expected={'source':source,'phase':'PREPARED','ancestorSha256':history,
                      'entryBefore':old_entry.hex(),'entryAfter':new_entry.hex(),
                      'policyBefore':old_policy.hex(),'policyAfter':policy_after.hex(),
                      'qualification':expected_proof()}
            require(len(encode(expected))<=262144,'SOURCE_LIMIT')
            existing=json.loads(helper.checked(marker)) if os.path.lexists(marker) else None
            if existing and existing.get('phase')=='COMMITTED':
                require(existing=={**expected,'phase':'COMMITTED'}
                        and helper.checked(entry_path)==new_entry
                        and helper.checked(policy_path)==policy_after,'COMMITTED_REPAIR_CHANGED')
                return {'state':'RC21_PREPARE_DIAGNOSTICS_ENROLLED','alreadyEnrolled':True,
                        'controllerCommit':source,'activationAuthorized':False,'productionChanged':False}
            require(existing is None or existing==expected,'REPAIR_TRANSITION_CHANGED')
            require(not os.path.lexists(worker/JOURNAL),'GENERATION_ALREADY_IN_USE')
            current_state_raw=helper.checked(worker/'automation-state.json',uid,private=True)
            eligible(json.loads(current_state_raw),policy)
            require(helper.checked(entry_path) in (old_entry,new_entry)
                    and helper.checked(policy_path) in (old_policy,policy_after),'CONTROLLER_BINDING_CHANGED')
            if existing is None:
                require(helper.checked(entry_path)==old_entry and helper.checked(policy_path)==old_policy,
                        'CONTROLLER_BINDING_CHANGED')
            replacements={prefix+name:'tools/staging_automation/'+name for name in MODULES
                          for prefix in ('staging_automation/','pilot-source/tools/staging_automation/')}
            old={key:git('show',PREVIOUS+':'+path) for key,path in replacements.items()}
            new={key:git('show',source+':'+path) for key,path in replacements.items()}
            copier.copy_revision(previous,target,helper,gid,old,new)
            for name,sha in policy['tenantAcceptance']['sourceSha256'].items():
                require(digest(helper.checked(target/'pilot-source'/name))==sha,'ACCEPTANCE_SOURCE_REJECTED')
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-RF',str(target)],capture_output=True,check=True,timeout=45)
            end="print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            require(installer.ACTIVE_PROBE.count(end)==1,'PROBE_SOURCE_CHANGED')
            old_check="require_baseline_skill(json.loads(open(p['releaseFile']).read()),runtime['version'])"
            require(installer.ACTIVE_PROBE.count(old_check)==1,'PROBE_SOURCE_CHANGED')
            probe_code=installer.ACTIVE_PROBE.replace(old_check,
                "from tools.staging_automation.rc21_packages import require_retained_release\n"
                "require_retained_release(json.loads(open(p['releaseFile']).read()),runtime['version'])")
            probe_code=probe_code.replace(end,PROOF)
            probe=['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                   'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                   'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                   'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                   '--unit=gamerhq-staging-rc21-prepare-diagnostics-'+uuid.uuid4().hex,
                   '--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes',
                   '--property=ReadWritePaths='+str(worker)+' '+str(ROOT/'backups'),
                   '--property=RestrictSUIDSGID=yes','--property=RuntimeMaxSec=540s',
                   str(ROOT/'deployment-worker/.venv/bin/python'),'-I','-B','-c',probe_code,str(target)]
            result=subprocess.run(probe,input=json.dumps({'profile':{**profile,'pilotGeneration':GENERATION},
                    'policy':new_policy,'candidate':CANDIDATE}),
                    capture_output=True,text=True,check=True,timeout=570)
            require(len(result.stdout)<=4096 and json.loads(result.stdout)==expected_proof(),'REPAIR_PREFLIGHT_REJECTED')
            require(helper.checked(worker/'automation-state.json',uid,private=True)==current_state_raw,
                    'STATE_CHANGED')
            if existing is None:
                installer.replace(marker,encode(expected),0,gid,0o640)
                if Path('/sys/fs/selinux/enforce').exists():
                    subprocess.run(['/usr/sbin/restorecon','-F',str(marker)],capture_output=True,check=True,timeout=45)
            checkpoint('PREPARED')
            # Entry switches first and holds operations until COMMITTED.
            if helper.checked(entry_path)!=new_entry:
                installer.replace(entry_path,new_entry,0,gid,0o640)
            checkpoint('entry')
            if helper.checked(policy_path)!=policy_after:
                installer.replace(policy_path,policy_after,0,gid,0o640)
            checkpoint('policy')
            require(helper.checked(entry_path)==new_entry and helper.checked(policy_path)==policy_after
                    and helper.checked(worker/'automation-state.json',uid,private=True)==current_state_raw
                    and helper.checked(CONTROL/'settings/profile.json',uid,private=True)==profile_raw,
                    'CONTROLLER_BINDING_CHANGED')
            for name,sha in history.items():
                require(digest(helper.checked(CONTROL/name))==sha,'ANCESTOR_CHANGED')
            installer.replace(marker,encode({**expected,'phase':'COMMITTED'}),0,gid,0o640)
            checkpoint('COMMITTED')
    return {'state':'RC21_PREPARE_DIAGNOSTICS_ENROLLED','controllerCommit':source,
            'generation':GENERATION,'ciBindingVerified':True,'diagnosticContractVerified':True,
            'activationAuthorized':False,'gatewayChanged':False,'databaseChanged':False,
            'discordResourcesChanged':False,'productionChanged':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--approval',required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(enroll(args.commit,args.approval)))
    except Exception as error:
        code=error.args[0] if error.args else None
        print(json.dumps({'state':'RC21_PREPARE_DIAGNOSTICS_REJECTED','exceptionType':type(error).__name__,
                         'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED',
                         'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None


if __name__=='__main__':
    main()
