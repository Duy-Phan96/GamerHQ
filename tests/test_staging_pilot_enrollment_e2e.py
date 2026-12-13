"""Real installer/Git/filesystem transactions on a disposable root-owned Linux fixture.

Only the external systemd/Discord/Docker baseline attestation is substituted.
Immutable Git reads, archives, ownership checks, historical SQLite verification,
operation locking, fsynced writes and interrupted/resumed enrollment are real.
Never accesses the VPS or the runner's installed controller/storage.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import pytest

from tools import enroll_staging_pilot_generation as enrollment
from tools import enroll_staging_tenant_preview as previous
from tools.staging_automation import pilot_generation as generation


pytestmark = pytest.mark.skipif(
    os.environ.get('GAMERHQ_PILOT_ENROLLMENT_E2E') != 'true',
    reason='Explicit disposable Linux root fixture job only')


def git(folder, *args):
    return subprocess.run(['git', '-c', 'safe.directory=' + str(folder), '-C', str(folder), *args],
                          check=True, capture_output=True, timeout=180).stdout


def digest(body):
    return hashlib.sha256(body).hexdigest()


@pytest.fixture(scope='module')
def source_mirror():
    assert os.name == 'posix' and os.geteuid() == 0
    repository = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='gamerhq-enrollment-source-') as temporary:
        mirror = Path(temporary) / 'mirror.git'
        # Use the existing full checkout; no dependency on public Git availability.
        subprocess.run(['git', '-c', 'safe.directory=' + str(repository), 'clone', '--quiet',
                        '--bare', '--no-hardlinks', str(repository), str(mirror)],
                       check=True, capture_output=True, timeout=180)
        main = git(repository, 'rev-parse', 'refs/remotes/origin/main').strip().decode()
        git(mirror, 'update-ref', 'refs/heads/main', main)
        source = git(repository, 'rev-parse', 'HEAD').strip().decode()
        # The installer self-verification must exercise exactly the checked-out blob.
        assert git(mirror, 'show', source + ':tools/enroll_staging_pilot_generation.py') == Path(enrollment.__file__).read_bytes()
        yield mirror, source


@pytest.fixture
def installed(source_mirror, monkeypatch):
    import pwd
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid, gid = account.pw_uid, account.pw_gid
    mirror, source = source_mirror
    native_run = subprocess.run
    native_replace = enrollment.replace
    old_path = list(sys.path)
    old_modules = {key: value for key, value in sys.modules.items()
                   if key == 'staging_automation' or key.startswith('staging_automation.')}
    for key in old_modules:
        del sys.modules[key]
    with tempfile.TemporaryDirectory(prefix='gamerhq-enrollment-vps-') as temporary:
        base = Path(temporary)
        os.chown(base, 0, gid)
        base.chmod(0o750)
        root, control = base / 'root', base / 'control'

        def folder(path, owner=0, mode=0o750):
            if not path.exists():
                if path.parent != base and not path.parent.exists():
                    folder(path.parent)
                path.mkdir()
            os.chown(path, owner, gid)
            path.chmod(mode)
            return path

        def write(path, body, owner=0, mode=0o640):
            if not path.parent.exists():
                folder(path.parent)
            path.write_bytes(body)
            os.chown(path, owner, gid)
            path.chmod(mode)
            return path

        folder(root)
        folder(control)
        folder(root / 'worker', uid)
        write(root / 'worker/operation.lock', b'', uid, 0o600)
        old = folder(root / 'automation-controller/revisions' / enrollment.PREVIOUS)
        folder(old / 'staging_automation')
        names = git(mirror, 'ls-tree', '--name-only', enrollment.LEGACY_CONTROLLER_BASE,
                    'tools/staging_automation/').decode().splitlines()
        names = {Path(name).name for name in names if name.endswith('.py')} | set(previous.SOURCE_PATHS)
        overlays = previous.OVERLAY | {'pilot_activation.py', 'pilot_cutover.py', 'recovery_api_repair.py'}
        for name in names | overlays:
            revision = enrollment.PREVIOUS if name in overlays else enrollment.LEGACY_CONTROLLER_BASE
            relative = previous.SOURCE_PATHS.get(name, 'tools/staging_automation/' + name)
            write(old / 'staging_automation' / name, git(mirror, 'show', revision + ':' + relative))
        worker = folder(root / 'deployment-worker')
        git(worker, 'init', '--quiet')
        git(worker, 'fetch', '--quiet', '--depth=1', mirror.as_uri(), previous.WORKER)
        git(worker, 'checkout', '--quiet', '--detach', 'FETCH_HEAD')

        databases = folder(root / 'fixture-databases', uid, 0o700)
        live = []
        for index, guild in enumerate(generation.COHORT['guildIds']):
            path = databases / (guild + '.sqlite')
            with sqlite3.connect(path) as database:
                if index:
                    database.execute('CREATE TABLE gamerhq_tenant_identity(guild_id INTEGER,ready INTEGER)')
                    database.execute('INSERT INTO gamerhq_tenant_identity VALUES (?,1)', (int(guild),))
                else:
                    database.execute('CREATE TABLE skill_domain_authority(guild_id TEXT,domain TEXT,skill_id TEXT)')
                    database.execute('INSERT INTO skill_domain_authority VALUES (?,?,?)', (guild, 'event-manager', 'event-manager'))
                    database.execute('CREATE TABLE skill_guild_state(guild_id TEXT,skill_id TEXT,installed INTEGER,configured INTEGER,enabled INTEGER,version TEXT)')
                    database.execute('INSERT INTO skill_guild_state VALUES (?,?,1,1,0,?)', (guild, 'event-manager', '0.1.1'))
            os.chown(path, uid, gid)
            path.chmod(0o600)
            live.append(path)
        backups = folder(root / 'backups', uid, 0o700)

        def backup(batch, quiesced=False):
            destination = folder(backups / batch, uid, 0o700)
            rows = []
            for path in live:
                target = destination / path.name
                with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                    with sqlite3.connect(target) as snapshot:
                        db.backup(snapshot)
                    with sqlite3.connect(':memory:') as restored:
                        db.backup(restored)
                        assert restored.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                os.chown(target, uid, gid)
                target.chmod(0o600)
                rows.append({'guildId': path.stem, 'backupSha256': digest(target.read_bytes()), 'restore': 'PASS'})
            receipt = generation.encode({'tenants': rows, 'rollbackRehearsal': 'PRIMARY_ONLY_PASS',
                                         'binding': {'baselineHostCommit': previous.HOST,
                                                     'baselineImage': previous.BASELINE_IMAGE,
                                                     'startupOverrideSha256': 'a' * 64,
                                                     'quiesced': quiesced}})
            write(destination / 'verified.json', receipt, uid, 0o600)
            return {'backupBatch': batch, 'backupReceiptSha256': digest(receipt),
                    'startupOverrideSha256': 'a' * 64, 'quiesced': quiesced}

        checkpoint = backup('tenant-pilot-3bnrqu5l', True)
        preview = backup('tenant-pilot-vs39zdvz')
        prepared = {'runId': '44282392511', 'preview': preview, 'fallbackRollbackRehearsal': 'PASS'}
        state = {'enabled': True, 'bootstrapVerified': True, 'recoveryRequired': False,
                 'approvedImage': previous.BASELINE_IMAGE, 'tenantPilotActivationPrepared': prepared}
        incident = {'phase': 'PILOT_ROLLED_BACK', 'failedAt': 'VERIFYING', 'activationRun': '44283427505',
                    'checkpoint': checkpoint, 'recoveryApiRepair': {'image': generation.BASELINE_IMAGE,
                                                                   'commit': generation.BASELINE_COMMIT},
                    'binding': {'preparedSha256': digest(json.dumps(prepared, sort_keys=True, separators=(',', ':')).encode()),
                                'baselineImage': previous.BASELINE_IMAGE,
                                'candidateImage': 'sha256:c9c6996a646b93412dc7931cf98b20256387b9d95aec36d359009aff82cf7320',
                                'fallbackImage': previous.API_REPAIR_PIN['parentImage']}}
        profile = {'environment': 'staging', 'stagingBotId': generation.COHORT['applicationId'],
                   'stagingGuildId': generation.COHORT['guildIds'][0], 'productionBotId': '999999999999999999',
                   'productionGuildId': '999999999999999998', 'applicationHostCommit': previous.HOST,
                   'hostSourceCommit': previous.WORKER, 'baseImage': previous.BASELINE_IMAGE,
                   'backupRoot': str(backups), 'database': str(live[0])}
        policy = {'controllerCommit': enrollment.PREVIOUS, 'tenantPilot': generation.COHORT,
                  'primaryRecoveryApiRepair': previous.API_REPAIR_PIN,
                  'hostPromotion': {'commit': previous.HOST},
                  'tenantPilotCutover': {'workflowSha256': previous.CUTOVER_DIGEST}}
        paths = {'entry': write(root / 'automation-controller/entry.py', previous.renderer(old, recovery_completion=True)),
                 'profile': write(control / 'settings/profile.json', generation.encode(profile), uid, 0o600),
                 'state': write(root / 'worker/automation-state.json', generation.encode(state), uid, 0o600),
                 'policy': write(control / 'automation-policy.json', generation.encode(policy))}
        incident_path = write(root / 'worker/tenant-pilot-cutover.json', generation.encode(incident), uid, 0o600)
        sentinel = write(base / 'production-sentinel', b'never touched')
        preserved = {path: (path.read_bytes(), path.stat().st_mode, path.stat().st_uid, path.stat().st_gid,
                            path.stat().st_mtime_ns) for path in [*live, incident_path, sentinel]}
        calls = []

        def run(command, *args, **kwargs):
            if command[0] != '/usr/sbin/runuser':
                return native_run(command, *args, **kwargs)
            # Only substitute the external live attestation. Never run a bot.
            assert command[1:4] == ['-u', account.pw_name, '--']
            assert '--property=NoNewPrivileges=yes' in command
            assert '--property=ProtectSystem=strict' in command
            assert '--property=ProtectHome=yes' in command
            assert '--property=RestrictSUIDSGID=yes' in command
            assert command[-2] == enrollment.PROBE
            packet = json.loads(kwargs['input'])
            assert packet['image'] == generation.BASELINE_IMAGE
            assert packet['policy']['tenantPilot'] == generation.COHORT
            assert packet['profile']['applicationHostCommit'] == generation.BASELINE_COMMIT
            generation.validate_generation(packet['policy'])
            calls.append(packet)
            fresh = backup('tenant-pilot-fixture' + str(len(calls)).zfill(1))
            proof = {'state': 'GENERATION_BASELINE_VERIFIED', 'hostCommit': generation.BASELINE_COMMIT,
                     **fresh, 'bothTenantRestores': 'PASS', 'primaryOnlyVerified': True, 'gatewayChanged': False}
            return subprocess.CompletedProcess(command, 0, json.dumps(proof), '')

        monkeypatch.setattr(enrollment, 'ROOT', root)
        monkeypatch.setattr(enrollment, 'CONTROL', control)
        monkeypatch.setattr(enrollment, 'REPOSITORY', mirror.as_uri())
        monkeypatch.setattr(subprocess, 'run', run)
        enrollment._stage_trace.clear()
        fixture = SimpleNamespace(source=source, root=root, control=control, paths=paths, calls=calls,
                                  preserved=preserved, uid=uid, gid=gid, native_replace=native_replace,
                                  marker=control / 'pilot-generation-transition.json')
        try:
            yield fixture
            for path, before in preserved.items():
                assert (path.read_bytes(), path.stat().st_mode, path.stat().st_uid, path.stat().st_gid,
                        path.stat().st_mtime_ns) == before
        finally:
            sys.path[:] = old_path
            for key in list(sys.modules):
                if key == 'staging_automation' or key.startswith('staging_automation.'):
                    del sys.modules[key]
            sys.modules.update(old_modules)


class PowerLoss(BaseException):
    pass


@pytest.mark.parametrize('interrupt_after', [None, 'entry', 'profile', 'state', 'policy'])
def test_real_installer_complete_interrupted_resumed_and_idempotent(installed, monkeypatch, interrupt_after):
    fixture = installed
    if interrupt_after:
        def interrupt(path, *args, **kwargs):
            fixture.native_replace(path, *args, **kwargs)
            if path == fixture.paths[interrupt_after]:
                raise PowerLoss()
        monkeypatch.setattr(enrollment, 'replace', interrupt)
        with pytest.raises(PowerLoss):
            enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)
        assert json.loads(fixture.marker.read_bytes())['phase'] == 'PREPARED'
        gate = subprocess.run([sys.executable, '-I', '-S', '-B', str(fixture.paths['entry'])],
                              capture_output=True, text=True)
        assert gate.returncode != 0 and 'PILOT_GENERATION_HELD' in gate.stderr
        monkeypatch.setattr(enrollment, 'replace', fixture.native_replace)
        with pytest.raises(ValueError, match='EXISTING_TRANSITION_REQUIRES_REVIEW'):
            enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)
    result = enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=not interrupt_after)
    assert result['state'] == 'RECOVERED_PRIMARY_GENERATION_ENROLLED'
    assert result['initialTransitionPhase'] == ('PREPARED' if interrupt_after else 'ABSENT')
    assert result['activationAuthorized'] is False and result['gatewayChanged'] is False
    assert json.loads(fixture.marker.read_bytes())['phase'] == 'COMMITTED'
    assert fixture.marker.stat().st_uid == 0 and fixture.marker.stat().st_mode & 0o777 == 0o640
    state = json.loads(fixture.paths['state'].read_bytes())
    assert state['recoveryRequired'] is False and state['approvedImage'] == generation.BASELINE_IMAGE
    for name, path in fixture.paths.items():
        assert path.stat().st_uid == (fixture.uid if name in {'state', 'profile'} else 0)
        assert path.stat().st_gid == fixture.gid
        assert path.stat().st_mode & 0o777 == (0o600 if name in {'state', 'profile'} else 0o640)
    snapshot = {path: path.read_bytes() for path in [*fixture.paths.values(), fixture.marker]}
    repeated = enrollment.enroll(fixture.source, enrollment.APPROVAL)
    assert repeated['alreadyEnrolled'] is True and repeated['initialTransitionPhase'] == 'COMMITTED'
    assert all(path.read_bytes() == body for path, body in snapshot.items())


def test_missing_historical_fetch_fails_before_metadata_writes(installed, monkeypatch):
    fixture = installed
    original = enrollment.fetch_revision
    before = {path: path.read_bytes() for path in fixture.paths.values()}
    def reject(git_call, revision):
        if revision == enrollment.LEGACY_CONTROLLER_BASE:
            raise subprocess.CalledProcessError(128, ['git', 'fetch'])
        return original(git_call, revision)
    monkeypatch.setattr(enrollment, 'fetch_revision', reject)
    with pytest.raises(subprocess.CalledProcessError):
        enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)
    assert not fixture.marker.exists() and not fixture.calls
    assert all(path.read_bytes() == body for path, body in before.items())
    monkeypatch.setattr(enrollment, 'fetch_revision', original)
    assert enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)['state'] == 'RECOVERED_PRIMARY_GENERATION_ENROLLED'


def test_unknown_partial_state_is_never_overwritten(installed, monkeypatch):
    fixture = installed
    def interrupt(path, *args, **kwargs):
        fixture.native_replace(path, *args, **kwargs)
        if path == fixture.paths['entry']:
            raise PowerLoss()
    monkeypatch.setattr(enrollment, 'replace', interrupt)
    with pytest.raises(PowerLoss):
        enrollment.enroll(fixture.source, enrollment.APPROVAL)
    monkeypatch.setattr(enrollment, 'replace', fixture.native_replace)
    changed = fixture.paths['profile'].read_bytes() + b' '
    fixture.paths['profile'].write_bytes(changed)
    marker = fixture.marker.read_bytes()
    with pytest.raises(ValueError, match='GENERATION_STATE_CHANGED'):
        enrollment.enroll(fixture.source, enrollment.APPROVAL)
    assert fixture.paths['profile'].read_bytes() == changed
    assert fixture.marker.read_bytes() == marker


def test_fresh_only_rechecks_marker_under_operation_lock(installed, monkeypatch):
    fixture = installed
    native_fetch = enrollment.fetch_sources
    before = {path: path.read_bytes() for path in fixture.paths.values()}
    def fetch(*args):
        native_fetch(*args)
        fixture.native_replace(fixture.marker, b'protected concurrent transition', 0, fixture.gid, 0o640)
    monkeypatch.setattr(enrollment, 'fetch_sources', fetch)
    with pytest.raises(ValueError, match='EXISTING_TRANSITION_REQUIRES_REVIEW'):
        enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)
    assert enrollment._stage_trace[-1] == 'OPERATION_LOCK'
    assert fixture.marker.read_bytes() == b'protected concurrent transition'
    assert not fixture.calls
    assert all(path.read_bytes() == body for path, body in before.items())


def test_modified_installed_controller_still_fails_content_verification(installed):
    fixture = installed
    member = fixture.root / 'automation-controller/revisions' / enrollment.PREVIOUS / 'staging_automation/__init__.py'
    member.write_bytes(member.read_bytes() + b'\n# unreviewed fixture change\n')
    with pytest.raises(ValueError, match='CONTROLLER_SOURCE_MISMATCH'):
        enrollment.enroll(fixture.source, enrollment.APPROVAL, require_absent=True)
    assert not fixture.marker.exists() and not fixture.calls


@pytest.fixture
def acceptance_installed(source_mirror, monkeypatch, tmp_path):
    import pwd
    from tools import enroll_staging_tenant_acceptance as installer
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid = account.pw_uid,account.pw_gid
    mirror,source = source_mirror
    # This historical acceptance installer permits reporting-source revisions,
    # not replacing its enrolled shared client. Rehearse with that immutable
    # client, even when the current PR adds a different scoped operation to it.
    # The synthetic source exists only in this mirror; live pins are untouched.
    workflow = installer.WORKFLOW
    body = git(mirror, 'show', source + ':' + workflow)
    import re
    client = re.search(rb'          ref: ([0-9a-f]{40})\n', body).group(1).decode()
    client_path = 'tools/staging_automation_client.py'
    historical_client = {path: git(mirror, 'show', client + ':' + path) for path in
                         (client_path, 'tools/staging_automation/tenant_acceptance.py', 'tools/tenant_acceptance_report.py')}
    with tempfile.TemporaryDirectory(prefix='acceptance-registration-') as index_dir:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(index_dir) / 'index'))
        def staged(*args, input=None):
            return subprocess.run(['git', '-c', 'safe.directory=' + str(mirror),
                                   '-c', 'user.name=Disposable rehearsal',
                                   '-c', 'user.email=rehearsal@example.invalid',
                                   '-C', str(mirror), *args], input=input, env=env,
                                  capture_output=True, check=True, timeout=180).stdout.strip()
        staged('read-tree', source)
        for path, body in historical_client.items():
            blob = staged('hash-object', '-w', '--stdin', input=body).decode()
            staged('update-index', '--add', '--cacheinfo', '100644', blob, path)
        tree = staged('write-tree').decode()
        source = staged('commit-tree', tree, '-p', source,
                        input=b'Disposable historical acceptance client fixture\n').decode()
    saved_refs = {}
    for ref in ('refs/heads/main','refs/heads/develop'):
        try: saved_refs[ref] = git(mirror,'rev-parse','--verify',ref).strip().decode()
        except subprocess.CalledProcessError: saved_refs[ref] = None
    for ref in saved_refs: git(mirror,'update-ref',ref,source)
    root,control = tmp_path/'root',tmp_path/'control'
    def folder(path,owner=0):
        path.mkdir(parents=True,exist_ok=True)
        os.chown(path,owner,gid);path.chmod(0o750)
        return path
    def put(path,body,owner=0,mode=0o640):
        folder(path.parent, uid if path.parent==root/'worker' else 0)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    folder(root);folder(control)
    worker=folder(root/'deployment-worker')
    git(worker,'init','--quiet')
    git(worker,'fetch','--quiet','--depth=1',mirror.as_uri(),previous.WORKER)
    git(worker,'checkout','--quiet','--detach','FETCH_HEAD')
    previous_path=folder(root/'automation-controller/revisions'/installer.PREVIOUS)
    folder(previous_path.parent);folder(previous_path.parent.parent)
    folder(previous_path/'staging_automation')
    overlays=previous.OVERLAY|{'pilot_activation.py','pilot_cutover.py','recovery_api_repair.py','pilot_generation.py'}
    names={Path(name).name for name in git(mirror,'ls-tree','--name-only',installer.LEGACY,'tools/staging_automation/').decode().splitlines() if name.endswith('.py')}|set(previous.SOURCE_PATHS)|overlays
    for name in names:
        pin=installer.PREVIOUS if name in overlays else installer.LEGACY
        relative=previous.SOURCE_PATHS.get(name,'tools/staging_automation/'+name)
        put(previous_path/'staging_automation'/name,git(mirror,'show',pin+':'+relative))
    prepared={'candidateImage':'sha256:'+'c'*64,'fallbackImage':generation.BASELINE_IMAGE}
    state={'enabled':True,'bootstrapVerified':True,'recoveryRequired':False,
           'approvedImage':generation.BASELINE_IMAGE,'tenantPilotActivationPrepared':prepared}
    journal={'phase':'PILOT_ACTIVE','binding':{'preparedSha256':digest(json.dumps(prepared,sort_keys=True,separators=(',',':')).encode()),
             'baselineImage':state['approvedImage'],'candidateImage':prepared['candidateImage'],
             'fallbackImage':prepared['fallbackImage'],'generation':'recovered-primary-v2'}}
    policy={'controllerCommit':installer.PREVIOUS,'legacyWorkerCommit':previous.WORKER,'tenantPilotGeneration':generation.GENERATION,'tenantPilot':generation.COHORT,
            'tenantPilotActivation':{'commit':'1899c6f8cc498fefa0510d0e3f70453f6f1aa082'}}
    profile={'environment':'staging','hostSourceCommit':previous.WORKER,'stagingBotId':generation.COHORT['applicationId'],'stagingGuildId':generation.COHORT['guildIds'][0],
             'productionBotId':'888888888888888888','productionGuildId':'888888888888888889'}
    folder(root/'worker',uid)
    put(root/'worker/operation.lock',b'',uid,0o600)
    incident=put(root/'worker/tenant-pilot-cutover-v2.json',generation.encode(journal),uid,0o600)
    statefile=put(root/'worker/automation-state.json',generation.encode(state),uid,0o600)
    marker=put(control/'pilot-generation-transition.json',generation.encode({'source':installer.PREVIOUS,'phase':'COMMITTED'}))
    profilefile=put(control/'settings/profile.json',generation.encode(profile),uid,0o600)
    entry=put(root/'automation-controller/entry.py',enrollment.gate(previous_path))
    policyfile=put(control/'automation-policy.json',generation.encode(policy))
    primary=put(root/'fixture-primary.sqlite',b'preserve-primary-fixture',uid,0o600)
    secondary=put(root/'fixture-secondary.sqlite',b'preserve-secondary-fixture',uid,0o600)
    preserved={path:(path.read_bytes(),path.stat().st_mode,path.stat().st_uid,path.stat().st_mtime_ns) for path in (incident,statefile,marker,profilefile,primary,secondary)}
    native_run=subprocess.run
    def run(command,*args,**kwargs):
        if command[0]!='/usr/sbin/runuser':return native_run(command,*args,**kwargs)
        assert '--property=ProtectSystem=strict' in command and '--property=NoNewPrivileges=yes' in command
        packet=json.loads(kwargs['input'])
        assert packet['image']==prepared['candidateImage']
        return subprocess.CompletedProcess(command,0,'{"state":"ACTIVE_PILOT_VERIFIED"}','')
    monkeypatch.setattr(subprocess,'run',run)
    monkeypatch.setattr(installer,'ROOT',root);monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',mirror.as_uri())
    old_path=list(sys.path)
    old_modules={key:value for key,value in sys.modules.items() if key=='staging_automation' or key.startswith('staging_automation.')}
    for key in old_modules:del sys.modules[key]
    try:
        yield SimpleNamespace(installer=installer,source=source,entry=entry,policy=policyfile,
                              marker=control/'tenant-acceptance-transition.json',root=root)
        for path,before in preserved.items():
            assert (path.read_bytes(),path.stat().st_mode,path.stat().st_uid,path.stat().st_mtime_ns)==before
    finally:
        for ref,pin in saved_refs.items():
            if pin is None:git(mirror,'update-ref','-d',ref)
            else:git(mirror,'update-ref',ref,pin)
        sys.path[:]=old_path
        for key in list(sys.modules):
            if key=='staging_automation' or key.startswith('staging_automation.'):del sys.modules[key]
        sys.modules.update(old_modules)


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED'])
def test_readonly_acceptance_enrollment_and_interrupted_resume_preserve_active_pilot(acceptance_installed,boundary):
    f=acceptance_installed
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    if boundary:
        with pytest.raises(PowerLoss):f.installer.enroll(f.source,f.installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(f.marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=f.installer.enroll(f.source,f.installer.APPROVAL)
    assert result['state']=='TENANT_ACCEPTANCE_ENROLLED'
    assert result['gatewayChanged'] is False and result['databaseChanged'] is False
    assert json.loads(f.marker.read_bytes())['phase']=='COMMITTED'
    policy=json.loads(f.policy.read_bytes())
    assert policy['controllerCommit']==f.source and 'tenantAcceptance' in policy
    assert f.installer.enroll(f.source,f.installer.APPROVAL)==result


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED'])
def test_acceptance_source_revision_preserves_original_enrollment_and_resumes(acceptance_installed,source_mirror,tmp_path,monkeypatch,boundary):
    import types
    f=acceptance_installed
    mirror,_=source_mirror
    # Replay each actual immutable installer in order, not a fabricated gate.
    for index,(_,pin) in enumerate(f.installer.ANCESTRY):
        oldfile=tmp_path/f'ancestor-{index}.py'
        oldfile.write_bytes(git(mirror,'show',pin+':tools/enroll_staging_tenant_acceptance.py'))
        old=types.ModuleType(f'ancestor_{index}');old.__file__=str(oldfile)
        exec(compile(oldfile.read_bytes(),str(oldfile),'exec'),old.__dict__)
        monkeypatch.setattr(old,'ROOT',f.root);monkeypatch.setattr(old,'CONTROL',f.policy.parent)
        monkeypatch.setattr(old,'REPOSITORY',mirror.as_uri())
        if index:
            old.enroll(pin,old.REVISION_APPROVAL,revise=True)
        else:
            old.enroll(pin,old.APPROVAL)
    original=f.marker.read_bytes()
    parents={f.policy.parent/name:(f.policy.parent/name).read_bytes() for name,_ in f.installer.ANCESTRY}
    before_policy=json.loads(f.policy.read_bytes())
    prior=f.root/'automation-controller/revisions'/f.installer.REVISION_PREVIOUS
    prior_modules={p.name:p.read_bytes() for p in (prior/'staging_automation').iterdir()}
    def interrupt(stage):
        if stage==boundary:raise PowerLoss()
    if boundary:
        with pytest.raises(PowerLoss):
            f.installer.enroll(f.source,f.installer.REVISION_APPROVAL,revise=True,checkpoint=interrupt)
        if boundary in ('entry','policy'):
            held=subprocess.run([sys.executable,'-B',str(f.entry)],capture_output=True,text=True,timeout=20)
            assert held.returncode!=0 and 'ACCEPTANCE_ENROLLMENT_HELD' in held.stderr
    result=f.installer.enroll(f.source,f.installer.REVISION_APPROVAL,revise=True)
    assert result['state']=='TENANT_ACCEPTANCE_SOURCE_REVISED'
    assert f.marker.read_bytes()==original
    assert all(path.read_bytes()==body for path,body in parents.items())
    assert json.loads((f.policy.parent/f.installer.SOURCE_TRANSITION).read_bytes())['phase']=='COMMITTED'
    after=json.loads(f.policy.read_bytes())
    assert {k:v for k,v in after.items() if k not in {'controllerCommit','tenantAcceptance'}}=={k:v for k,v in before_policy.items() if k not in {'controllerCommit','tenantAcceptance'}}
    assert after['tenantAcceptance']['workflowSha256']==before_policy['tenantAcceptance']['workflowSha256']
    current=f.root/'automation-controller/revisions'/f.source
    assert {p.name:p.read_bytes() for p in (current/'staging_automation').iterdir()}==prior_modules
    assert f.installer.enroll(f.source,f.installer.REVISION_APPROVAL,revise=True)==result

@pytest.fixture
def active_upgrade_installed(source_mirror, monkeypatch, tmp_path):
    import pwd
    from tools import enroll_staging_tenant_acceptance as acceptance
    from test_staging_pilot_generation import active_documents
    mirror, source = source_mirror
    old_main = git(mirror,'rev-parse','refs/heads/main').strip().decode()
    git(mirror,'update-ref','refs/heads/main',source)
    account = pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid = account.pw_uid,account.pw_gid
    root,control=tmp_path/'root',tmp_path/'control'
    def folder(path, owner=0):
        path.mkdir(parents=True,exist_ok=True);os.chown(path,owner,gid);path.chmod(0o750)
        return path
    def put(path,body,owner=0,mode=0o640):
        folder(path.parent, uid if path.parent==root/'worker' else 0)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    folder(root);folder(control)
    worker=folder(root/'deployment-worker')
    git(worker,'init','--quiet')
    git(worker,'fetch','--quiet','--depth=1',mirror.as_uri(),previous.WORKER)
    git(worker,'checkout','--quiet','--detach','FETCH_HEAD')
    previous_path=folder(root/'automation-controller/revisions'/enrollment.ACTIVE_PREVIOUS)
    folder(previous_path.parent);folder(previous_path.parent.parent)
    folder(previous_path/'staging_automation')
    overlays=previous.OVERLAY|{'pilot_activation.py','pilot_cutover.py','recovery_api_repair.py','pilot_generation.py'}
    names={Path(name).name for name in git(mirror,'ls-tree','--name-only',enrollment.LEGACY_CONTROLLER_BASE,'tools/staging_automation/').decode().splitlines() if name.endswith('.py')}|set(previous.SOURCE_PATHS)|overlays|{'tenant_acceptance.py'}
    for name in names:
        pin=(enrollment.ACTIVE_PREVIOUS if name in {'bridge.py','policy.py','oidc.py','tenant_acceptance.py'}
             else enrollment.ACTIVE_GENERATION_SOURCE if name in overlays else enrollment.LEGACY_CONTROLLER_BASE)
        relative=previous.SOURCE_PATHS.get(name,'tools/staging_automation/'+name)
        put(previous_path/'staging_automation'/name,git(mirror,'show',pin+':'+relative))
    policy,profile,state,journal=active_documents()
    policy.update(controllerCommit=enrollment.ACTIVE_PREVIOUS,legacyWorkerCommit=previous.WORKER)
    profile['hostSourceCommit']=previous.WORKER
    collector={}
    for name in acceptance.FILES:
        body=git(mirror,'show',enrollment.ACTIVE_PREVIOUS+':'+name)
        put(previous_path/'pilot-source'/name,body)
        collector[name]=digest(body)
    policy['tenantAcceptance']={'sourceSha256':collector,'workflowSha256':'a'*64}
    folder(root/'worker',uid)
    put(root/'worker/operation.lock',b'',uid,0o600)
    history=[put(control/name,generation.encode({'source':pin,'phase':'COMMITTED'})) for name,pin in
             (('pilot-generation-transition.json',enrollment.ACTIVE_GENERATION_SOURCE),*acceptance.ANCESTRY,
              (acceptance.SOURCE_TRANSITION,enrollment.ACTIVE_PREVIOUS))]
    journalfile=put(root/'worker/tenant-pilot-cutover-v2.json',generation.encode(journal),uid,0o600)
    statefile=put(root/'worker/automation-state.json',generation.encode(state),uid,0o600)
    profilefile=put(control/'settings/profile.json',generation.encode(profile),uid,0o600)
    monkeypatch.setattr(acceptance,'ROOT',root);monkeypatch.setattr(acceptance,'CONTROL',control)
    entry=put(root/'automation-controller/entry.py',acceptance.launcher(previous_path,revise=True))
    policyfile=put(control/'automation-policy.json',generation.encode(policy))
    primary=put(root/'fixture-primary.sqlite',b'primary-not-modified',uid,0o600)
    secondary=put(root/'fixture-secondary.sqlite',b'secondary-not-modified',uid,0o600)
    preserved={path:path.read_bytes() for path in [*history,journalfile,primary,secondary]}
    native_run=subprocess.run
    def run(command,*args,**kwargs):
        if command[0]!='/usr/sbin/runuser':return native_run(command,*args,**kwargs)
        packet=json.loads(kwargs['input'])
        assert '--property=ProtectSystem=strict' in command and '--property=NoNewPrivileges=yes' in command
        assert packet['profile']['pilotGeneration']==generation.ACTIVE_GENERATION['id']
        assert packet['profile']['baseImage']==generation.ACTIVE_BASELINE_IMAGE
        return subprocess.CompletedProcess(command,0,json.dumps({'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                                                                'hostCommit':generation.ACTIVE_BASELINE_COMMIT}),'')
    monkeypatch.setattr(subprocess,'run',run)
    monkeypatch.setattr(enrollment,'ROOT',root);monkeypatch.setattr(enrollment,'CONTROL',control)
    monkeypatch.setattr(enrollment,'REPOSITORY',mirror.as_uri())
    old_path=list(sys.path)
    old_modules={key:value for key,value in sys.modules.items() if key=='staging_automation' or key.startswith('staging_automation.')}
    for key in old_modules:del sys.modules[key]
    try:
        yield SimpleNamespace(source=source,mirror=mirror,root=root,entry=entry,policy=policyfile,profile=profilefile,state=statefile,
                              marker=control/enrollment.ACTIVE_TRANSITION)
        assert all(path.read_bytes()==body for path,body in preserved.items())
    finally:
        git(mirror,'update-ref','refs/heads/main',old_main)
        sys.path[:]=old_path
        for key in list(sys.modules):
            if key=='staging_automation' or key.startswith('staging_automation.'):del sys.modules[key]
        sys.modules.update(old_modules)


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED'])
def test_active_rc4_enrollment_real_filesystem_and_retry(active_upgrade_installed,boundary):
    f=active_upgrade_installed
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    if boundary:
        with pytest.raises(PowerLoss):
            enrollment.enroll_active(f.source,enrollment.ACTIVE_APPROVAL,checkpoint=interrupt)
        assert json.loads(f.marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    receipt=enrollment.enroll_active(f.source,enrollment.ACTIVE_APPROVAL)
    assert receipt['state']=='RC4_ACTIVE_GENERATION_ENROLLED' and receipt['activationAuthorized'] is False
    assert json.loads(f.marker.read_bytes())['phase']=='COMMITTED'
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.ACTIVE_GENERATION
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.ACTIVE_BASELINE_IMAGE
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.ACTIVE_BASELINE_IMAGE
    assert enrollment.enroll_active(f.source,enrollment.ACTIVE_APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'entry','policy'])
def test_single_layer_repair_preserves_real_enrollment_and_resumes(active_upgrade_installed, monkeypatch, boundary):
    from tools import repair_staging_rc4_overlay as repair
    f = active_upgrade_installed
    repair_source = '8fe109bbd0cae2dd0436e25099b44627c2a2a5ef'
    # Reconstruct the exact previously enrolled revision, not the repair candidate.
    receipt = enrollment.enroll_active(repair.PREVIOUS, enrollment.ACTIVE_APPROVAL)
    assert receipt['state'] == 'RC4_ACTIVE_GENERATION_ENROLLED'
    preserved = {path: path.read_bytes() for path in (f.marker, f.profile, f.state)}
    old_policy = json.loads(f.policy.read_bytes())
    monkeypatch.setattr(repair, 'ROOT', f.root)
    monkeypatch.setattr(repair, 'CONTROL', f.marker.parent)
    monkeypatch.setattr(repair, 'REPOSITORY', f.mirror.as_uri())
    native = repair.switch
    if boundary:
        def interrupt(plan, read, write):
            def step(name, body):
                write(name, body)
                if name == boundary:
                    raise PowerLoss()
            native(plan, read, step)
        monkeypatch.setattr(repair, 'switch', interrupt)
        with pytest.raises(PowerLoss):
            repair.repair(repair_source, repair.APPROVAL)
        marker = f.marker.parent / repair.MARKER
        assert json.loads(marker.read_bytes())['phase'] == 'PREPARED'
        monkeypatch.setattr(repair, 'switch', native)
    receipt = repair.repair(repair_source, repair.APPROVAL)
    assert receipt['state'] == 'RC4_OVERLAY_REPAIR_INSTALLED'
    assert receipt['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes()) == {**old_policy, 'controllerCommit': repair_source}
    assert all(path.read_bytes() == body for path, body in preserved.items())
    revision = f.root / 'automation-controller/revisions' / repair_source
    previous_revision = revision.parent / repair.PREVIOUS
    builder = 'pilot-source/' + repair.BUILDER
    assert (revision / builder).read_bytes() == git(f.mirror,'show',repair_source+':'+repair.BUILDER)
    assert (previous_revision / builder).read_bytes() == git(f.mirror,'show',repair.PREVIOUS+':'+repair.BUILDER)
    assert repair.repair(repair_source, repair.APPROVAL)['alreadyInstalled'] is True



@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED'])
def test_rc5_enrollment_preserves_terminal_rc4_and_resumes(active_upgrade_installed, monkeypatch, boundary):
    from tools import repair_staging_rc4_overlay as repair
    from tools import enroll_staging_rc5 as rc5
    from tools.staging_automation.pilot_cutover import digest as prepared_digest
    import pwd

    f=active_upgrade_installed
    uid=pwd.getpwnam('gamerhq-staging-bridge').pw_uid
    gid=pwd.getpwnam('gamerhq-staging-bridge').pw_gid
    enrollment.enroll_active(repair.PREVIOUS,enrollment.ACTIVE_APPROVAL)
    monkeypatch.setattr(repair,'ROOT',f.root)
    monkeypatch.setattr(repair,'CONTROL',f.marker.parent)
    monkeypatch.setattr(repair,'REPOSITORY',f.mirror.as_uri())
    repair.repair(rc5.PREVIOUS,repair.APPROVAL)
    # Model only the separately completed, already attested RC4 cutover.
    state=json.loads(f.state.read_bytes())
    prepared={'generation':generation.ACTIVE_GENERATION['id'],'candidateCommit':generation.RC4_PIN['commit'],
              'candidateImage':generation.RC5_BASELINE_IMAGE,'fallbackImage':generation.ACTIVE_BASELINE_IMAGE,
              'state':'PILOT_ACTIVATION_PREPARED','activationAuthorized':False,'gatewayStarted':False,
              'containerRollbackRehearsal':'PASS','fallbackRollbackRehearsal':'PASS'}
    state.update(approvedImage=generation.RC5_BASELINE_IMAGE,tenantPilotActivationPrepared=prepared,
                 usedTokens={'prior-token':999})
    f.state.write_bytes(generation.encode(state))
    journal=f.root/'worker'/rc5.RC4_JOURNAL
    journal.write_bytes(generation.encode({'phase':'PILOT_ACTIVE','activationRun':'45964257925',
        'baselineContainer':'d'*64,'checkpoint':{},'binding':{'preparedSha256':prepared_digest(prepared),
        'generation':generation.ACTIVE_GENERATION['id'],'baselineImage':generation.ACTIVE_BASELINE_IMAGE,
        'candidateImage':generation.RC5_BASELINE_IMAGE,'fallbackImage':generation.ACTIVE_BASELINE_IMAGE}}))
    os.chown(journal,uid,gid);journal.chmod(0o600)
    preserved={p:p.read_bytes() for p in (f.marker,f.marker.parent/rc5.RC4_MARKER,journal)}
    monkeypatch.setattr(rc5,'ROOT',f.root)
    monkeypatch.setattr(rc5,'CONTROL',f.marker.parent)
    monkeypatch.setattr(rc5,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc5-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC5_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC5_BASELINE_IMAGE
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC4_PIN
            assert '--property=ProtectSystem=strict' in command and '--property=NoNewPrivileges=yes' in command
            return subprocess.CompletedProcess(command,0,json.dumps({'state':'ACTIVE_PILOT_VERIFIED',
                'admissionPreserved':True,'hostCommit':generation.RC4_PIN['commit']}),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    if boundary:
        with pytest.raises(PowerLoss):
            rc5.enroll(f.source,rc5.APPROVAL,checkpoint=interrupt)
        assert json.loads((f.marker.parent/rc5.MARKER).read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc5.enroll(f.source,rc5.APPROVAL)
    assert result['state']=='RC5_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC5_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']=={'prior-token':999}
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC5_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc5.RC5_JOURNAL).exists()
    assert rc5.enroll(f.source,rc5.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED'])
def test_rc6_enrollment_preserves_terminal_rc5_and_resumes(active_upgrade_installed, monkeypatch, boundary):
    from tools import repair_staging_rc4_overlay as repair
    from tools import enroll_staging_rc5 as rc5
    from tools import enroll_staging_rc6 as rc6
    from tools.staging_automation.pilot_cutover import digest as prepared_digest
    import pwd

    f=active_upgrade_installed
    uid=pwd.getpwnam('gamerhq-staging-bridge').pw_uid
    gid=pwd.getpwnam('gamerhq-staging-bridge').pw_gid
    enrollment.enroll_active(repair.PREVIOUS,enrollment.ACTIVE_APPROVAL)
    monkeypatch.setattr(repair,'ROOT',f.root)
    monkeypatch.setattr(repair,'CONTROL',f.marker.parent)
    monkeypatch.setattr(repair,'REPOSITORY',f.mirror.as_uri())
    repair.repair(rc5.PREVIOUS,repair.APPROVAL)
    # Model only the separately completed, already attested RC4 cutover.
    state=json.loads(f.state.read_bytes())
    prepared={'generation':generation.ACTIVE_GENERATION['id'],'candidateCommit':generation.RC4_PIN['commit'],
              'candidateImage':generation.RC5_BASELINE_IMAGE,'fallbackImage':generation.ACTIVE_BASELINE_IMAGE,
              'state':'PILOT_ACTIVATION_PREPARED','activationAuthorized':False,'gatewayStarted':False,
              'containerRollbackRehearsal':'PASS','fallbackRollbackRehearsal':'PASS'}
    state.update(approvedImage=generation.RC5_BASELINE_IMAGE,tenantPilotActivationPrepared=prepared,
                 usedTokens={'prior-token':999})
    f.state.write_bytes(generation.encode(state))
    journal=f.root/'worker'/rc5.RC4_JOURNAL
    journal.write_bytes(generation.encode({'phase':'PILOT_ACTIVE','activationRun':'45964257925',
        'baselineContainer':'d'*64,'checkpoint':{},'binding':{'preparedSha256':prepared_digest(prepared),
        'generation':generation.ACTIVE_GENERATION['id'],'baselineImage':generation.ACTIVE_BASELINE_IMAGE,
        'candidateImage':generation.RC5_BASELINE_IMAGE,'fallbackImage':generation.ACTIVE_BASELINE_IMAGE}}))
    os.chown(journal,uid,gid);journal.chmod(0o600)
    preserved={p:p.read_bytes() for p in (f.marker,f.marker.parent/rc5.RC4_MARKER,journal)}
    monkeypatch.setattr(rc5,'ROOT',f.root)
    monkeypatch.setattr(rc5,'CONTROL',f.marker.parent)
    monkeypatch.setattr(rc5,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc5-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC5_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC5_BASELINE_IMAGE
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC4_PIN
            assert '--property=ProtectSystem=strict' in command and '--property=NoNewPrivileges=yes' in command
            return subprocess.CompletedProcess(command,0,json.dumps({'state':'ACTIVE_PILOT_VERIFIED',
                'admissionPreserved':True,'hostCommit':generation.RC4_PIN['commit']}),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)

    # Enroll the historical RC5 revision exactly, then model the separately
    # completed RC5 cutover before exercising the new sealed transaction.
    receipt = rc5.enroll(rc6.PREVIOUS, rc5.APPROVAL)
    assert receipt['state'] == 'RC5_ACTIVE_GENERATION_ENROLLED'
    state = json.loads(f.state.read_bytes())
    prepared = {'generation':generation.RC5_GENERATION['id'],
                'candidateCommit':generation.RC5_PIN['commit'],
                'candidateImage':generation.RC6_BASELINE_IMAGE,
                'fallbackImage':generation.RC5_BASELINE_IMAGE,
                'state':'PILOT_ACTIVATION_PREPARED','activationAuthorized':False,'gatewayStarted':False,
                'containerRollbackRehearsal':'PASS','fallbackRollbackRehearsal':'PASS'}
    state.update(approvedImage=generation.RC6_BASELINE_IMAGE,tenantPilotActivationPrepared=prepared)
    f.state.write_bytes(generation.encode(state))
    journal5 = f.root/'worker'/rc6.RC5_JOURNAL
    journal5.write_bytes(generation.encode({'phase':'PILOT_ACTIVE','activationRun':'46262609322',
        'baselineContainer':'e'*64,'checkpoint':{},'binding':{'preparedSha256':prepared_digest(prepared),
        'generation':generation.RC5_GENERATION['id'],'baselineImage':generation.RC5_BASELINE_IMAGE,
        'candidateImage':generation.RC6_BASELINE_IMAGE,'fallbackImage':generation.RC5_BASELINE_IMAGE}}))
    os.chown(journal5,uid,gid);journal5.chmod(0o600)
    preserved.update({p:p.read_bytes() for p in (f.marker.parent/rc6.RC5_MARKER,journal5)})
    monkeypatch.setattr(rc6,'ROOT',f.root)
    monkeypatch.setattr(rc6,'CONTROL',f.marker.parent)
    monkeypatch.setattr(rc6,'REPOSITORY',f.mirror.as_uri())
    rc5_run = subprocess.run
    def run6(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc6-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC6_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC6_BASELINE_IMAGE
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC5_PIN
            assert '--property=ProtectSystem=strict' in command and '--property=NoNewPrivileges=yes' in command
            return subprocess.CompletedProcess(command,0,json.dumps({'state':'ACTIVE_PILOT_VERIFIED',
                'admissionPreserved':True,'hostCommit':generation.RC5_PIN['commit']}),'')
        return rc5_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run6)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    if boundary:
        with pytest.raises(PowerLoss):
            rc6.enroll(f.source,rc6.APPROVAL,checkpoint=interrupt)
        assert json.loads((f.marker.parent/rc6.MARKER).read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc6.enroll(f.source,rc6.APPROVAL)
    assert result['state']=='RC6_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC6_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']=={'prior-token':999}
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC6_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc6.RC6_JOURNAL).exists()
    assert rc6.enroll(f.source,rc6.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','capacity'])
def test_rc7_enrollment_from_repaired_rc6_preserves_history_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc7 as rc7
    from test_staging_pilot_generation import rc7_documents
    import pwd
    f=active_upgrade_installed
    f.source='33d194e73147f3d9fe59dd6afee01f7c49fde52b'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent == f.root or parent == control or parent == f.root.parent:
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==f.root/'worker' else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/rc7.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        # The installed revision also carries the unchanged policy dependency
        # imported by the isolated generation builder. Model those real bytes.
        for name in rc7.MODULES | {'policy.py'}:
            put(old/prefix/name,git(f.mirror,'show',rc7.PREVIOUS+':tools/staging_automation/'+name))
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',
                 git(f.mirror,'show',rc7.PREVIOUS+':tools/staging_tenant_rehearsal.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc7_documents()
    policy.update(controllerCommit=rc7.PREVIOUS,legacyWorkerCommit=previous.WORKER)
    policy['tenantAcceptance']={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}
    old_policy={**policy,'controllerCommit':'bea8159ebb06ef11de8d951d2a8b1778ed32b09c'}
    old_entry=b'original rc6 entry'
    repaired_entry=b'repaired rc6 entry'
    original={'entry':old_entry,'policy':generation.encode(old_policy),'profile':generation.encode(profile),
              'state':generation.encode(state)}
    ancestor=put(control/rc7.RC6_ORIGINAL,generation.encode({
        'source':old_policy['controllerCommit'],'phase':'COMMITTED',
        'plan':rc7.enrollment_plan(original,original)}))
    repair=put(control/rc7.RC6_MARKER,generation.encode({
        'source':rc7.PREVIOUS,'phase':'COMMITTED','retentionLimit':20,
        'ancestorSha256':{rc7.RC6_ORIGINAL:digest(ancestor.read_bytes())},
        'entryBefore':old_entry.hex(),'entryAfter':repaired_entry.hex(),
        'policyBefore':generation.encode(old_policy).hex(),'policyAfter':generation.encode(policy).hex()}))
    put(f.entry,repaired_entry)
    put(f.policy,generation.encode(policy))
    put(f.profile,generation.encode(profile),uid,0o600)
    put(f.state,generation.encode(state),uid,0o600)
    journalfile=put(f.root/'worker'/rc7.RC6_JOURNAL,generation.encode(journal),uid,0o600)
    preserved={p:p.read_bytes() for p in (ancestor,repair,journalfile,retained,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(rc7,'ROOT',f.root)
    monkeypatch.setattr(rc7,'CONTROL',control)
    monkeypatch.setattr(rc7,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    capacity=[boundary!='capacity']
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc7-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC7_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC7_BASELINE_IMAGE
            assert packet['oldPolicy']==policy and packet['journal']==journal
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC6_PIN
            assert '--property=ProtectSystem=strict' in command
            assert 'tx.verify_checkpoint(record,recovery=True)' in command[-2]
            assert 'require_backup_capacity(b,4)' in command[-2]
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                   'hostCommit':generation.RC6_PIN['commit'],'checkpointVerified':True,
                   'backupCount':16 if capacity[0] else 17,'capacityReady':capacity[0]}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/rc7.MARKER
    if boundary=='capacity':
        with pytest.raises(ValueError,match='DISK_BUDGET_REQUIRES_OWNER'):
            rc7.enroll(f.source,rc7.APPROVAL)
        assert not marker.exists()
        assert all(p.read_bytes()==body for p,body in before.items())
        capacity[0]=True
    elif boundary:
        with pytest.raises(PowerLoss):
            rc7.enroll(f.source,rc7.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc7.enroll(f.source,rc7.APPROVAL)
    assert result['state']=='RC7_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC7_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC7_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc7.RC7_JOURNAL).exists()
    assert rc7.enroll(f.source,rc7.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','capacity'])
def test_rc8_enrollment_from_active_rc7_preserves_history_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc8 as rc8
    from test_staging_pilot_generation import rc8_documents
    import pwd
    f=active_upgrade_installed
    # Replay the historical installer against its exact qualified controller,
    # not the moving RC9 checkout whose extra files must be rejected.
    f.source='b268ad15dc8623fbdbc0c4fef710ef1231b98bc2'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent == f.root or parent == control or parent == f.root.parent:
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==f.root/'worker' else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/rc8.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        # The installed revision also carries the unchanged policy dependency
        # imported by the isolated generation builder. Model those real bytes.
        for name in rc8.MODULES | {'policy.py'}:
            put(old/prefix/name,git(f.mirror,'show',rc8.PREVIOUS+':tools/staging_automation/'+name))
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',
                 git(f.mirror,'show',rc8.PREVIOUS+':tools/staging_tenant_rehearsal.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc8_documents()
    policy.update(controllerCommit=rc8.PREVIOUS,legacyWorkerCommit=previous.WORKER)
    policy['tenantAcceptance']={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}
    entry=b'committed rc7 entry'
    original={'entry':entry,'policy':generation.encode(policy),'profile':generation.encode(profile),
              'state':generation.encode(state)}
    ancestor=put(control/'pilot-rc7-fixture-ancestor.json',generation.encode({
        'source':'a'*40,'phase':'COMMITTED'}))
    prior=put(control/rc8.RC7_MARKER,generation.encode({
        'source':rc8.PREVIOUS,'phase':'COMMITTED',
        'ancestorSha256':{ancestor.name:digest(ancestor.read_bytes())},
        'plan':rc8.enrollment_plan(original,original)}))
    put(f.entry,entry)
    put(f.policy,generation.encode(policy))
    put(f.profile,generation.encode(profile),uid,0o600)
    put(f.state,generation.encode(state),uid,0o600)
    journalfile=put(f.root/'worker'/rc8.RC7_JOURNAL,generation.encode(journal),uid,0o600)
    preserved={p:p.read_bytes() for p in (ancestor,prior,journalfile,retained,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(rc8,'ROOT',f.root)
    monkeypatch.setattr(rc8,'CONTROL',control)
    monkeypatch.setattr(rc8,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    capacity=[boundary!='capacity']
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc8-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC8_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC8_BASELINE_IMAGE
            assert packet['oldPolicy']==policy and packet['journal']==journal
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC7_PIN
            assert '--property=ProtectSystem=strict' in command
            assert 'tx.verify_checkpoint(record,recovery=True)' in command[-2]
            assert 'require_backup_capacity(b,4)' in command[-2]
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                   'hostCommit':generation.RC7_PIN['commit'],'checkpointVerified':True,
                   'backupCount':16 if capacity[0] else 17,'capacityReady':capacity[0]}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/rc8.MARKER
    if boundary=='capacity':
        with pytest.raises(ValueError,match='DISK_BUDGET_REQUIRES_OWNER'):
            rc8.enroll(f.source,rc8.APPROVAL)
        assert not marker.exists()
        assert all(p.read_bytes()==body for p,body in before.items())
        capacity[0]=True
    elif boundary:
        with pytest.raises(PowerLoss):
            rc8.enroll(f.source,rc8.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc8.enroll(f.source,rc8.APPROVAL)
    assert result['state']=='RC8_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC8_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC8_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc8.RC8_JOURNAL).exists()
    assert rc8.enroll(f.source,rc8.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','capacity'])
def test_rc9_enrollment_from_active_rc8_preserves_history_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc9 as rc9
    from test_staging_pilot_generation import rc9_documents
    import pwd
    f=active_upgrade_installed
    # Replay the sealed RC9 installer, not the later RC10 source scope.
    f.source='1ade2b198cd2b479ec9ad2053eaaa1d95ee10010'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent == f.root or parent == control or parent == f.root.parent:
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==f.root/'worker' else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/rc9.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        # The installed revision also carries the unchanged policy dependency
        # imported by the isolated generation builder. Model those real bytes.
        for name in rc9.MODULES | {'policy.py'}:
            put(old/prefix/name,git(f.mirror,'show',rc9.PREVIOUS+':tools/staging_automation/'+name))
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',
                 git(f.mirror,'show',rc9.PREVIOUS+':tools/staging_tenant_rehearsal.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc9_documents()
    policy.update(controllerCommit=rc9.PREVIOUS,legacyWorkerCommit=previous.WORKER)
    policy['tenantAcceptance']={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}
    entry=b'committed rc8 entry'
    original={'entry':entry,'policy':generation.encode(policy),'profile':generation.encode(profile),
              'state':generation.encode(state)}
    ancestor=put(control/'pilot-rc8-fixture-ancestor.json',generation.encode({
        'source':'a'*40,'phase':'COMMITTED'}))
    prior=put(control/rc9.RC8_MARKER,generation.encode({
        'source':rc9.PREVIOUS,'phase':'COMMITTED',
        'ancestorSha256':{ancestor.name:digest(ancestor.read_bytes())},
        'plan':rc9.enrollment_plan(original,original)}))
    put(f.entry,entry)
    put(f.policy,generation.encode(policy))
    put(f.profile,generation.encode(profile),uid,0o600)
    put(f.state,generation.encode(state),uid,0o600)
    journalfile=put(f.root/'worker'/rc9.RC8_JOURNAL,generation.encode(journal),uid,0o600)
    preserved={p:p.read_bytes() for p in (ancestor,prior,journalfile,retained,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(rc9,'ROOT',f.root)
    monkeypatch.setattr(rc9,'CONTROL',control)
    monkeypatch.setattr(rc9,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    capacity=[boundary!='capacity']
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc9-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC9_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC9_BASELINE_IMAGE
            assert packet['oldPolicy']==policy and packet['journal']==journal
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC8_PIN
            assert '--property=ProtectSystem=strict' in command
            assert 'tx.verify_checkpoint(record,recovery=True)' in command[-2]
            assert 'require_backup_capacity(b,4)' in command[-2]
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                   'hostCommit':generation.RC8_PIN['commit'],'checkpointVerified':True,
                   'backupCount':16 if capacity[0] else 17,'capacityReady':capacity[0]}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/rc9.MARKER
    if boundary=='capacity':
        with pytest.raises(ValueError,match='DISK_BUDGET_REQUIRES_OWNER'):
            rc9.enroll(f.source,rc9.APPROVAL)
        assert not marker.exists()
        assert all(p.read_bytes()==body for p,body in before.items())
        capacity[0]=True
    elif boundary:
        with pytest.raises(PowerLoss):
            rc9.enroll(f.source,rc9.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc9.enroll(f.source,rc9.APPROVAL)
    assert result['state']=='RC9_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC9_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC9_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc9.RC9_JOURNAL).exists()
    assert rc9.enroll(f.source,rc9.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','capacity'])
def test_rc10_enrollment_from_active_rc9_preserves_history_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc10 as rc10
    from test_staging_pilot_generation import rc10_documents
    import pwd
    f=active_upgrade_installed
    # Replay the original frozen installer, not the later repair source scope.
    f.source='da5e0bce774edd6b992050520b9633cf365ef82e'
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent == f.root or parent == control or parent == f.root.parent:
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==f.root/'worker' else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/rc10.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        # The installed revision also carries the unchanged policy dependency
        # imported by the isolated generation builder. Model those real bytes.
        for name in rc10.MODULES | {'policy.py'}:
            put(old/prefix/name,git(f.mirror,'show',rc10.PREVIOUS+':tools/staging_automation/'+name))
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',
                 git(f.mirror,'show',rc10.PREVIOUS+':tools/staging_tenant_rehearsal.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    policy,profile,state,journal=rc10_documents()
    policy.update(controllerCommit=rc10.PREVIOUS,legacyWorkerCommit=previous.WORKER)
    policy['tenantAcceptance']={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}
    entry=b'committed rc9 entry'
    original={'entry':entry,'policy':generation.encode(policy),'profile':generation.encode(profile),
              'state':generation.encode(state)}
    ancestor=put(control/'pilot-rc9-fixture-ancestor.json',generation.encode({
        'source':'a'*40,'phase':'COMMITTED'}))
    prior=put(control/rc10.RC9_MARKER,generation.encode({
        'source':rc10.PREVIOUS,'phase':'COMMITTED',
        'ancestorSha256':{ancestor.name:digest(ancestor.read_bytes())},
        'plan':rc10.enrollment_plan(original,original)}))
    put(f.entry,entry)
    put(f.policy,generation.encode(policy))
    put(f.profile,generation.encode(profile),uid,0o600)
    put(f.state,generation.encode(state),uid,0o600)
    journalfile=put(f.root/'worker'/rc10.RC9_JOURNAL,generation.encode(journal),uid,0o600)
    preserved={p:p.read_bytes() for p in (ancestor,prior,journalfile,retained,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(rc10,'ROOT',f.root)
    monkeypatch.setattr(rc10,'CONTROL',control)
    monkeypatch.setattr(rc10,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    capacity=[boundary!='capacity']
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc10-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC10_GENERATION['id']
            assert packet['profile']['baseImage']==generation.RC10_BASELINE_IMAGE
            assert packet['oldPolicy']==policy and packet['journal']==journal
            assert packet['policy']['tenantPilotCutover']['fallback']==generation.RC9_PIN
            assert '--property=ProtectSystem=strict' in command
            assert 'tx.verify_checkpoint(record,recovery=True)' in command[-2]
            assert 'require_backup_capacity(b,4)' in command[-2]
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                   'hostCommit':generation.RC9_PIN['commit'],'checkpointVerified':True,
                   'backupCount':16 if capacity[0] else 17,'capacityReady':capacity[0]}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/rc10.MARKER
    if boundary=='capacity':
        with pytest.raises(ValueError,match='DISK_BUDGET_REQUIRES_OWNER'):
            rc10.enroll(f.source,rc10.APPROVAL)
        assert not marker.exists()
        assert all(p.read_bytes()==body for p,body in before.items())
        capacity[0]=True
    elif boundary:
        with pytest.raises(PowerLoss):
            rc10.enroll(f.source,rc10.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=rc10.enroll(f.source,rc10.APPROVAL)
    assert result['state']=='RC10_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())['tenantPilotGeneration']==generation.RC10_GENERATION
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['baseImage']==generation.RC10_BASELINE_IMAGE
    assert all(p.read_bytes()==body for p,body in preserved.items())
    assert not (f.root/'worker'/rc10.RC10_JOURNAL).exists()
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in rc10.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
            assert not (old/prefix/name).exists()
    assert rc10.enroll(f.source,rc10.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED','bad-proof','state-changed'])
def test_rc10_controller_only_repair_preserves_state_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc10_repair as repair
    import pwd
    f=active_upgrade_installed
    f.source='c1be74e630900669b509436f8ec24008aa55b16c'
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==worker else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/repair.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in repair.MODULES:
            put(old/prefix/name,git(f.mirror,'show',repair.PREVIOUS+':tools/staging_automation/'+name))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',b'unchanged rehearsal')
    git(f.mirror,'update-ref','refs/heads/main',repair.PREVIOUS)
    policy={'controllerCommit':repair.PREVIOUS,'legacyWorkerCommit':previous.WORKER,
            'tenantPilotGeneration':generation.RC10_GENERATION,
            'tenantAcceptance':{'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}}
    for name,key in (('staging-rc10-pilot-prepare.yml','tenantPilotActivation'),
                     ('staging-rc10-pilot-cutover.yml','tenantPilotCutover')):
        policy[key]={'workflowSha256':digest(git(f.mirror,'show',repair.PREVIOUS+':.github/workflows/'+name))}
    profile={'environment':'staging','workRoot':str(worker),'backupRoot':str(f.root/'backups'),
             'baseImage':repair.BASELINE}
    state={'pilotGeneration':repair.GENERATION,'approvedImage':repair.BASELINE,'enabled':True,
           'bootstrapVerified':True,'recoveryRequired':False,'usedTokens':{'fixture':123}}
    original={'entry':b'committed rc10 entry','policy':repair.encode(policy),
              'profile':repair.encode(profile),'state':repair.encode(state)}
    ancestor=put(control/'pilot-rc10-fixture-ancestor.json',repair.encode({'phase':'COMMITTED'}))
    prior=put(control/repair.ANCESTOR,repair.encode({'source':repair.PREVIOUS,'phase':'COMMITTED',
        'ancestorSha256':{ancestor.name:digest(ancestor.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry'])
    put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600)
    put(f.state,original['state'],uid,0o600)
    history={p:p.read_bytes() for p in (ancestor,prior,collector,retained,f.profile,f.state)}
    before={p:p.read_bytes() for p in (f.entry,f.policy)}
    monkeypatch.setattr(repair,'ROOT',f.root)
    monkeypatch.setattr(repair,'CONTROL',control)
    monkeypatch.setattr(repair,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    mode=[boundary]
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc10-repair-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['candidate']==repair.CANDIDATE and packet['receipt']==repair.RECEIPT
            assert packet['policy']=={**policy,'controllerCommit':f.source}
            assert packet['profile']=={**profile,'pilotGeneration':repair.GENERATION}
            assert '--property=ProtectSystem=strict' in command
            assert 'rehearse_restored_tenants(b,candidate' in command[-2]
            if mode[0]=='state-changed':
                put(f.state,repair.encode({**state,'usedTokens':{'changed':456}}),uid,0o600)
            proof=repair.expected_proof() if mode[0]!='bad-proof' else {'state':'FAIL'}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/repair.MARKER
    if boundary in ('bad-proof','state-changed'):
        with pytest.raises(ValueError,match='REPAIR_PREFLIGHT_REJECTED|STATE_CHANGED'):
            repair.enroll(f.source,repair.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        put(f.state,original['state'],uid,0o600)
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            repair.enroll(f.source,repair.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=repair.enroll(f.source,repair.APPROVAL)
    assert result['state']=='RC10_CONTROLLER_REPAIR_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())=={**policy,'controllerCommit':f.source}
    assert all(p.read_bytes()==body for p,body in history.items())
    assert not (worker/repair.JOURNAL).exists()
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in repair.MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',repair.PREVIOUS+':tools/staging_automation/'+name)
    assert repair.enroll(f.source,repair.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED','bad-proof','state-changed'])
def test_rc10_receipt_repair_preserves_prior_transitions_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc10_receipt_repair as repair
    import pwd
    f=active_upgrade_installed
    # Historical installer must be exercised with its exact reviewed repair,
    # not the unrelated next generation's checkout HEAD.
    source='dae0f2d5c0e5167610f85c3d7e0d83bc72d81d13'
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc10_receipt_repair.py')==Path(repair.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent==worker else 0,gid)
                parent.chmod(0o750)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/repair.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in repair.MODULES:
            put(old/prefix/name,git(f.mirror,'show',repair.PREVIOUS+':tools/staging_automation/'+name))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    retained=put(old/'pilot-source/tools/staging_tenant_rehearsal.py',b'unchanged rehearsal')
    git(f.mirror,'update-ref','refs/heads/main',repair.PREVIOUS)
    policy={'controllerCommit':repair.PREVIOUS,'legacyWorkerCommit':previous.WORKER,
            'tenantPilotGeneration':generation.RC10_GENERATION,
            'tenantAcceptance':{'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}}}
    for name,key in (('staging-rc10-pilot-prepare.yml','tenantPilotActivation'),
                     ('staging-rc10-pilot-cutover.yml','tenantPilotCutover')):
        policy[key]={'workflowSha256':digest(git(f.mirror,'show',repair.PREVIOUS+':.github/workflows/'+name))}
    profile={'environment':'staging','workRoot':str(worker),'backupRoot':str(f.root/'backups'),
             'baseImage':repair.BASELINE}
    state={'pilotGeneration':repair.GENERATION,'approvedImage':repair.BASELINE,'enabled':True,
           'bootstrapVerified':True,'recoveryRequired':False,'usedTokens':{'fixture':123}}
    original={'entry':b'committed rc10 entry','policy':repair.encode(policy),
              'profile':repair.encode(profile),'state':repair.encode(state)}
    ancestor=put(control/'pilot-rc10-fixture-ancestor.json',repair.encode({'phase':'COMMITTED'}))
    enrollment_policy={**policy,'controllerCommit':'da5e0bce774edd6b992050520b9633cf365ef82e'}
    enrollment_original={**original,'policy':repair.encode(enrollment_policy)}
    enrollment=put(control/repair.ENROLLMENT,repair.encode({'phase':'COMMITTED',
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in enrollment_original.items()]}}))
    prior=put(control/repair.ANCESTOR,repair.encode({'source':repair.PREVIOUS,'phase':'COMMITTED',
        'ancestorSha256':{ancestor.name:digest(ancestor.read_bytes()),
                          enrollment.name:digest(enrollment.read_bytes())},
        'entryAfter':original['entry'].hex(),'policyAfter':original['policy'].hex()}))
    put(f.entry,original['entry'])
    put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600)
    put(f.state,original['state'],uid,0o600)
    history={p:p.read_bytes() for p in (ancestor,enrollment,prior,collector,retained,f.profile,f.state)}
    before={p:p.read_bytes() for p in (f.entry,f.policy)}
    monkeypatch.setattr(repair,'ROOT',f.root)
    monkeypatch.setattr(repair,'CONTROL',control)
    monkeypatch.setattr(repair,'REPOSITORY',f.mirror.as_uri())
    native_run=subprocess.run
    mode=[boundary]
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc10-receipt-repair-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['candidate']==repair.CANDIDATE and packet['receipt']==repair.RECEIPT
            assert packet['policy']=={**policy,'controllerCommit':source}
            assert packet['profile']=={**profile,'pilotGeneration':repair.GENERATION}
            assert '--property=ProtectSystem=strict' in command
            assert 'rehearse_restored_tenants(b,candidate' in command[-2]
            assert "'tenantRestores':tuple(manifest['tenants'])" in command[-2]
            if mode[0]=='state-changed':
                put(f.state,repair.encode({**state,'usedTokens':{'changed':456}}),uid,0o600)
            proof=repair.expected_proof() if mode[0]!='bad-proof' else {'state':'FAIL'}
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/repair.MARKER
    if f.source != source:
        with pytest.raises(ValueError,match='SOURCE_SCOPE_REJECTED'):
            repair.enroll(f.source,repair.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
    if boundary in ('bad-proof','state-changed'):
        with pytest.raises(ValueError,match='REPAIR_PREFLIGHT_REJECTED|STATE_CHANGED'):
            repair.enroll(source,repair.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        put(f.state,original['state'],uid,0o600)
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            repair.enroll(source,repair.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=repair.enroll(source,repair.APPROVAL)
    assert result['state']=='RC10_RECEIPT_REPAIR_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())=={**policy,'controllerCommit':source}
    assert all(p.read_bytes()==body for p,body in history.items())
    assert not (worker/repair.JOURNAL).exists()
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in repair.MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',repair.PREVIOUS+':tools/staging_automation/'+name)
    assert repair.enroll(source,repair.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc11_enrollment_preserves_rc10_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc11 as installer
    from test_staging_pilot_generation import rc11_documents
    from test_staging_shallow_packages import package_proof
    import pwd
    from unittest.mock import Mock
    f=active_upgrade_installed
    source='492353e365e439677adf0c638434405e24b4d6d3'
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc11.py')==Path(installer.__file__).read_bytes()
    git(f.mirror,'update-ref','refs/heads/main',source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc11_documents()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'settings/event-manager.release.json'),
        sdkReleaseFile=str(control/'settings/sdk.release.json'),
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),b'old event descriptor',uid,0o600)
    old_sdk=put(Path(profile['sdkReleaseFile']),b'old sdk descriptor',uid,0o600)
    journalfile=put(worker/installer.RC10_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc10 receipt repair entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    older_policy={**policy,'controllerCommit':'da5e0bce774edd6b992050520b9633cf365ef82e'}
    enrollment_original={**original,'policy':installer.encode(older_policy)}
    historical=put(control/installer.RC10_ENROLLMENT,installer.encode({'phase':'COMMITTED',
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in enrollment_original.items()]}}))
    receipt=put(control/installer.RC10_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'entryAfter':original['entry'].hex(),'policyAfter':original['policy'].hex()}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    intake=Mock()
    monkeypatch.setattr(installer,'install_public_inputs',intake)
    native_run=subprocess.run
    mode=[boundary]
    package=package_proof()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc11-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC11_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(control/'rc11-releases/event-manager.release.json')
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc11-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC10_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC11_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.4','fallbackVersion':'0.1.4',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC11_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC11_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC11_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc12_enrollment_preserves_rc11_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc12 as installer
    from test_staging_pilot_generation import rc12_documents
    from test_staging_rc12_packages import prepared as package_proof
    import pwd
    from unittest.mock import Mock
    f=active_upgrade_installed
    # Exercise the historical immutable RC12 installer against its own source,
    # not later controller revisions outside its intentionally narrow allowlist.
    f.source='4e6d67101fbc767bded0feef04ea2d41d66ccef6'
    assert git(f.mirror,'show',f.source+':tools/enroll_staging_rc12.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc12_documents()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC11_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc11 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc11-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC11_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'releaseSha256':{'skillRelease':digest(old_release.read_bytes()),'sdkRelease':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    intake=Mock()
    monkeypatch.setattr(installer,'install_public_inputs',intake)
    native_run=subprocess.run
    mode=[boundary]
    package=package_proof()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc12-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC12_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc12-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC11_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC12_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.4','fallbackVersion':'0.1.4',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC12_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC12_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC12_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc13_enrollment_preserves_rc12_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc13 as installer
    from test_staging_pilot_generation import rc13_documents
    from test_staging_rc13_packages import prepared as package_proof
    import pwd
    from unittest.mock import Mock
    f=active_upgrade_installed
    # Exercise the historical installer only against its exact reviewed source.
    f.source='384aaec6f6b93ade40cde7a078ffd5c0e1024eb9'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc12_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=rc13_documents()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC12_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc12 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc12-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC12_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    intake=Mock()
    monkeypatch.setattr(installer,'install_public_inputs',intake)
    native_run=subprocess.run
    mode=[boundary]
    package=package_proof()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc13-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC13_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc13-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC12_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC13_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.4','fallbackVersion':'0.1.4',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC13_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC13_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC13_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc14_enrollment_preserves_rc13_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc14 as installer
    from test_staging_rc14_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    f.source='96e8080548fd5fce2c85676005baedc901b47e9c'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc13_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC13_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc13 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc13-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC13_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc14-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC14_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc14-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC13_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC14_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.4',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC14_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC14_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC14_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc15_enrollment_preserves_rc14_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc15 as installer
    from test_staging_rc15_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact installed RC15 installer, not the later RC16 scope.
    f.source='42d315f54816bdfed93d76516f2f93d16f3b1572'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC14_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc14 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc14-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC14_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc15-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC15_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc15-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC14_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC15_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC15_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC15_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC15_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc16_enrollment_preserves_rc15_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc16 as installer
    from test_staging_rc16_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact installed RC16 controller, not the RC17 scope.
    f.source='bb118197923d2fff05520ef3b7c1ef1e49101f33'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC15_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc15 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc15-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC15_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc16-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC16_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc16-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC15_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC16_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC16_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC16_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC16_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc17_enrollment_preserves_rc16_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc17 as installer
    from test_staging_rc17_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact installed RC17 controller, not the RC18 scope.
    f.source='4b87b9e331d5b53a32012a518974b55452cdcb7b'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc16_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC16_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc16 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc16-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC16_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc17-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC17_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc17-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC16_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC17_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC17_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC17_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC17_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc18_enrollment_preserves_rc17_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc18 as installer
    from test_staging_rc18_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact accepted RC18 controller source for the historical fixture.
    f.source='2900173c86ea5201ec2f9940d26a5307d30fd5a8'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc17_packages.py','rc16_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC17_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc17 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc17-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC17_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc18-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC18_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc18-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC17_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC18_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC18_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC18_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC18_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc19_enrollment_preserves_rc18_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc19 as installer
    from test_staging_rc19_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact accepted RC19 controller, never the RC20 successor.
    f.source='ab9695536cca85615940cc0d7001fc2f1b5572d4'
    git(f.mirror,'update-ref','refs/heads/main',f.source)
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc18_packages.py','rc17_packages.py','rc16_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC18_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc18 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc18-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC18_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc19-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC19_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc19-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC18_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC19_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.5','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(f.source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(f.source,installer.APPROVAL)
    assert result['state']=='RC19_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC19_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC19_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/f.source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',f.source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(f.source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc20_enrollment_preserves_rc19_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc20 as installer
    from test_staging_rc20_enrollment import terminal, prepared_pair
    import pwd
    f=active_upgrade_installed
    # Replay the exact accepted RC20 controller, not a successor checkout.
    # The fixture finalizer restores the original main ref.
    source='4576e333283f77b8e14c151f902c561edaec3e42'
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc20.py') == Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc19_packages.py','rc18_packages.py','rc17_packages.py','rc16_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC19_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc19 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc19-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC19_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc20-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC20_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc20-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC19_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC20_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.6','fallbackVersion':'0.1.5',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC20_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC20_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC20_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED','bad-proof','capacity'])
def test_rc21_enrollment_preserves_rc20_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc21 as installer
    from test_staging_rc21_transition import terminal
    from test_staging_rc21_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source='ff1c38d82564c946d22d6af2107b737459c0a85a'
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc21.py') == Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    def put(path,body,owner=0,mode=0o640):
        path.parent.mkdir(parents=True,exist_ok=True)
        for parent in path.parents:
            if parent in (f.root,control,f.root.parent):
                break
            if parent.is_dir():
                os.chown(parent,uid if parent in (worker,control/'settings') else 0,gid)
                parent.chmod(0o750 if parent!=control/'settings' else 0o700)
        path.write_bytes(body);os.chown(path,owner,gid);path.chmod(mode)
        return path
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    old.mkdir(parents=True);os.chown(old,0,gid);old.chmod(0o750)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | {'shallow_packages.py','rc20_packages.py','rc19_packages.py','rc18_packages.py','rc17_packages.py','rc16_packages.py','rc15_packages.py','rc14_packages.py','rc10_packages.py'}:
            put(old/prefix/name,git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name))
    # Pure generation module imports the existing policy guard. Copy it
    # unchanged, as the real installed controller does.
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        put(old/prefix/'policy.py',git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/policy.py'))
    collector=put(old/'pilot-source/services/tenant_acceptance.py',b'unchanged collector')
    policy,profile,state,journal=terminal()
    policy.update(controllerCommit=installer.PREVIOUS,legacyWorkerCommit=previous.WORKER,
        tenantAcceptance={'sourceSha256':{'services/tenant_acceptance.py':digest(collector.read_bytes())}})
    profile.update(environment='staging',configurationRoot=str(control),workRoot=str(worker),
        backupRoot=str(f.root/'backups'),artifactRoot=str(f.root/'artifacts'),
        releaseFile=str(control/'rc11-releases/event-manager.release.json'),
        sdkReleaseFile=str(control/'rc11-releases/sdk.release.json'),
        sdkVersion='0.3.2', sdkSha256=generation.RC11_SDK_RELEASE['sha256'],
        sdkWheel='gamerhq_skill_sdk-0.3.2-py3-none-any.whl',
        approvedCapabilities={'event-manager':list(generation.RC11_SKILL_RELEASE['capabilities'])},
        trustedRepositories=[generation.RC11_SDK_RELEASE['repository'],generation.RC11_SKILL_RELEASE['repository']])
    old_release=put(Path(profile['releaseFile']),generation.encode(generation.RC11_SKILL_RELEASE))
    old_sdk=put(Path(profile['sdkReleaseFile']),generation.encode(generation.RC11_SDK_RELEASE))
    journalfile=put(worker/installer.RC20_JOURNAL,installer.encode(journal),uid,0o600)
    original={'entry':b'committed rc20 entry','policy':installer.encode(policy),
        'profile':installer.encode(profile),'state':installer.encode(state)}
    historical=put(control/'pilot-rc20-fixture-ancestor.json',installer.encode({'phase':'COMMITTED'}))
    receipt=put(control/installer.RC20_MARKER,installer.encode({'source':installer.PREVIOUS,
        'phase':'COMMITTED','ancestorSha256':{historical.name:digest(historical.read_bytes())},
        'previousReleaseSha256':{'releaseFile':digest(old_release.read_bytes()),'sdkReleaseFile':digest(old_sdk.read_bytes())},
        'plan':{'files':[{'name':name,'after':raw.hex()} for name,raw in original.items()]}}))
    put(f.entry,original['entry']);put(f.policy,original['policy'])
    put(f.profile,original['profile'],uid,0o600);put(f.state,original['state'],uid,0o600)
    retained={p:p.read_bytes() for p in (historical,receipt,journalfile,old_release,old_sdk,collector)}
    before={p:p.read_bytes() for p in (f.entry,f.policy,f.profile,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    # Public bytes and isolated runtime are checked in their own actual-import
    # workflow; this fixture tests the transaction with real Git and file IO.
    native_run=subprocess.run
    mode=[boundary]
    package=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc21-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['oldProfile']['releaseFile']==str(old_release)
            assert packet['oldProfile']['sdkReleaseFile']==str(old_sdk)
            assert packet['profile']['pilotGeneration']==generation.RC21_GENERATION['id']
            assert packet['profile']['sdkVersion']=='0.3.2'
            assert packet['profile']['releaseFile']==str(old_release)
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc21-probe>','exec')
            assert 'rehearse_restored_tenants(b,staged' in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC20_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity','packageQualification':package['packageQualification'],
                'restoreStartupRehearsal':{'state':'DUAL_TENANT_SKILL_RESTORE_PASS',
                    'candidateImage':package['candidateImage'],'fallbackImage':generation.RC21_BASELINE_IMAGE,
                    'backupReceiptSha256':state['tenantPilotActivationPrepared']['preview']['backupReceiptSha256'],
                    'tenantCount':2,'candidateVersion':'0.1.7','fallbackVersion':'0.1.6',
                    'gatewayStarted':False,'schedulerStarted':False}}
            if mode[0]=='bad-proof':
                proof['restoreStartupRehearsal']['fallbackVersion']='0.1.2'
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return native_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/installer.MARKER
    if boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC21_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert not (worker/installer.RC21_JOURNAL).exists()
    assert json.loads(f.profile.read_bytes())['sdkVersion']=='0.3.2'
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC21_BASELINE_IMAGE
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
        for name in installer.MODULES:
            assert (old/prefix/name).read_bytes()==git(f.mirror,'show',installer.PREVIOUS+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['packageQualification']['candidateLayers']==21
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED','bad-proof','state-tampered'])
def test_rc21_prepare_repair_preserves_enrollment_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc21_prepare_repair as repair
    f=active_upgrade_installed
    source='5be06fad5730986edf52849339cd50af49bddf19'
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc21_prepare_repair.py')==Path(repair.__file__).read_bytes()
    test_rc21_enrollment_preserves_rc20_and_resumes(f,monkeypatch,None)
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/repair.PREVIOUS
    old_policy=json.loads(f.policy.read_bytes())
    # Simulate consumed prepare token; historical enrollment state is immutable.
    state=json.loads(f.state.read_bytes())
    state['usedTokens']={'failed-prepare-token':9999999999}
    f.state.write_bytes(repair.encode(state))
    retained={p:p.read_bytes() for p in (f.state,f.profile,control/repair.ENROLLMENT,
                  worker/'tenant-pilot-cutover-rc20-v19.json')}
    old_entry=f.entry.read_bytes()
    old_policy_raw=f.policy.read_bytes()
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    monkeypatch.setattr(repair,'ROOT',f.root)
    monkeypatch.setattr(repair,'CONTROL',control)
    monkeypatch.setattr(repair,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc21-prepare-repair-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['policy']=={**old_policy,'controllerCommit':source}
            assert packet['candidate']==repair.CANDIDATE
            assert packet['profile']['pilotGeneration']==repair.GENERATION
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc21-prepare-repair>','exec')
            assert 'verify_candidate_ci(q,q[\'tenantPilotActivation\'])' in code
            assert 'pair=verify_pair(b)' in code
            proof=repair.expected_proof()
            if mode[0]=='bad-proof':
                proof['ciRuns']=['48636793624']
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/repair.MARKER
    if boundary=='state-tampered':
        f.state.write_bytes(repair.encode({**state,'recoveryRequired':True}))
        with pytest.raises(ValueError,match='REPAIR_STATE_REJECTED'):
            repair.enroll(source,repair.APPROVAL)
        assert not marker.exists() and f.entry.read_bytes()==old_entry and f.policy.read_bytes()==old_policy_raw
        f.state.write_bytes(retained[f.state])
    elif boundary=='bad-proof':
        with pytest.raises(ValueError,match='REPAIR_PREFLIGHT_REJECTED'):
            repair.enroll(source,repair.APPROVAL)
        assert not marker.exists() and f.entry.read_bytes()==old_entry and f.policy.read_bytes()==old_policy_raw
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            repair.enroll(source,repair.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=repair.enroll(source,repair.APPROVAL)
    assert result['state']=='RC21_PREPARE_REPAIR_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())=={**old_policy,'controllerCommit':source}
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    target=f.root/'automation-controller/revisions'/source
    for name,body in old_modules.items():
        expected=(git(f.mirror,'show',source+':tools/staging_automation/pilot_activation.py')
                  if name.as_posix() in ('staging_automation/pilot_activation.py','pilot-source/tools/staging_automation/pilot_activation.py') else body)
        assert (target/name).read_bytes()==expected
    assert not (worker/repair.JOURNAL).exists()
    assert repair.enroll(source,repair.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','policy','COMMITTED','bad-proof','state-tampered'])
def test_rc21_prepare_diagnostics_preserves_repair_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc21_prepare_diagnostics as diag
    f=active_upgrade_installed
    source='a79fb245d4104e25d58bd56a910ad4903c1c48fd'
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc21_prepare_diagnostics.py')==Path(diag.__file__).read_bytes()
    test_rc21_prepare_repair_preserves_enrollment_and_resumes(f,monkeypatch,None)
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/diag.PREVIOUS
    old_policy=json.loads(f.policy.read_bytes())
    state=json.loads(f.state.read_bytes())
    state['usedTokens']['second-failed-token']=9999999999
    f.state.write_bytes(diag.encode(state))
    retained={p:p.read_bytes() for p in (f.state,f.profile,control/diag.ENROLLMENT,
                  control/diag.ANCESTOR,worker/'tenant-pilot-cutover-rc20-v19.json')}
    old_entry=f.entry.read_bytes()
    old_policy_raw=f.policy.read_bytes()
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    monkeypatch.setattr(diag,'ROOT',f.root)
    monkeypatch.setattr(diag,'CONTROL',control)
    monkeypatch.setattr(diag,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc21-prepare-diagnostics-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['policy']=={**old_policy,'controllerCommit':source}
            assert packet['candidate']==diag.CANDIDATE
            assert packet['profile']['pilotGeneration']==diag.GENERATION
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc21-prepare-diagnostics>','exec')
            assert 'prepare_failure_evidence(error)' in code
            assert 'pair=verify_pair(b)' in code
            proof=diag.expected_proof()
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    def interrupt(phase):
        if phase==boundary:raise PowerLoss()
    marker=control/diag.MARKER
    if boundary=='state-tampered':
        f.state.write_bytes(diag.encode({**state,'recoveryRequired':True}))
        with pytest.raises(ValueError,match='REPAIR_STATE_REJECTED'):
            diag.enroll(source,diag.APPROVAL)
        assert not marker.exists() and f.entry.read_bytes()==old_entry and f.policy.read_bytes()==old_policy_raw
        f.state.write_bytes(retained[f.state])
    elif boundary=='bad-proof':
        with pytest.raises(ValueError,match='REPAIR_PREFLIGHT_REJECTED'):
            diag.enroll(source,diag.APPROVAL)
        assert not marker.exists() and f.entry.read_bytes()==old_entry and f.policy.read_bytes()==old_policy_raw
        mode[0]=None
    elif boundary:
        with pytest.raises(PowerLoss):
            diag.enroll(source,diag.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=diag.enroll(source,diag.APPROVAL)
    assert result['state']=='RC21_PREPARE_DIAGNOSTICS_ENROLLED'
    assert result['activationAuthorized'] is False
    assert json.loads(f.policy.read_bytes())=={**old_policy,'controllerCommit':source}
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    target=f.root/'automation-controller/revisions'/source
    for name,body in old_modules.items():
        expected=(git(f.mirror,'show',source+':tools/staging_automation/bridge.py')
                  if name.as_posix() in ('staging_automation/bridge.py','pilot-source/tools/staging_automation/bridge.py') else body)
        assert (target/name).read_bytes()==expected
    assert not (worker/diag.JOURNAL).exists()
    assert diag.enroll(source,diag.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc22_enrollment_preserves_rc21_repairs_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc22 as installer
    from test_staging_rc22_transition import terminal
    from test_staging_rc22_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source='ee113bdd57e29669368955bea2e30154b1af2102'
    test_rc21_prepare_diagnostics_preserves_repair_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc22.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC21_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC21_MARKER,control/installer.RC21_REPAIR_MARKER,
               control/installer.RC21_DIAGNOSTICS_MARKER)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc22-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC22_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC21_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc22-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC21_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[1].write_bytes(retained[ancestors[1]]+b' ')
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[1].write_bytes(retained[ancestors[1]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC22_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC22_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC22_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc23_enrollment_preserves_rc22_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc23 as installer
    from test_staging_rc23_transition import terminal
    from test_staging_rc23_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source='09e3604bf6b0efd89258880325d9a65f96111c07'
    test_rc22_enrollment_preserves_rc21_repairs_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc23.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC22_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC22_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc23-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC23_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC22_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc23-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC22_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC23_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC23_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC23_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc24_enrollment_preserves_rc23_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc24 as installer
    from test_staging_rc24_transition import terminal
    from test_staging_rc24_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # A successor branch is intentionally outside the historical RC24 installer's scope.
    source='a8a1f8294ee6f2a42e232a27379726b451250171'
    test_rc23_enrollment_preserves_rc22_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc24.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC23_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC23_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc24-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC24_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC23_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc24-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC23_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary is None and f.source != source:
        git(f.mirror,'update-ref','refs/heads/main',f.source)
        with pytest.raises(ValueError,match='SOURCE_SCOPE_REJECTED'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        git(f.mirror,'update-ref','refs/heads/main',source)
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC24_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC24_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC24_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc25_enrollment_preserves_rc24_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc25 as installer
    from test_staging_rc25_transition import terminal
    from test_staging_rc25_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # A successor branch is outside the historical installer's scope.
    source='615adef6c69384e7d76f7502f03fe7d3e1453a99'
    test_rc24_enrollment_preserves_rc23_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc25.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC24_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC24_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc25-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC25_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC24_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc25-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC24_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary is None and f.source != source:
        git(f.mirror,'update-ref','refs/heads/main',f.source)
        with pytest.raises(ValueError,match='SOURCE_SCOPE_REJECTED'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        git(f.mirror,'update-ref','refs/heads/main',source)
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC25_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC25_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC25_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc26_enrollment_preserves_rc25_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc26 as installer
    from test_staging_rc26_transition import terminal
    from test_staging_rc26_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source='f2b35d9e41660c13664530aea60b348aa1f7b392'
    test_rc25_enrollment_preserves_rc24_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc26.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC25_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC25_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc26-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC26_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC25_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc26-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC25_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary is None and f.source != source:
        git(f.mirror,'update-ref','refs/heads/main',f.source)
        with pytest.raises(ValueError,match='SOURCE_SCOPE_REJECTED'):
            installer.enroll(f.source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        git(f.mirror,'update-ref','refs/heads/main',source)
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC26_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC26_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC26_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc27_enrollment_preserves_rc26_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc27 as installer
    from test_staging_rc27_transition import terminal
    from test_staging_rc27_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source='5ff613742df9c6e73218aef71caf5c4e493062b0'
    test_rc26_enrollment_preserves_rc25_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc27.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC26_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC26_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc27-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC27_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC26_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc27-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC26_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC27_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC27_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC27_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc28_enrollment_preserves_rc27_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc28 as installer
    from test_staging_rc28_transition import terminal
    from test_staging_rc28_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # Exercise the immutable installed RC28 source, not a successor checkout.
    source='883b32d1bb9f123961584ea047d6bfb2f748fcba'
    test_rc27_enrollment_preserves_rc26_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc28.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC27_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC27_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc28-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC28_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC27_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc28-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC27_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC28_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC28_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC28_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc29_enrollment_preserves_rc28_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc29 as installer
    from test_staging_rc29_transition import terminal
    from test_staging_rc29_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # Historical installer must see its exact reviewed tree, not the next generation.
    source='1b8cb41972498d3865c46477a5b31a9552a978d9'
    test_rc28_enrollment_preserves_rc27_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc29.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC28_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC28_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc29-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC29_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC28_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc29-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC28_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC29_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC29_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC29_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc31_enrollment_preserves_rc29_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc31 as installer
    from test_staging_rc31_transition import terminal
    from test_staging_rc31_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # Reuse the immutable installed RC31 controller for successor tests.
    source='15f35f844441d2f23b4524d9e05323749135f08d'
    test_rc29_enrollment_preserves_rc28_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc31.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC29_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC29_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc31-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC31_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC29_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc31-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC29_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC31_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC31_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC31_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc32_enrollment_preserves_rc31_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc32 as installer
    from test_staging_rc32_transition import terminal
    from test_staging_rc32_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    # Reuse the immutable installed RC32 controller for successor tests.
    source='903c92b3cba6c85b17be76a43fe0eb6fddb812d8'
    test_rc31_enrollment_preserves_rc29_and_resumes(f,monkeypatch,None)
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc32.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC31_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC31_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc32-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC32_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC31_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc32-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC31_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC32_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC32_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC32_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True


@pytest.mark.parametrize('boundary',[None,'PREPARED','entry','profile','state','policy','COMMITTED',
                                     'bad-proof','capacity','ancestor-tampered'])
def test_rc33_enrollment_preserves_rc32_and_resumes(active_upgrade_installed,monkeypatch,boundary):
    from tools import enroll_staging_rc33 as installer
    from test_staging_rc33_transition import terminal
    from test_staging_rc33_enrollment import prepared_pair
    import pwd
    f=active_upgrade_installed
    source=f.source
    f.source=installer.PREVIOUS
    try:
        test_rc32_enrollment_preserves_rc31_and_resumes(f,monkeypatch,None)
    finally:
        f.source=source
    git(f.mirror,'update-ref','refs/heads/main',source)
    assert git(f.mirror,'show',source+':tools/enroll_staging_rc33.py')==Path(installer.__file__).read_bytes()
    account=pwd.getpwnam('gamerhq-staging-bridge')
    uid,gid=account.pw_uid,account.pw_gid
    control=f.marker.parent
    worker=f.root/'worker'
    old=f.root/'automation-controller/revisions'/installer.PREVIOUS
    _,_,terminal_state,journal=terminal()
    state=json.loads(f.state.read_bytes())
    state.update(approvedImage=terminal_state['approvedImage'],
                 tenantPilotActivationPrepared=terminal_state['tenantPilotActivationPrepared'])
    f.state.write_bytes(installer.encode(state))
    journalfile=worker/installer.RC32_JOURNAL
    journalfile.write_bytes(installer.encode(journal))
    os.chown(journalfile,uid,gid);journalfile.chmod(0o600)
    ancestors=(control/installer.RC32_MARKER,)
    history=json.loads(ancestors[-1].read_bytes())['ancestorSha256']
    retained={p:p.read_bytes() for p in (journalfile,*ancestors,*(control/name for name in history))}
    old_modules={p.relative_to(old):p.read_bytes() for p in old.rglob('*') if p.is_file()}
    before={p:p.read_bytes() for p in (f.entry,f.profile,f.policy,f.state)}
    monkeypatch.setattr(installer,'ROOT',f.root)
    monkeypatch.setattr(installer,'CONTROL',control)
    monkeypatch.setattr(installer,'REPOSITORY',f.mirror.as_uri())
    original_run=subprocess.run
    mode=[boundary]
    pair=prepared_pair()
    def run(command,*args,**kwargs):
        if command[0]=='/usr/sbin/runuser' and any('rc33-enrollment-' in part for part in command):
            packet=json.loads(kwargs['input'])
            assert packet['profile']['pilotGeneration']==generation.RC33_GENERATION['id']
            assert packet['oldPolicy']['controllerCommit']==installer.PREVIOUS
            assert packet['oldProfile']['pilotGeneration']==generation.RC32_GENERATION['id']
            assert packet['journal']==journal
            assert '--property=ProtectSystem=strict' in command
            code=command[-2]
            compile(code,'<rc33-probe>','exec')
            assert "verify_candidate_ci(q,q['tenantPilotActivation'])" in code
            assert 'tx.verify_checkpoint(record,recovery=True)' in code
            assert 'prepare_failure_evidence(error)' in code
            proof={'state':'ACTIVE_PILOT_VERIFIED','admissionPreserved':True,
                'hostCommit':generation.RC32_PIN['commit'],'checkpointVerified':True,
                'backupCount':16 if mode[0]!='capacity' else 18,
                'capacityReady':mode[0]!='capacity',
                'ciRuns':pair['ciRuns'],'diagnosticContractVerified':True,
                'packageQualification':pair['packageQualification'],
                'restoreStartupRehearsal':pair['restoreStartupRehearsal']}
            if mode[0]=='bad-proof':
                proof['diagnosticContractVerified']=False
            return subprocess.CompletedProcess(command,0,json.dumps(proof),'')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    marker=control/installer.MARKER
    if boundary=='ancestor-tampered':
        ancestors[0].write_bytes(installer.encode({**json.loads(retained[ancestors[0]]),'source':'0'*40}))
        with pytest.raises(ValueError,match='ANCESTOR_CHANGED'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        ancestors[0].write_bytes(retained[ancestors[0]])
    elif boundary in ('bad-proof','capacity'):
        with pytest.raises(ValueError,match='OFFLINE_PROBE_FAILED|DISK_BUDGET_REQUIRES_OWNER'):
            installer.enroll(source,installer.APPROVAL)
        assert not marker.exists() and all(p.read_bytes()==body for p,body in before.items())
        mode[0]=None
    elif boundary:
        def interrupt(phase):
            if phase==boundary:raise PowerLoss()
        with pytest.raises(PowerLoss):
            installer.enroll(source,installer.APPROVAL,checkpoint=interrupt)
        assert json.loads(marker.read_bytes())['phase']==('COMMITTED' if boundary=='COMMITTED' else 'PREPARED')
    result=installer.enroll(source,installer.APPROVAL)
    assert result['state']=='RC33_ACTIVE_GENERATION_ENROLLED'
    assert result['activationAuthorized'] is False
    assert all(p.read_bytes()==body for p,body in retained.items())
    assert all((old/p).read_bytes()==body for p,body in old_modules.items())
    assert not (worker/installer.RC33_JOURNAL).exists()
    assert json.loads(f.state.read_bytes())['approvedImage']==generation.RC33_BASELINE_IMAGE
    assert json.loads(f.state.read_bytes())['usedTokens']==state['usedTokens']
    assert json.loads(f.profile.read_bytes())['releaseFile']==json.loads(before[f.profile])['releaseFile']
    target=f.root/'automation-controller/revisions'/source
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in installer.MODULES | installer.ADDED_MODULES:
            assert (target/prefix/name).read_bytes()==git(f.mirror,'show',source+':tools/staging_automation/'+name)
    assert json.loads(marker.read_bytes())['qualification']['diagnosticContractVerified'] is True
    assert installer.enroll(source,installer.APPROVAL)['alreadyEnrolled'] is True
