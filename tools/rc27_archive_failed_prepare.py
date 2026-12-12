"""Archive only the verified unreferenced failed RC27 Prepare batch, with owner confirmation."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import sqlite3
import stat

ROOT = Path("/opt/gamerhq-staging")
CONTROL = Path("/etc/gamerhq-staging")
BASELINE = "sha256:c04dadeb2b324415c6e97cbe3af30c89a77ec71494faa46c90a6ba22e785042e"
GENERATION = "active-pilot-rc27-v26"
NAME = re.compile(r"tenant-pilot-[a-z0-9_]{8}")
LIMIT = 20
TARGET = 16
MIN_FREE = 1024**3 + 5 * (256 + 16) * 1024**2
UID = pwd.getpwnam("gamerhq-staging-bridge").pw_uid

def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)

def private(path, directory=False):
    st = path.lstat()
    require(st.st_uid == UID and stat.S_IMODE(st.st_mode) == (0o700 if directory else 0o600)
            and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1),
            "UNSAFE_BACKUP_PATH")
    return st

def read_json(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 4*1024**2,
            "UNSAFE_CHECKPOINT_PATH")
    return json.loads(path.read_bytes())

def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            digest.update(chunk)
    return digest.hexdigest()

def verify(batch, guilds):
    private(batch, True)
    manifest = batch / "verified.json"
    private(manifest)
    require(manifest.stat().st_size <= 16384, "RECEIPT_SIZE")
    receipt = read_json(manifest)
    rows = receipt.get("tenants")
    require(receipt.get("schemaVersion") == 1 and isinstance(receipt.get("binding"), dict)
            and receipt.get("rollbackRehearsal") in ("ACTIVE_PILOT_PASS", "PRIMARY_ONLY_PASS")
            and isinstance(rows, list) and len(rows) == 2
            and {str(r["guildId"]) for r in rows} == set(guilds), "INVALID_RECEIPT")
    require({p.name for p in batch.iterdir()} == {"verified.json", *(g+".sqlite" for g in guilds)}, "UNEXPECTED_BATCH_CONTENT")
    hashes = {}
    for row in rows:
        guild = str(row["guildId"])
        db = batch / (guild + ".sqlite")
        size = private(db).st_size
        require(0 < size <= (256 if guild == guilds[0] else 16)*1024**2, "SNAPSHOT_SIZE")
        digest = sha(db)
        require(row.get("restore") == "PASS" and row.get("backupSha256") == digest, "SNAPSHOT_HASH_MISMATCH")
        conn = sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLITE_INTEGRITY_FAILED")
        finally:
            conn.close()
        hashes[db.name] = digest
    return {"receiptSha256": sha(manifest), "snapshots": hashes}

def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

SOURCE = "5ff613742df9c6e73218aef71caf5c4e493062b0"
BATCH = "tenant-pilot-1y2y6vvd"
RECEIPT = "fe854526c6e4ed9f20e48becfa216b7b3565a880acfb9f22674dce3f6545bfe3"
CURRENT = {
    "tenant-pilot-mpu1iygz": "0e472747de0256554d31b2edf609b8afb3a90b55948955605071f93a3d356bac",
    "tenant-pilot-n8i4l3dh": "fcf62c86d3fd093c701d2f596602181826a9eca7649f2c4c00ef98faae1e8be8",
}
APPROVAL = "ARCHIVE RC27 FAILED PREPARE BACKUP"

def main():
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    worker = ROOT/"worker"
    backup = ROOT/"backups"
    archive = ROOT/"rc27-failed-prepare-archive"
    prior_archive = ROOT/"rc27-backup-archive"/"manifest.json"
    with os.fdopen(os.open(worker/"operation.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as lock:
        info = os.fstat(lock.fileno())
        require(info.st_uid == UID and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600,"OPERATION_LOCK_REJECTED")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        profile = read_json(CONTROL/"settings/profile.json")
        policy = read_json(CONTROL/"automation-policy.json")
        state = read_json(worker/"automation-state.json")
        marker_path = CONTROL/"pilot-rc27-upgrade-transition.json"
        marker = read_json(marker_path)
        journal_path = worker/"tenant-pilot-cutover-rc26-v25.json"
        journal = read_json(journal_path)
        require(profile.get("environment")=="staging" and Path(profile["workRoot"])==worker
                and Path(profile["backupRoot"])==backup and not worker.is_symlink()
                and backup.is_dir() and not backup.is_symlink(),"PROFILE_CHANGED")
        require(policy.get("controllerCommit")==SOURCE
                and policy.get("tenantPilotGeneration",{}).get("id")==GENERATION
                and state.get("pilotGeneration")==GENERATION and state.get("approvedImage")==BASELINE
                and state.get("enabled") is True and state.get("bootstrapVerified") is True
                and state.get("recoveryRequired") is False and not state.get("challenge")
                and not state.get("tenantPilotActivationPrepared") and not state.get("tenantPilotPreview")
                and not os.path.lexists(worker/"access-revoked")
                and not os.path.lexists(worker/"tenant-pilot-cutover-rc27-v26.json"),
                "STATE_CHANGED")
        require(marker.get("source")==SOURCE and marker.get("phase")=="COMMITTED"
                and marker.get("incidentSha256")==sha(journal_path)
                and journal.get("phase")=="PILOT_ACTIVE" and journal.get("activationRun")=="48967681421",
                "PREDECESSOR_CHANGED")
        history = marker["ancestorSha256"]
        require(isinstance(history,dict) and len(history)>0,"ANCESTOR_CHANGED")
        for name,digest in history.items():
            require(Path(name).name==name and not (CONTROL/name).is_symlink()
                    and sha(CONTROL/name)==digest,"ANCESTOR_CHANGED")
        files=marker["plan"]["files"]
        require(len(files)==4 and {row["name"] for row in files}=={"entry","policy","profile","state"},
                "GENERATION_BINDING_CHANGED")
        before={row["name"]:bytes.fromhex(row["before"]) for row in files}
        after={row["name"]:bytes.fromhex(row["after"]) for row in files}
        require(after["policy"]==(CONTROL/"automation-policy.json").read_bytes()
                and after["profile"]==(CONTROL/"settings/profile.json").read_bytes()
                and after["entry"]==(ROOT/"automation-controller/entry.py").read_bytes(),"ACTIVE_POLICY_CHANGED")
        old=json.loads(before["state"])["tenantPilotActivationPrepared"]
        require(old["candidateImage"]==BASELINE and journal["binding"]["preparedSha256"]==hashlib.sha256(
                json.dumps(old,sort_keys=True,separators=(",",":")).encode()).hexdigest(),"CHECKPOINT_BINDING_CHANGED")
        for rec,name in ((old["preview"],"tenant-pilot-mpu1iygz"),(journal["checkpoint"],"tenant-pilot-n8i4l3dh")):
            require(rec["backupBatch"]==name and rec["backupReceiptSha256"]==CURRENT[name],"ACTIVE_BACKUP_REJECTED")
        require(not prior_archive.is_symlink() and sha(prior_archive)=="c8009682b9e52787747bcc987be97ac606cdb990349c793b81284a8843e1ac30",
                "HISTORICAL_ARCHIVE_CHANGED")
        guilds=[str(g) for g in policy["tenantPilot"]["guildIds"]]
        require(len(guilds)==2 and len(set(guilds))==2 and all(g.isdigit() for g in guilds),"COHORT_CHANGED")
        def inventory():
            batches=list(backup.glob("tenant-pilot-*"))
            require(len(batches)==17 and all(NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink() for p in batches),
                    "CAPACITY_CHANGED")
            return {p.name:verify(p,guilds) for p in batches}
        records=inventory()
        require(all(records[name]["receiptSha256"]==digest for name,digest in CURRENT.items()),"ACTIVE_BACKUP_REJECTED")
        evidence=records[BATCH]
        require(evidence["receiptSha256"]==RECEIPT and BATCH not in CURRENT,"FAILED_BATCH_CHANGED")
        seal=read_json(backup/BATCH/"verified.json")
        require(seal["binding"].get("baselineHostCommit")=="f90e9542f3a3da74f6467a06abc5af64c0afc617"
                and seal["binding"].get("baselineImage")==BASELINE
                and seal["binding"].get("baselineAdmission")=="PILOT_ACTIVE"
                and seal["rollbackRehearsal"]=="ACTIVE_PILOT_PASS","FAILED_BATCH_BINDING_CHANGED")
        # Scan the same known controller state locations and decoded transition plan records as the prior archive review.
        def reference_paths():
            return set(worker.glob("*.json"))|set(CONTROL.glob("*.json"))|set((CONTROL/"settings").glob("*.json"))|{prior_archive}
        refs=reference_paths()
        protected={p:sha(p) for p in refs}
        for path in sorted(refs):
            record=read_json(path)
            require(isinstance(record,dict),"UNEXPECTED_CHECKPOINT_FORMAT")
            expanded=[path.read_bytes()]
            plan=record.get("plan",{})
            if isinstance(plan,dict):
                for row in plan.get("files",[]):
                    if isinstance(row,dict):
                        for key in ("before","after"):
                            if isinstance(row.get(key),str):
                                expanded.append(bytes.fromhex(row[key]))
            for key in ("entryBefore","entryAfter","policyBefore","policyAfter"):
                if isinstance(record.get(key),str):
                    expanded.append(bytes.fromhex(record[key]))
            require(not any(BATCH.encode() in raw or RECEIPT.encode() in raw for raw in expanded),
                    "FAILED_BATCH_REFERENCED")
        require(min(shutil.disk_usage(p).free for p in (backup,worker))>=MIN_FREE,"DISK_BUDGET")
        require(not os.path.lexists(archive) and ROOT.stat().st_dev==backup.stat().st_dev,"ARCHIVE_PATH_REJECTED")
        print(json.dumps({"state":"RC27_FAILED_PREPARE_ARCHIVE_PREVIEW",
            "selected":BATCH,"receiptSha256":RECEIPT,"knownControllerReferences":0,
            "currentCheckpointsPreserved":True,"activeBackups":17,"expectedActiveBackups":16,
            "deleted":0,"productionChanged":False},indent=2),flush=True)
        with open("/dev/tty","r") as terminal:
            print("Type exactly: "+APPROVAL,flush=True)
            require(terminal.readline().strip()==APPROVAL,"OWNER_APPROVAL_REQUIRED")
        require(reference_paths()==refs and all(sha(p)==h for p,h in protected.items()),"CHECKPOINT_CHANGED")
        require(inventory()==records,"BACKUP_CHANGED")
        require(not os.path.lexists(archive),"ARCHIVE_PATH_REJECTED")
        archive.mkdir(mode=0o700)
        fsync_dir(ROOT)
        st=archive.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700
                and st.st_dev==backup.stat().st_dev,"UNSAFE_ARCHIVE")
        source=backup/BATCH
        destination=archive/BATCH
        manifest={"schemaVersion":1,"state":"PREPARED","sourceGeneration":GENERATION,
                  "sourceController":SOURCE,"failedPrepareRun":"48980935649",
                  "originalPath":str(source),"archivePath":str(destination),**evidence,
                  "reason":"Owner-confirmed specific unreferenced sealed failed Prepare batch; preserve diagnostic evidence, not a general newest-backup policy change.",
                  "rehydration":"Separate owner-reviewed operation: verify hashes, capacity, original path absence and operation lock. Never restore automatically into live databases."}
        def write_manifest(value):
            tmp=archive/".manifest.tmp"
            with tmp.open("x",encoding="utf-8") as handle:
                json.dump(value,handle,indent=2,sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp,archive/"manifest.json")
            fsync_dir(archive)
        write_manifest(manifest)
        moved=False
        try:
            require(verify(source,guilds)==evidence and not os.path.lexists(destination),"BACKUP_CHANGED")
            os.rename(source,destination)
            moved=True
            require(verify(destination,guilds)==evidence,"ARCHIVE_INTEGRITY_FAILED")
            fsync_dir(archive)
            fsync_dir(backup)
            require(reference_paths()==refs and all(sha(p)==h for p,h in protected.items()),"CHECKPOINT_CHANGED")
            remaining={p.name:verify(p,guilds) for p in backup.glob("tenant-pilot-*")}
            require(remaining=={name:e for name,e in records.items() if name!=BATCH},"REMAINING_BACKUPS_CHANGED")
            write_manifest({**manifest,"state":"COMMITTED"})
        except BaseException:
            if moved:
                require(not os.path.lexists(source),"ROLLBACK_COLLISION_REVIEW_REQUIRED")
                os.rename(destination,source)
                fsync_dir(archive)
                fsync_dir(backup)
            raise
        print(json.dumps({"state":"RC27_BACKUP_CAPACITY_READY","archived":[{"batch":BATCH,"receiptSha256":RECEIPT}],
            "activeBackups":16,"freeSlots":4,"requiredFreeSlots":4,"archiveDirectory":str(archive),
            "manifestSha256":sha(archive/"manifest.json"),"integrity":"PASS","deleted":0,
            "gatewayChanged":False,"databaseChanged":False,"productionChanged":False},indent=2))

if __name__=="__main__":
    try:
        main()
    except Exception as error:
        code=error.args[0] if error.args else None
        print(json.dumps({"state":"RC27_FAILED_PREPARE_ARCHIVE_REJECTED",
            "exceptionType":type(error).__name__,"reason":code if isinstance(code,str) and re.fullmatch("[A-Z_]{3,64}",code) else "REVIEW_REQUIRED"}))
        raise SystemExit(1) from None
