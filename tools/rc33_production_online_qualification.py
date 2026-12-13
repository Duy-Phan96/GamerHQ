"""Owner-local RC33 online Production qualification; no Gateway, restart, source or live DB writes.
Adapted RC33 isolated restore probe and existing production preflight. Private evidence only.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import sqlite3
import stat
import subprocess
import tempfile

ROOT = Path('/opt/gamerhq')
APP = ROOT / 'app'
OLD = 'sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81'
NEW = 'sha256:3631517490007141a87da56a1d7fa9521952c3f33bb157178244b6b646d78424'
OLD_MAIN = 'cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce'
NEW_SOURCE = 'de5ad4f6be004494e6b20d4da11b18260c8c9613'
PROBE = "import json,sys,traceback\nsource=\"\\nimport asyncio, json, os, shutil, sys, tempfile\\nfrom pathlib import Path\\nfrom types import SimpleNamespace\\nsys.path.insert(0, '/app')\\nfrom database import db\\nfrom database.tenants import GuildTenantStore\\nfrom hosts.gamerhq.skill_runtime import GamerHQSkillRuntime\\nfrom hosts.gamerhq.skill_packages import load_external_skill_packages\\nimport sqlite3\\nfrom contextlib import closing\\nfrom tools.staging_automation.policy import Denied\\ndef retained_state(path, guild, *, require_event_manager=True):\\n    \\\"\\\"\\\"Private comparison only; return no participant/configuration values publicly.\\\"\\\"\\\"\\n    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:\\n        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:\\n            raise Denied('RECOVERY_REQUIRES_OWNER')\\n        authority = conn.execute(\\\"SELECT * FROM skill_domain_authority WHERE guild_id=? AND domain='event-manager'\\\", (guild,)).fetchall()\\n        installed = conn.execute(\\\"SELECT installed,configured,enabled,version FROM skill_guild_state WHERE guild_id=? AND skill_id='event-manager'\\\", (guild,)).fetchone()\\n        if require_event_manager and (len(authority) != 1 or authority[0][2] != 'event-manager' or not installed or installed[0] != 1):\\n            raise Denied('RECOVERY_REQUIRES_OWNER')\\n        # The persisted version belongs to the guild lifecycle row. Retain it\\n        # verbatim; the approved package version is verified against the Host API.\\n        rows = {}\\n        for key, raw in conn.execute(\\\"SELECT storage_key,value_json FROM skill_storage WHERE guild_id=? AND skill_id='event-manager'\\\", (guild,)):\\n            value = json.loads(raw)\\n            if key.startswith('event.v2:'):\\n                value = {k: v for k, v in value.items() if k != 'revision'}\\n            elif key.startswith('occurrence.v2:'):\\n                # Status/revision can naturally advance at startup; preserve\\n                # all membership, attendance, configuration and identity fields.\\n                value = {k: v for k, v in value.items() if k not in ('revision', 'status', 'voice')}\\n            rows[key] = value\\n        mappings = {}\\n        for key, kind, raw in conn.execute(\\\"SELECT resource_key,kind,state_json FROM skill_managed_resources \\\"\\n                \\\"WHERE guild_id=? AND skill_id='event-manager'\\\", (guild,)):\\n            value = json.loads(raw)\\n            mappings[key] = {'kind': kind, **{field: value[field] for field in ('channelId', 'messageId', 'marker')\\n                                              if value.get(field) is not None}}\\n        settings = dict(conn.execute(\\n            \\\"SELECT key,value FROM settings WHERE key GLOB 'managed_channel:*' \\\"\\n            \\\"OR key GLOB 'managed_category:*' OR key GLOB 'skill_resources:*'\\\"))\\n        roles = set(conn.execute(\\\"SELECT * FROM managed_roles\\\"))\\n        games = set(conn.execute(\\\"SELECT id,role_id,channel_id,chat_channel_id,memes_channel_id,\\\"\\n                                 \\\"clips_channel_id,lfg_channel_id,create_voice_channel_id FROM games\\\"))\\n        return {'authority': authority, 'installed': installed, 'rows': rows, 'mappings': mappings,\\n                'settings': settings, 'roles': roles, 'games': games}\\n\\n\\ndef require_retained(before, after):\\n    if (before['authority'] != after['authority'] or before['installed'] != after['installed']\\n            or any(after['rows'].get(k) != v for k, v in before['rows'].items())\\n            or any(after['settings'].get(k) != v for k, v in before['settings'].items())\\n            or not before['roles'] <= after['roles'] or not before['games'] <= after['games']\\n            or any(after['mappings'].get(key, {}).get(field) != value\\n                   for key, mapping in before['mappings'].items() for field, value in mapping.items())):\\n        raise Denied('RECOVERY_REQUIRES_OWNER')\\ndef progression_state(path):\\n    \\\"\\\"\\\"Retain the complete persisted XP ledger/config/lifecycle, including other\\n    guild rows in a legacy primary database. Values never leave the probe.\\n    \\\"\\\"\\\"\\n    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:\\n        return {\\n            'lifecycle': conn.execute(\\\"SELECT * FROM skill_guild_state WHERE skill_id='progression' ORDER BY guild_id\\\").fetchall(),\\n            'storage': conn.execute(\\\"SELECT * FROM skill_storage WHERE skill_id='progression' ORDER BY guild_id,storage_key\\\").fetchall(),\\n            'settings': conn.execute(\\\"SELECT key,value FROM settings WHERE key GLOB 'progression*' ORDER BY key\\\").fetchall(),\\n        }\\n\\n\\ndef event_records(path):\\n    \\\"\\\"\\\"Preserve all Event Skill state on both copies; no value is emitted.\\\"\\\"\\\"\\n    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:\\n        return {\\n            'lifecycle': conn.execute(\\\"SELECT * FROM skill_guild_state WHERE skill_id='event-manager' ORDER BY guild_id\\\").fetchall(),\\n            'storage': conn.execute(\\\"SELECT * FROM skill_storage WHERE skill_id='event-manager' ORDER BY guild_id,storage_key\\\").fetchall(),\\n            'resources': conn.execute(\\\"SELECT * FROM skill_managed_resources WHERE skill_id='event-manager' ORDER BY guild_id,resource_key\\\").fetchall(),\\n            'authority': conn.execute(\\\"SELECT * FROM skill_domain_authority WHERE domain='event-manager' ORDER BY guild_id\\\").fetchall(),\\n        }\\n\\nvalues = json.loads(sys.stdin.buffer.readline())\\nguild = primary = int(values['GUILD_ID'])\\nassert guild > 0\\nversion, xp_version = sys.argv[1:3]\\nwith tempfile.TemporaryDirectory(dir='/tmp', prefix='rc33-restore-') as scratch:\\n    root = Path(scratch)\\n    path = root / (str(guild) + '.sqlite')\\n    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)\\n    with os.fdopen(fd, 'wb') as output:\\n        shutil.copyfileobj(sys.stdin.buffer, output, length=1024*1024)\\n    from tools.production_preflight import check\\n    from tools.production_reviewed_update import inventory, configured\\n    errors, _ = check(values, db_path=path, backup_dir=root)\\n    assert not errors, 'OFFLINE_CONFIG_SCHEMA_REHEARSAL_FAILED'\\n    assert all(key in inventory()['entries'] for key in configured(values))\\n    store = GuildTenantStore(primary_guild=primary,\\n        primary_database=root / (str(primary) + '.sqlite'),\\n        tenant_directory=root,\\n        additional_guilds=() if guild == primary else (guild,))\\n    with store.scope(guild):\\n        db.verify_pilot_schema()\\n        before = retained_state(path, guild, require_event_manager=guild == primary)\\n        xp_before = progression_state(path)\\n        event_before = event_records(path)\\n        member = SimpleNamespace(id=guild)\\n        bot = SimpleNamespace(guilds=[member], get_guild=lambda i: member if i == guild else None)\\n        runtime = GamerHQSkillRuntime(bot)\\n        report = load_external_skill_packages(runtime, ('event-manager', 'progression'))\\n        assert report.loaded == ('event-manager', 'progression') and report.unavailable == ()\\n        assert runtime.registry.get('event-manager').manifest.version == version\\n        assert runtime.registry.get('progression').manifest.version == xp_version\\n        assert runtime.source('progression') == ('external', 'gamerhq-skill-xp-progression')\\n        assert runtime.source('event-manager') == ('external', 'gamerhq-skill-event-manager')\\n\\n        async def exercise():\\n            await runtime.register_all()\\n            enabled = bool(before['installed'] and before['installed'][2])\\n            assert await runtime.state.is_enabled(guild_id=guild, skill_id='event-manager') == enabled\\n            started = await runtime.manager.start(guild_id=guild, skill_id='event-manager')\\n            assert started == enabled\\n            assert runtime.manager.is_running(guild_id=guild, skill_id='event-manager') == enabled\\n            assert not await runtime.manager.start(guild_id=guild, skill_id='event-manager')\\n            # Do not install, enable, award XP or write configuration. Respect\\n            # all persisted lifecycle flags, including absent/disabled Skills.\\n            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:\\n                xp = conn.execute(\\\"SELECT guild_id,skill_id,installed,configured,enabled FROM skill_guild_state WHERE guild_id=? AND skill_id='progression'\\\", (guild,)).fetchone()\\n            for name, pos in (('is_installed', 2), ('is_configured', 3), ('is_enabled', 4)):\\n                assert await getattr(runtime.state, name)(guild_id=guild, skill_id='progression') == bool(xp and xp[pos])\\n            xp_enabled = bool(xp and xp[4])\\n            assert await runtime.manager.start(guild_id=guild, skill_id='progression') == xp_enabled\\n            assert runtime.manager.is_running(guild_id=guild, skill_id='progression') == xp_enabled\\n            assert not await runtime.manager.start(guild_id=guild, skill_id='progression')\\n            # This is the Skill's read-only config health contract, also for\\n            # installed-but-disabled Skills. No management award API is called.\\n            skill = runtime.registry.get('progression')\\n            ctx = await runtime.context(guild, 'progression')\\n            assert (await skill.health_check(ctx)).state == 'PASS'\\n            assert await runtime.manager.stop(guild_id=guild, skill_id='progression') == xp_enabled\\n            assert not runtime.manager.is_running(guild_id=guild, skill_id='progression')\\n            assert runtime._scheduler_task is None\\n        asyncio.run(exercise())\\n        require_retained(before, retained_state(path, guild, require_event_manager=guild == primary))\\n        assert progression_state(path) == xp_before\\n        assert event_records(path) == event_before\\n        db.verify_pilot_schema()\\nprint(json.dumps({'state':'PASS','version':version,'progressionVersion':xp_version,\\n                  'eventStatePreserved':True,'progressionStatePreserved':True,'gatewayStarted':False,'schedulerStarted':False}))\\n\"\ntry:\n    exec(compile(source,'<rc33-restore-probe>','exec'),globals())\nexcept Exception as exc:\n    frames=[f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename=='<rc33-restore-probe>']\n    print(json.dumps({'state':'PROBE_REJECTED','exceptionType':type(exc).__name__,'probeLines':frames}),flush=True)\n    raise SystemExit(1) from None\n"

def require(ok, code):
    if not ok:
        raise RuntimeError(code)

def command(argv, **kwargs):
    return subprocess.check_output(argv, stderr=subprocess.DEVNULL, timeout=180, **kwargs)

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def active():
    data = json.loads(command(['docker','inspect','gamerhq-bot']))[0]
    require(data['Image'] == OLD and data['State']['Running'] is True
            and data['State']['Health']['Status'] == 'healthy', 'PRODUCTION_IDENTITY_CHANGED')
    require({(m['Source'],m['Destination'],m['RW']) for m in data['Mounts']} ==
            {(str(ROOT/'data'),'/app/runtime/data',True),(str(ROOT/'backups'),'/app/backups',True)},
            'PRODUCTION_MOUNTS_CHANGED')
    return data

def identity(data):
    return (data['Id'],data['Image'],data['State']['StartedAt'])

def offline(image):
    return ['docker','run','--rm','-i','--pull','never','--network','none','--read-only',
            '--no-healthcheck','--log-driver','none','--cap-drop','ALL','--security-opt','no-new-privileges:true',
            '--user','10001:10001','--memory','768m','--cpus','0.5','--pids-limit','32',
            '--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=640m,mode=1777','--entrypoint','python',image]

def inventory(image):
    data = json.loads(command(offline(image)+['-m','tools.production_reviewed_update','inventory']))
    return data

def expected(event,xp):
    versions = {'awin-affiliate':'0.9.3','event-manager':event,'xp-progression':xp,'recurring-posts':'1.2.3','sdk':'0.3.3'}
    packages = {'gamerhq-skill-'+key:value for key,value in versions.items()}
    entries = {}
    for key in ('awin-affiliate','event-manager','xp-progression','recurring-posts'):
        entry = 'progression' if key == 'xp-progression' else key
        entries[entry] = ['gamerhq-skill-'+key,versions[key],
                          'gamerhq_skill_'+key.replace('-','_')+':create_skill']
    return {'packages':packages,'entries':entries}

def main():
    require(os.geteuid()==0,'ROOT_REQUIRED')
    os.umask(0o077)
    os.environ.pop('DOCKER_CONTEXT',None)
    os.environ['DOCKER_HOST']='unix:///run/docker.sock'
    with os.fdopen(os.open(ROOT/'.maintenance.lock',os.O_RDWR|os.O_NOFOLLOW),'rb') as lock:
        require(stat.S_ISREG(os.fstat(lock.fileno()).st_mode),'LOCK_REJECTED')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        git = lambda *args: command(['git','-C',str(APP),*args]).decode().strip()
        require(git('rev-parse','HEAD')==OLD_MAIN and git('branch','--show-current')=='main'
                and not git('status','--porcelain') and git('remote','get-url','origin')=='https://github.com/Duy-Phan96/GamerHQ.git',
                'CHECKOUT_CHANGED')
        before=active()
        running=dict(item.split('=',1) for item in before['Config']['Env'])
        env_file=ROOT/'.env'
        st=env_file.lstat()
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode)==0o600,'ENV_PATH_REJECTED')
        config=json.loads(command(['docker','compose','config','--format','json'],cwd=APP))['services']['gamerhq']
        values=config['environment']
        require(config['image']=='gamerhq-bot:local' and config['container_name']=='gamerhq-bot'
                and isinstance(values,dict) and all(isinstance(v,str) for v in values.values())
                and all(running.get(k)==v for k,v in values.items())
                and values.get('GAMERHQ_DB_PATH')=='/app/runtime/data/gamerhq.db'
                and not any(v for k,v in running.items() if k.startswith('GAMERHQ_STAGING_'))
                and str(values.get('GUILD_ID','')).isdigit() and int(values['GUILD_ID'])>0,
                'PRODUCTION_CONFIG_CHANGED')
        # Only the sealed image crosses Docker environments. Production data never
        # enters the Staging daemon, checkout or environment.
        account='gamerhq-staging-bridge'
        uid=pwd.getpwnam(account).pw_uid
        sdocker=['runuser','-u',account,'--','env','XDG_RUNTIME_DIR=/run/user/'+str(uid),
                 'DOCKER_HOST=unix:///run/user/'+str(uid)+'/docker.sock','docker']
        require(command(sdocker+['image','inspect','--format','{{.Id}}',NEW]).decode().strip()==NEW,
                'SEALED_IMAGE_MISSING')
        require(shutil.disk_usage(ROOT).free>=4*1024**3,'DISK_BUDGET')
        exists=subprocess.run(['docker','image','inspect',NEW],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        if not exists:
            with subprocess.Popen(sdocker+['save',NEW],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as export:
                result=subprocess.run(['docker','load'],stdin=export.stdout,stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL,timeout=300)
                export.stdout.close()
                require(result.returncode==0 and export.wait(timeout=30)==0,'IMAGE_INTAKE_FAILED')
        require(command(['docker','image','inspect','--format','{{.Id}}',NEW]).decode().strip()==NEW,
                'IMAGE_ID_MISMATCH')
        require(command(offline(NEW)+['-I','-B','-c','from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())']).decode().strip()==NEW_SOURCE,
                'IMAGE_SOURCE_MISMATCH')
        require(inventory(OLD)==expected('0.1.7','0.2.0') and inventory(NEW)==expected('0.1.12','0.3.0'),
                'SKILL_INVENTORY_CHANGED')
        for image in (OLD,NEW):
            require(subprocess.run(offline(image)+['-m','pip','check'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=90).returncode==0,
                    'PACKAGE_DEPENDENCY_REJECTED')
        path=ROOT/'data'/'gamerhq.db'
        st=path.lstat()
        require(stat.S_ISREG(st.st_mode) and 0<st.st_size<=256*1024**2,'DATABASE_PATH_OR_SIZE_REJECTED')
        require(not (ROOT/'backups').is_symlink() and (ROOT/'backups').is_dir(),'BACKUP_PATH_REJECTED')
        work=Path(tempfile.mkdtemp(prefix='rc33-online-',dir=ROOT/'backups'))
        backup=work/'gamerhq.db'
        fd=os.open(backup,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as source, contextlib.closing(sqlite3.connect(backup)) as target:
            source.backup(target)
            require(target.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'BACKUP_INTEGRITY_REJECTED')
            require(target.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='games'").fetchone(),'DATABASE_IDENTITY_REJECTED')
        with backup.open('rb') as f:
            os.fsync(f.fileno())
        digest=sha(backup)
        # Pass effective values in a private pipe, never in argv, Docker Env,
        # output, or a Staging volume. Both restore copies are tmpfs-only.
        for image,event,xp in ((OLD,'0.1.7','0.2.0'),(NEW,'0.1.12','0.3.0')):
            require(sha(backup)==digest,'BACKUP_CHANGED')
            with subprocess.Popen(offline(image)+['-I','-B','-c',PROBE,event,xp],stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as child:
                try:
                    child.stdin.write(json.dumps(values,separators=(',',':')).encode()+b'\n')
                    with backup.open('rb') as stream:
                        shutil.copyfileobj(stream,child.stdin,1024*1024)
                    child.stdin.close()
                    output=child.stdout.read(4096)
                    code=child.wait(timeout=180)
                    if code!=0:
                        try:
                            detail=json.loads(output)
                            if (detail.get('state')=='PROBE_REJECTED' and
                                isinstance(detail.get('exceptionType'),str) and
                                detail['exceptionType'].isidentifier() and len(detail['exceptionType'])<=80 and
                                isinstance(detail.get('probeLines'),list) and
                                len(detail['probeLines'])<=10 and
                                all(type(n) is int and 1<=n<=148 for n in detail['probeLines'])):
                                print(json.dumps({'state':'RC33_RESTORE_DIAGNOSTIC',
                                    'imageRole':'fallback' if image==OLD else 'candidate',
                                    'exceptionType':detail['exceptionType'],'probeLines':detail['probeLines']}),flush=True)
                        except (ValueError,TypeError,AttributeError):
                            pass
                        raise RuntimeError('FALLBACK_RESTORE_REJECTED' if image==OLD else 'CANDIDATE_RESTORE_REJECTED')
                except BaseException:
                    child.kill()
                    child.wait()
                    raise
            proof=json.loads(output)
            require(proof=={'state':'PASS','version':event,'progressionVersion':xp,'eventStatePreserved':True,
                            'progressionStatePreserved':True,'gatewayStarted':False,'schedulerStarted':False},
                    'RESTORE_RECEIPT_REJECTED')
            print('RC33_'+('FALLBACK' if image==OLD else 'CANDIDATE')+'_RESTORE_PASS',flush=True)
        require(sha(backup)==digest and identity(active())==identity(before) and git('rev-parse','HEAD')==OLD_MAIN,
                'LIVE_IDENTITY_CHANGED')
        receipt={'state':'RC33_PRODUCTION_ONLINE_QUALIFICATION_PASS','backup':str(backup),'backupSha256':digest,
                 'oldImage':OLD,'candidateImage':NEW,'candidateCommit':NEW_SOURCE,'productionMain':OLD_MAIN,
                 'skillInventoryDeltaVerified':True,'configParityVerified':True,'fallbackRestore':'PASS',
                 'candidateRestore':'PASS','eventStatePreserved':True,'progressionStatePreserved':True,
                 'gatewayStarted':False,'schedulerStarted':False,'productionChanged':False,'activationAuthorized':False}
        with (work/'receipt.json').open('x') as out:
            json.dump(receipt,out,indent=2,sort_keys=True)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        d=os.open(work,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(d)
        finally: os.close(d)
        print(json.dumps(receipt,indent=2))

if __name__=='__main__':
    try:
        main()
    except Exception as e:
        code=str(e) if isinstance(e,RuntimeError) and str(e).replace('_','').isalnum() and len(str(e))<80 else 'PRIVATE_REVIEW_REQUIRED'
        print(json.dumps({'state':'RC33_PRODUCTION_ONLINE_QUALIFICATION_REJECTED','reason':code,
                          'activationAuthorized':False,'productionChanged':False}))
        raise SystemExit(1) from None
