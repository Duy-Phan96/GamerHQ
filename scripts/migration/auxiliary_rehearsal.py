#!/usr/bin/env python3
"""Owner-local, preliminary SQLite recovery points; never a cutover export."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import tempfile
import time

ROOT=Path("/root/gamerhq-migration")
DOCKER=["/usr/bin/docker","--host","unix:///var/run/docker.sock"]

def inspect(container, template):
    return json.loads(subprocess.check_output(DOCKER+["inspect","--format",template,container],
        stderr=subprocess.DEVNULL,text=True,timeout=15))

def state(container):
    return (inspect(container,"{{json .Id}}"),inspect(container,"{{json .Image}}"),
            inspect(container,"{{json .State.Running}}"))

def mount(container, dest):
    rows=inspect(container,"{{json .Mounts}}")
    matches=[m for m in rows if m["Destination"]==dest and m["Type"] in ("bind","volume")]
    if len(matches)!=1:
        raise ValueError("unexpected mount")
    p=Path(matches[0]["Source"])
    if not p.is_absolute() or p.is_symlink() or not p.is_dir():
        raise ValueError("unexpected source")
    return p

def env(container):
    # Raw env stays in local process memory; never emit values, names or exceptions.
    return dict(x.split("=",1) for x in inspect(container,"{{json .Config.Env}}") if "=" in x)

def regular(path):
    return not path.is_symlink() and path.is_file()

def connect(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)

def verify(path, tables):
    with connect(path) as c:
        if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise ValueError("integrity")
        actual={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables<=actual:
            raise ValueError("schema identity")
        return {t:c.execute('SELECT count(*) FROM "'+t+'"').fetchone()[0] for t in sorted(tables)}

def copy(source,target):
    if not regular(source) or target.exists():
        raise ValueError("database path")
    started=time.monotonic()
    def progress(status,remaining,total):
        if time.monotonic()-started>60:
            raise TimeoutError("backup timeout")
    src=connect(source)
    dst=sqlite3.connect(target)
    try:
        src.backup(dst,pages=128,progress=progress,sleep=.1)
    finally:
        dst.close()
        src.close()

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def rehearsal(source, folder, name, tables):
    snapshot=folder/(name+".sqlite")
    restored=folder/(name+"-restore.sqlite")
    copy(source,snapshot)
    counts=verify(snapshot,tables)
    copy(snapshot,restored)
    if verify(restored,tables)!=counts:
        raise ValueError("count mismatch")
    # Compare complete logical dump incrementally without printing any values.
    def logical(path):
        h=hashlib.sha256()
        with connect(path) as c:
            for line in c.iterdump():
                h.update(line.encode()+b"\n")
        return h.hexdigest()
    if logical(snapshot)!=logical(restored):
        raise ValueError("logical mismatch")
    restored.unlink()
    return {"state":"PASS","snapshotSha256":digest(snapshot),"bytes":snapshot.stat().st_size,
            "schemaIdentity":"PASS","integrity":"PASS","offlineLogicalParity":"PASS"}

def main():
    os.umask(0o077)
    phase="preflight"
    if os.geteuid()!=0 or ROOT.is_symlink() or not ROOT.is_dir():
        return 2
    s=ROOT.stat()
    if s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:
        return 2
    try:
        names=["amazon-affiliate-bot-1","n8n","traefik"]
        before={n:state(n) for n in names}
        if not all(x[2] for x in before.values()):
            raise ValueError("service not running")
        phase="amazon"
        a=env(names[0])
        if a.get("DATABASE_PATH")!="/data/amazon.sqlite":
            raise ValueError("unexpected amazon database path")
        ap=mount(names[0],"/data")/"amazon.sqlite"
        if not regular(ap):
            raise ValueError("amazon missing")
        phase="n8n"
        n=env("n8n")
        db=n.get("DB_TYPE","sqlite")
        np=mount("n8n","/home/node/.n8n")
        # Custom storage path or database filename requires review, not guessing.
        default_path=not n.get("N8N_USER_FOLDER") and n.get("DB_SQLITE_DATABASE","database.sqlite")=="database.sqlite"
        key_config=False
        if regular(np/"config"):
            with (np/"config").open() as f:
                cfg=json.load(f)
            key_config=bool(isinstance(cfg,dict) and cfg.get("encryptionKey"))
        key_env=bool(n.get("N8N_ENCRYPTION_KEY"))
        key_file=bool(n.get("N8N_ENCRYPTION_KEY_FILE"))
        n8n={"databaseType":db if db in ("sqlite","postgresdb") else "other",
             "defaultDatabasePath":default_path,"keyInPersistentConfig":key_config,
             "keyInEnvironment":key_env,"keyFileConfigured":key_file,
             "state":"MANUAL_REVIEW_REQUIRED"}
        phase="traefik"
        mounts=inspect("traefik","{{json .Mounts}}")
        volumes=[m for m in mounts if m["Type"]=="volume"]
        if len(volumes)!=1:
            raise ValueError("unexpected traefik volumes")
        tp=Path(volumes[0]["Source"])
        tls_candidates=sum(1 for p in tp.glob("*.json") if regular(p))
        traefik={"persistentVolumePresent":tp.is_dir(),"topLevelJsonFiles":tls_candidates,
                 "state":"CONFIG_AND_TLS_RESTORE_REVIEW_REQUIRED"}
        # Bounded free-space preflight. Existing source size is only a lower bound;
        # fail if a live DB grows beyond available space during snapshot.
        size=ap.stat().st_size
        nd=np/"database.sqlite"
        use_n=db=="sqlite" and default_path and regular(nd)
        if use_n:
            size+=nd.stat().st_size
        v=os.statvfs(ROOT)
        if v.f_bavail*v.f_frsize < max(512*1024*1024,size*4):
            raise ValueError("free space")
        folder=Path(tempfile.mkdtemp(prefix="auxiliary-rehearsal-",dir=ROOT))
        phase="amazon_rehearsal"
        amazon=rehearsal(ap,folder,"amazon",{"guild_configs","amazon_post_queues",
                "amazon_post_queue_items","link_deliveries"})
        if use_n:
            phase="n8n_rehearsal"
            n8n.update(rehearsal(nd,folder,"n8n",{"workflow_entity","credentials_entity"}))
        phase="postflight"
        if before!={name:state(name) for name in names}:
            raise ValueError("container changed")
        print(json.dumps({"state":"AUXILIARY_DATABASE_REHEARSAL_COMPLETE",
                          "privateDirectory":str(folder),"amazon":amazon,"n8n":n8n,
                          "traefik":traefik,"containersUnchanged":True,
                          "gatewayStarted":False,"exportReady":False,
                          "notes":"Local preliminary DB snapshots only; final export requires quiescing writers, encrypted off-host bundle and restore of configuration."},indent=2))
        return 0
    except Exception:
        print(json.dumps({"state":"AUXILIARY_REHEARSAL_INCOMPLETE","phase":phase,
                          "exportReady":False,"note":"No service restart requested. Review private partial artifacts; no exception details printed."}))
        return 1

if __name__=="__main__":
    raise SystemExit(main())
