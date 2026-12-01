"""Owner-only immutable RC6 controller repair and terminal retry enrollment.

Does not start or stop a Gateway, change Discord, restore databases or delete backups.
The owner explicitly approves the bounded retention increase from 14 to 20.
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
import sys
import tempfile
import time
import types
import uuid

sys.dont_write_bytecode = True
ROOT = Path('/opt/gamerhq-staging')
CONTROL = Path('/etc/gamerhq-staging')
PREVIOUS = 'bea8159ebb06ef11de8d951d2a8b1778ed32b09c'
REPOSITORY = 'https://github.com/Duy-Phan96/GamerHQ.git'
APPROVAL = 'REPAIR RC6 CONTROLLER AND APPROVE 20 BACKUPS'
MARKER = 'pilot-rc6-controller-repair-transition.json'
ANCESTOR = 'pilot-rc6-upgrade-transition.json'
JOURNAL = 'tenant-pilot-cutover-rc6-v5.json'
ARCHIVED = 'rc6-attempt-46677522169-journal.json'
RUN = '46677522169'
RECOVERY_RUN = '46714240070'
MODULES = ('pilot_activation.py', 'pilot_cutover.py')
REHEARSAL = 'tools/staging_tenant_rehearsal.py'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def retry_evidence(state, policy, journal):
    """Pure fail-closed checks for this exact recovered RC6 attempt."""
    generation = policy['tenantPilotGeneration']
    prepared = state.get('tenantPilotActivationPrepared')
    baseline = generation['baselineImage']
    require(generation['id'] == 'active-pilot-rc6-v5'
            and state.get('pilotGeneration') == generation['id']
            and state.get('approvedImage') == baseline
            and state.get('enabled') is True
            and state.get('bootstrapVerified') is True
            and state.get('recoveryRequired') is False, 'RECOVERY_REQUIRES_OWNER')
    require(isinstance(prepared, dict)
            and prepared.get('runId') == '46674655263'
            and prepared.get('generation') == generation['id']
            and prepared.get('state') == 'PILOT_ACTIVATION_PREPARED'
            and prepared.get('candidateCommit') == policy['tenantPilotActivation']['commit']
            and prepared.get('candidateImage') == 'sha256:022d37d7bdbb8a27337c7d74eb52a56cdf213ae4a1097b4f23779617e69b5b87'
            and prepared.get('fallbackImage') == baseline
            and prepared.get('activationAuthorized') is False
            and prepared.get('gatewayStarted') is False
            and prepared.get('containerRollbackRehearsal') == 'PASS'
            and prepared.get('fallbackRollbackRehearsal') == 'PASS', 'PREPARATION_CHANGED')
    require(journal.get('phase') == 'PILOT_ROLLED_BACK'
            and journal.get('activationRun') == RUN
            and journal.get('candidateMayHaveStarted') is True
            and journal.get('binding') == {
                'generation': generation['id'], 'baselineImage': baseline,
                'candidateImage': prepared['candidateImage'], 'fallbackImage': baseline,
                'preparedSha256': canonical(prepared)}
            and journal.get('checkpoint', {}).get('backupBatch') == 'tenant-pilot-vt5fbj5s'
            and journal.get('checkpoint', {}).get('backupReceiptSha256') ==
                'e248776ec0cb00299172a2cd6c68f6344330093e3c0e17f379f1e05a454ad983'
            and journal.get('rollbackCompatibility') == {
                'state': 'DUAL_LOGICAL_CONTENT_UNCHANGED', 'backupBatch': 'tenant-pilot-p7dgrrmh',
                'backupReceiptSha256': '6e747c30ecb07772f201514c20462ea1f35b761ce9e414623d3730c58d5065cd'},
            'RECOVERY_EVIDENCE_CHANGED')
    return prepared


def copy_revision(previous, target, helper, gid, old, new):
    """Copy the exact installed tree, replacing only the three reviewed sources."""
    seen, replaced = set(), set()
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
            key = path.as_posix()
            body = helper.checked(folder / name)
            if key in old:
                require(body == old[key], 'INSTALLED_CONTROLLER_CHANGED')
                body = new[key]
                replaced.add(key)
            seen.add(key)
            output = target / path
            if os.path.lexists(output):
                require(helper.checked(output) == body, 'REVISION_BYTES_CHANGED')
            else:
                helper.atomic(output, body, gid)
    require(replaced == set(old), 'CONTROLLER_MODULE_MISSING')
    observed = set()
    for folder, dirs, files in os.walk(target, followlinks=False):
        folder = Path(folder)
        helper.directory(folder)
        for name in dirs:
            helper.directory(folder / name)
        observed.update((folder / name).relative_to(target).as_posix() for name in files)
    require(observed == seen, 'UNEXPECTED_REVISION_FILES')


def archive_journal(original, archive, raw, read):
    """Atomic rename, never overwrite a history file; safe to resume."""
    if os.path.lexists(archive):
        require(not os.path.lexists(original) and read(archive) == raw, 'ARCHIVE_CHANGED')
        return
    require(read(original) == raw, 'JOURNAL_CHANGED')
    os.rename(original, archive)
    fd = os.open(original.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    require(read(archive) == raw and not os.path.lexists(original), 'ARCHIVE_CHANGED')


# Reuse the already reviewed, live-tested active baseline probe, then verify both
# sealed checkpoints and run the capacity guard in the exact new module bundle.
PROOF = r'''
from tools.staging_automation.pilot_cutover import PilotCutover,digest
from tools.staging_automation.pilot_activation import require_backup_capacity
from tools.staging_tenant_rehearsal import verify_activation_checkpoint,require_unchanged_dual_checkpoint
from pathlib import Path
tx=PilotCutover(b,packet['prepared'],p['baseImage'],packet['journal']['activationRun'])
tx.path=Path(packet['journalPath'])
record=tx.load()
if record!=packet['journal']: raise ValueError('JOURNAL_CHANGED')
original=tx.verify_checkpoint(record,recovery=True)
proof=record['rollbackCompatibility']
binding={'baselineHostCommit':packet['prepared']['candidateCommit'],'baselineImage':tx.candidate,
         'startupOverrideSha256':digest(tx.candidate_override),'baselineAdmission':'PILOT_ACTIVE','quiesced':True}
stamp=record['checkpoint']['capturedAt']
verify_activation_checkpoint(p['backupRoot'],{**proof,**binding},q['tenantPilot'],binding,verified_at=stamp,now=stamp)
require_unchanged_dual_checkpoint(original,Path(p['backupRoot'])/proof['backupBatch'],tx.cohort)
require_backup_capacity(b,4)
if b.inspect()['Id']!=c['Id'] or b.health()['state']!='HOST_READY': raise ValueError('ACTIVE_PILOT_REQUIRED')
print(json.dumps({'state':'RC6_REPAIR_PREFLIGHT_PASS','baselineHealth':'HOST_READY','dualCompatibility':'PASS','retentionLimit':20}))
'''


def enroll(source, approval):
    require(os.geteuid() == 0 and approval == APPROVAL
            and re.fullmatch('[0-9a-f]{40}', source) and source != PREVIOUS, 'OWNER_APPROVAL_REQUIRED')
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    worker = ROOT / 'worker'
    revisions = ROOT / 'automation-controller/revisions'
    previous, target = revisions / PREVIOUS, revisions / source
    with tempfile.TemporaryDirectory(prefix='gamerhq-rc6-repair-') as scratch:
        env = {'PATH':'/usr/bin:/bin','HOME':'/nonexistent','GIT_CONFIG_GLOBAL':'/dev/null',
               'GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0'}
        def git(*args):
            return subprocess.run(['git','-C',scratch,'-c','gc.auto=0',*args],env=env,
                                  capture_output=True,check=True,timeout=180).stdout
        git('init','--quiet')
        for pin in (PREVIOUS,source,'refs/heads/main'):
            git('fetch','--quiet','--depth=1',REPOSITORY,pin)
            if pin != 'refs/heads/main':
                require(git('rev-parse','FETCH_HEAD').decode().strip()==pin,'SOURCE_REJECTED')
        main=git('rev-parse','FETCH_HEAD').decode().strip()
        require(git('show',source+':tools/enroll_staging_rc6_repair.py')==Path(__file__).read_bytes(),
                'INSTALLER_SOURCE_MISMATCH')
        allowed={'tools/staging_automation/'+name for name in MODULES} | {
            REHEARSAL,'tools/enroll_staging_rc6_repair.py','tests/test_staging_pilot_activation.py',
            'tests/test_guild_pilot.py'}
        require(set(git('diff','--name-only',PREVIOUS,source).decode().splitlines())<=allowed,'SOURCE_SCOPE_REJECTED')
        def module(path,name):
            loaded=types.ModuleType(name)
            loaded.__file__=str(Path(scratch)/(name+'.py'))
            exec(compile(git('show',PREVIOUS+':'+path),loaded.__file__,'exec'),loaded.__dict__)
            return loaded
        helper=module('tools/enroll_staging_tenant_preview.py','reviewed_helper')
        installer=module('tools/enroll_staging_pilot_generation.py','reviewed_enrollment')
        installer.ROOT,installer.CONTROL=ROOT,CONTROL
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
            deadline=time.monotonic()+120
            while True:
                try:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    require(time.monotonic()<deadline,'CONCURRENT_OPERATION_REJECTED')
                    time.sleep(1)
            require(not os.path.lexists(worker/'access-revoked'),'ACCESS_REVOKED')
            prior_raw=helper.checked(CONTROL/ANCESTOR)
            prior=json.loads(prior_raw)
            require(prior.get('source')==PREVIOUS and prior.get('phase')=='COMMITTED','ENROLLED_GENERATION_REQUIRED')
            history={**prior['ancestorSha256'],ANCESTOR:digest(prior_raw)}
            for name,sha in history.items():
                require(Path(name).name==name and digest(helper.checked(CONTROL/name))==sha,'ANCESTOR_CHANGED')
            enrolled={row['name']:bytes.fromhex(row['after']) for row in prior['plan']['files']}
            marker=CONTROL/MARKER
            old_entry,old_policy=enrolled['entry'],enrolled['policy']
            policy=json.loads(old_policy)
            profile_raw=helper.checked(CONTROL/'settings/profile.json',uid,private=True)
            require(profile_raw==enrolled['profile'],'PROFILE_CHANGED')
            profile=json.loads(profile_raw)
            require(profile.get('environment')=='staging' and Path(profile['workRoot'])==worker
                    and Path(profile['backupRoot'])==ROOT/'backups'
                    and policy.get('controllerCommit')==PREVIOUS,'POLICY_REJECTED')
            for name,key in (('staging-rc6-pilot-prepare.yml','tenantPilotActivation'),
                             ('staging-rc6-pilot-cutover.yml','tenantPilotCutover')):
                path='.github/workflows/'+name
                body=git('show',source+':'+path)
                require(git('show',main+':'+path)==body
                        and digest(body)==policy[key]['workflowSha256'],'WORKFLOW_REGISTRATION_REQUIRED')
            current_state_raw=helper.checked(worker/'automation-state.json',uid,private=True)
            state=json.loads(current_state_raw)
            journal_path,archive_path=worker/JOURNAL,worker/ARCHIVED
            existing=json.loads(helper.checked(marker)) if os.path.lexists(marker) else None
            if existing and existing.get('phase')=='COMMITTED':
                require(existing.get('source')==source and existing.get('ancestorSha256')==history
                        and helper.checked(revisions.parent/'entry.py')==bytes.fromhex(existing['entryAfter'])
                        and helper.checked(CONTROL/'automation-policy.json')==bytes.fromhex(existing['policyAfter'])
                        and digest(helper.checked(archive_path,uid,private=True))==existing['journalSha256'],
                        'COMMITTED_REPAIR_CHANGED')
                return {'state':'RC6_CONTROLLER_REPAIR_ENROLLED','alreadyEnrolled':True,
                        'controllerCommit':source,'activationAuthorized':False,'productionChanged':False}
            require(not (os.path.lexists(journal_path) and os.path.lexists(archive_path)),'ARCHIVE_CHANGED')
            require(existing is not None or not os.path.lexists(archive_path),'UNEXPECTED_ARCHIVE')
            actual_journal=archive_path if os.path.lexists(archive_path) else journal_path
            journal_raw=helper.checked(actual_journal,uid,private=True)
            journal=json.loads(journal_raw)
            prepared=retry_evidence(state,policy,journal)
            replacements={}
            for name in MODULES:
                for prefix in ('staging_automation/','pilot-source/tools/staging_automation/'):
                    replacements[prefix+name]='tools/staging_automation/'+name
            replacements['pilot-source/'+REHEARSAL]=REHEARSAL
            old={key:git('show',PREVIOUS+':'+path) for key,path in replacements.items()}
            new={key:git('show',source+':'+path) for key,path in replacements.items()}
            copy_revision(previous,target,helper,gid,old,new)
            for name,sha in policy['tenantAcceptance']['sourceSha256'].items():
                require(digest(helper.checked(target/'pilot-source'/name))==sha,'ACCEPTANCE_SOURCE_REJECTED')
            if Path('/sys/fs/selinux/enforce').exists():
                subprocess.run(['/usr/sbin/restorecon','-RF',str(target)],capture_output=True,check=True,timeout=45)
            new_policy={**policy,'controllerCommit':source}
            installer.ACTIVE_TRANSITION=MARKER
            new_entry=installer.active_gate(target,history)
            policy_after=encode(new_policy)
            expected={'source':source,'phase':'PREPARED','ancestorSha256':history,
                      'journalSha256':digest(journal_raw),'journal':journal,
                      'preparation':prepared,'recoveryRun':RECOVERY_RUN,
                      'entryBefore':old_entry.hex(),'entryAfter':new_entry.hex(),
                      'policyBefore':old_policy.hex(),'policyAfter':policy_after.hex(),
                      'retentionLimit':20}
            require(existing is None or existing==expected,'REPAIR_TRANSITION_CHANGED')
            require(len(encode(expected))<=262144,'SOURCE_LIMIT')
            entry_path,policy_path=revisions.parent/'entry.py',CONTROL/'automation-policy.json'
            require(helper.checked(entry_path) in (old_entry,new_entry)
                    and helper.checked(policy_path) in (old_policy,policy_after),'CONTROLLER_BINDING_CHANGED')
            # The original active probe ends with one JSON print. Replace it
            # with the exact receipt and capacity verification above.
            probe_code=installer.ACTIVE_PROBE
            end="print(json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,'hostCommit':actual}))"
            require(probe_code.count(end)==1,'PROBE_SOURCE_CHANGED')
            probe_code=probe_code.replace(end,PROOF)
            probe=['/usr/sbin/runuser','-u',account.pw_name,'--','/usr/bin/env','-i',
                   'PATH=/usr/local/bin:/usr/bin:/bin','HOME='+account.pw_dir,
                   'XDG_RUNTIME_DIR=/run/user/'+str(uid),'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus',
                   'systemd-run','--user','--pipe','--wait','--collect','--quiet',
                   '--unit=gamerhq-staging-rc6-repair-'+uuid.uuid4().hex,
                   '--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes',
                   '--property=ReadWritePaths='+str(worker)+' '+str(ROOT/'backups'),
                   '--property=RestrictSUIDSGID=yes','--property=RuntimeMaxSec=300s',
                   str(ROOT/'deployment-worker/.venv/bin/python'),'-I','-B','-c',probe_code,str(target)]
            effective={**profile,'pilotGeneration':policy['tenantPilotGeneration']['id']}
            result=subprocess.run(probe,input=json.dumps({'profile':effective,'policy':new_policy,
                    'prepared':prepared,'journal':journal,'journalPath':str(actual_journal)}),
                    capture_output=True,text=True,check=True,timeout=330)
            require(json.loads(result.stdout)=={'state':'RC6_REPAIR_PREFLIGHT_PASS','baselineHealth':'HOST_READY',
                    'dualCompatibility':'PASS','retentionLimit':20},'REPAIR_PREFLIGHT_REJECTED')
            require(helper.checked(worker/'automation-state.json',uid,private=True)==current_state_raw,
                    'STATE_CHANGED')
            if existing is None:
                installer.replace(marker,encode(expected),0,gid,0o640)
                if Path('/sys/fs/selinux/enforce').exists():
                    subprocess.run(['/usr/sbin/restorecon','-F',str(marker)],capture_output=True,check=True,timeout=45)
            # Entry switches first: it holds every remote operation until
            # the repair marker is COMMITTED. No state or profile rewrite.
            if helper.checked(entry_path)!=new_entry:
                installer.replace(entry_path,new_entry,0,gid,0o640)
            if helper.checked(policy_path)!=policy_after:
                installer.replace(policy_path,policy_after,0,gid,0o640)
            require(helper.checked(entry_path)==new_entry and helper.checked(policy_path)==policy_after,
                    'CONTROLLER_BINDING_CHANGED')
            archive_journal(journal_path,archive_path,journal_raw,lambda p:helper.checked(p,uid,private=True))
            require(helper.checked(worker/'automation-state.json',uid,private=True)==current_state_raw
                    and helper.checked(CONTROL/'settings/profile.json',uid,private=True)==profile_raw,
                    'STATE_CHANGED')
            for name,sha in history.items():
                require(digest(helper.checked(CONTROL/name))==sha,'ANCESTOR_CHANGED')
            installer.replace(marker,encode({**expected,'phase':'COMMITTED'}),0,gid,0o640)
    return {'state':'RC6_CONTROLLER_REPAIR_ENROLLED','controllerCommit':source,'retentionLimit':20,
            'previousJournalPreserved':True,'previousPreparationPreserved':True,
            'baselineHealth':'HOST_READY','activationAuthorized':False,'gatewayChanged':False,
            'databaseChanged':False,'discordResourcesChanged':False,'productionChanged':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--approval',required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(enroll(args.commit,args.approval)))
    except Exception as error:
        code=error.args[0] if error.args else None
        print(json.dumps({'state':'RC6_CONTROLLER_REPAIR_REJECTED','exceptionType':type(error).__name__,
                         'reason':code if isinstance(code,str) and re.fullmatch('[A-Z_]{3,64}',code) else 'REVIEW_REQUIRED',
                         'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None


if __name__=='__main__':
    main()
