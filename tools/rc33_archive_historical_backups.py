"""Owner-confirmed exact RC29 historical backup archival for RC33; never delete or restore live databases."""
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
BASELINE = "sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7"
GENERATION = "active-pilot-rc32-v30"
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

def main():
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    worker = ROOT / "worker"
    with os.fdopen(os.open(worker/"operation.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
        info = os.fstat(lock.fileno())
        require(info.st_uid == UID and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600, "OPERATION_LOCK_REJECTED")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        profile = read_json(CONTROL/"settings/profile.json")
        policy = read_json(CONTROL/"automation-policy.json")
        state = read_json(worker/"automation-state.json")
        journal_path = worker/"tenant-pilot-cutover-rc32-v30.json"
        journal = read_json(journal_path)
        require(profile.get("environment") == "staging" and Path(profile["workRoot"]) == worker
                and Path(profile["backupRoot"]) == ROOT/"backups", "STAGING_PROFILE_CHANGED")
        require(policy.get("controllerCommit") == "903c92b3cba6c85b17be76a43fe0eb6fddb812d8"
                and policy.get("tenantPilotGeneration", {}).get("id") == GENERATION
                and state.get("pilotGeneration") == GENERATION and state.get("approvedImage") == BASELINE
                and state.get("recoveryRequired") is False and state.get("enabled") is True
                and state.get("bootstrapVerified") is True and not state.get("challenge")
                and journal.get("phase") == "PILOT_ACTIVE" and journal.get("activationRun") == "49122543311"
                and not os.path.lexists(worker/"access-revoked")
                and not os.path.lexists(CONTROL/"pilot-rc30-upgrade-transition.json")
                and not os.path.lexists(worker/"tenant-pilot-cutover-rc30-v29.json")
                and not os.path.lexists(CONTROL/"pilot-rc33-upgrade-transition.json")
                and not os.path.lexists(worker/"tenant-pilot-cutover-rc33-v31.json"), "ACTIVE_RC32_REQUIRED")
        prepared = state["tenantPilotActivationPrepared"]
        require(prepared.get("candidateImage") == BASELINE
                and journal["binding"]["preparedSha256"] == hashlib.sha256(
                    json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                "CHECKPOINT_BINDING_CHANGED")
        current_marker = read_json(CONTROL/"pilot-rc32-upgrade-transition.json")
        require(current_marker.get("phase")=="COMMITTED" and current_marker.get("source")==policy["controllerCommit"],
                "ACTIVE_TRANSITION_CHANGED")
        history = current_marker["ancestorSha256"]
        require(isinstance(history, dict) and len(history)>0, "ANCESTOR_CHANGED")
        for name,digest in history.items():
            require(Path(name).name==name and not (CONTROL/name).is_symlink()
                    and sha(CONTROL/name)==digest, "ANCESTOR_CHANGED")
        rows = current_marker["plan"]["files"]
        require(len(rows)==4 and {row["name"] for row in rows}=={"entry","policy","profile","state"},
                "GENERATION_BINDING_CHANGED")
        after = {row["name"]:bytes.fromhex(row["after"]) for row in rows}
        require(after["policy"]==(CONTROL/"automation-policy.json").read_bytes()
                and after["profile"]==(CONTROL/"settings/profile.json").read_bytes()
                and after["entry"]==(ROOT/"automation-controller/entry.py").read_bytes(), "ACTIVE_POLICY_CHANGED")
        prior_journal = worker/"tenant-pilot-cutover-rc31-v29.json"
        require(sha(prior_journal)==current_marker["incidentSha256"], "INCIDENT_HISTORY_CHANGED")
        guilds = [str(g) for g in policy["tenantPilot"]["guildIds"]]
        require(len(guilds)==2 and len(set(guilds))==2 and all(g.isdigit() for g in guilds), "COHORT_CHANGED")
        backup = ROOT/"backups"
        require(backup.is_dir() and not backup.is_symlink() and not worker.is_symlink(), "UNSAFE_ROOT")
        batches = list(backup.glob("tenant-pilot-*"))
        require(2 <= len(batches) <= LIMIT and all(NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink() for p in batches),
                "CAPACITY_CHANGED_OR_UNSAFE_BATCH")
        require(min(shutil.disk_usage(p).free for p in (backup, worker)) >= MIN_FREE, "DISK_BUDGET_REQUIRES_OWNER")
        batches.sort(key=lambda p:(p.stat().st_mtime_ns,p.name))
        current = set()
        for rec, expected_name, expected_hash in (
            (prepared["preview"], "tenant-pilot-tr33gnv2", "4db6a606828e7f2fb06f20b15fec11b259f7887b3c65ef85846496f3b2b9816f"),
            (journal["checkpoint"], "tenant-pilot-id37mwwd", "0f9775325cf1366ebbaacbe9c2abe753eff317df68800206028c3a9b80ab8ea2")):
            require(rec["backupBatch"]==expected_name and rec["backupReceiptSha256"]==expected_hash
                    and verify(backup/expected_name,guilds)["receiptSha256"]==expected_hash, "ACTIVE_BACKUP_REJECTED")
            current.add(expected_name)
        prior = {"tenant-pilot-1mz8nfan": "47a11a4fa1a2ca4c85ff285f26b04d3ae2f921894f05be7caeb82e2dc6187bee",
                 "tenant-pilot-1lfgg93i": "332fe7ea2db19d730281dbf75d9d0acbe87aab0d43062b7798e347b08282560f"}
        for name, digest in prior.items():
            require(verify(backup/name,guilds)["receiptSha256"]==digest, "PRIOR_BACKUP_REJECTED")
        # Preserve old explicit protections as review labels, not deletion permission.
        legacy = {"tenant-pilot-"+suffix for suffix in (
            "3a4qluhv","3g8tyc91","8jfi7bma","j8092unv","kl6dya9p","ysn_96p6",
            "tqyd3kp2","fwoy55q5","ekh5dg7c","pmroi5f9","867ap31v","qoe_c2vg","1oxnxt_r","mpu1iygz","n8i4l3dh")}
        newest = {p.name for p in batches[-2:]}
        refs = set(worker.glob("*.json")) | set(CONTROL.glob("*.json")) | set((CONTROL/"settings").glob("*.json"))
        contents = []
        active_names = {
            "automation-state.json","automation-policy.json","profile.json",
            "pilot-rc32-upgrade-transition.json","pilot-rc31-upgrade-transition.json",
            "tenant-pilot-cutover-rc32-v30.json","tenant-pilot-cutover-rc31-v29.json"}
        terminal = {"PILOT_ACTIVE","PILOT_ROLLED_BACK","PILOT_STOP_CANCELLED"}
        for path in sorted(refs):
            record=read_json(path)
            require(isinstance(record,dict),"UNEXPECTED_CHECKPOINT_FORMAT")
            raw=path.read_bytes()
            expanded=[raw]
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
            category="active_or_unknown"
            if path.name not in active_names:
                if path.parent==CONTROL and history.get(path.name)==sha(path) and record.get("phase")=="COMMITTED":
                    category="authenticated_history"
                elif path.parent==worker and re.fullmatch(r"tenant-pilot-cutover-(?:rc[0-9]+-v[0-9]+|v[0-9]+)\.json",path.name) and record.get("phase") in terminal:
                    category="terminal_journal_review_required"
            contents.append((path.name,category,expanded))
        result=[]
        for batch in batches:
            try:
                evidence=verify(batch,guilds)
            except (OSError,RuntimeError,sqlite3.Error,ValueError,KeyError,TypeError):
                result.append({"batch":batch.name,"integrity":"UNVERIFIED","protected":True})
                continue
            receipt=evidence["receiptSha256"]
            names=[{"record":name,"class":category} for name,category,bodies in contents
                   if any(batch.name.encode() in raw or receipt.encode() in raw for raw in bodies)]
            result.append({"batch":batch.name,"receiptSha256":receipt,"integrity":"PASS",
                "activeCheckpoint":batch.name in current,"priorCheckpoint":batch.name in prior,"newest":batch.name in newest,
                "legacyExplicitProtection":batch.name in legacy,"references":names})
        # Exact two historical sets; a terminal journal is not automatically disposable.
        expected = {
            "tenant-pilot-6vus4xix": ("c93a6339e48c9a69710d924204ea066ee48b038d6a176ae443344f566b59e6ef",
                "pilot-rc31-upgrade-transition.json", "active_or_unknown"),
            "tenant-pilot-6rz0qsm2": ("9f954a1a14bbdff7256b9fbb0b0e9a64197447018e15882af04f5426352440c9",
                "tenant-pilot-cutover-rc29-v28.json", "terminal_journal_review_required"),
        }
        require(len(result)==18 and all(row.get("integrity")=="PASS" for row in result),
                "INVENTORY_INTEGRITY_REJECTED")
        selected=[]
        historical_proofs={}
        for row in result:
            if row["batch"] not in expected:
                continue
            receipt,name,category=expected[row["batch"]]
            require(row.get("receiptSha256")==receipt
                    and row.get("activeCheckpoint") is False and row.get("newest") is False
                    and row.get("priorCheckpoint") is False
                    and row.get("legacyExplicitProtection") is False
                    and row.get("references")==[{"record":name,"class":category}],
                    "EXACT_ARCHIVE_CANDIDATE_CHANGED")
            if row["batch"]=="tenant-pilot-6vus4xix" and category=="active_or_unknown":
                path=CONTROL/name
                require(history.get(name)==sha(path),"HISTORICAL_MARKER_CHANGED")
                marker=read_json(path)
                require(marker.get("phase")=="COMMITTED"
                        and marker.get("source")=="15f35f844441d2f23b4524d9e05323749135f08d","HISTORY_NOT_TERMINAL")
                files=marker["plan"]["files"]
                require(len(files)==4 and {r["name"] for r in files}=={"entry","policy","profile","state"},
                        "HISTORICAL_PLAN_REJECTED")
                prior_state=json.loads(bytes.fromhex(next(r["before"] for r in files if r["name"]=="state")))
                preview=prior_state["tenantPilotActivationPrepared"]["preview"]
                restore=marker["qualification"]["restoreStartupRehearsal"]
                require(preview["backupBatch"]==row["batch"] and preview["backupReceiptSha256"]==receipt
                        and restore["backupReceiptSha256"]==receipt
                        and restore["state"]=="DUAL_TENANT_RC31_RESTORE_PASS"
                        and type(restore["tenantCount"]) is int and restore["tenantCount"]==2
                        and restore["gatewayStarted"] is False
                        and restore["schedulerStarted"] is False,"HISTORICAL_RESTORE_PROOF_REJECTED")
                historical_proofs[row["batch"]]={"reference":name,"referenceSha256":history[name],
                    "class":category,"restoreReceiptSha256":receipt}
            else:
                path=worker/name
                # RC31 enrollment authenticated the exact RC29 terminal journal.
                # RC32 ancestor map authenticates the unchanged RC31 marker.
                successor_name="pilot-rc31-upgrade-transition.json"
                successor_path=CONTROL/successor_name
                require(history.get(successor_name)==sha(successor_path),"HISTORICAL_MARKER_CHANGED")
                successor=read_json(successor_path)
                require(successor.get("phase")=="COMMITTED"
                        and successor.get("source")=="15f35f844441d2f23b4524d9e05323749135f08d",
                        "HISTORY_NOT_TERMINAL")
                private(path)
                reference_sha=sha(path)
                require(successor.get("incidentSha256")==reference_sha,"HISTORICAL_JOURNAL_CHANGED")
                old_journal=read_json(path)
                checkpoint=old_journal.get("checkpoint",{})
                require(old_journal.get("phase")=="PILOT_ACTIVE"
                        and old_journal.get("activationRun")=="49041908444"
                        and old_journal.get("candidateMayHaveStarted") is True
                        and old_journal.get("binding",{}).get("generation")=="active-pilot-rc29-v28"
                        and checkpoint.get("backupBatch")==row["batch"]
                        and checkpoint.get("backupReceiptSha256")==receipt,
                        "HISTORICAL_JOURNAL_PROOF_REJECTED")
                historical_proofs[row["batch"]]={"reference":name,"referenceSha256":reference_sha,
                    "class":category,"restoreReceiptSha256":receipt,
                    "authenticatedBy":successor_name,"authenticatedBySha256":history[successor_name],
                    "activationRun":"49041908444"}
            source=backup/row["batch"]
            selected.append((source,verify(source,guilds)))
        require({p.name for p,_ in selected}==set(expected),"EXACT_ARCHIVE_PAIR_MISSING")
        require(min(shutil.disk_usage(p).free for p in (backup,worker))>=MIN_FREE,"DISK_BUDGET")
        archive=ROOT/"rc33-backup-archive"
        protected_hashes={p:sha(p) for p in refs}
        # Existing archive manifests must remain byte-identical.
        for folder,digest in (
            ("rc27-backup-archive","c8009682b9e52787747bcc987be97ac606cdb990349c793b81284a8843e1ac30"),
            ("rc27-failed-prepare-archive","dd7ce30e114b5e8471fac3f70dac68e64bd701b573d51779b1f54fe0142efc5b"),
            ("rc28-backup-archive","70f59dd88296546680a62382a85707622d1294b36eb3467e01002dc7bc90de07"),
            ("rc29-backup-archive","68b985dddcf38128e4ad132f4235281b006e7f0ac117823255994ac6c9ce75c8"),
            ("rc31-backup-archive","aeb024e1f414da54c6398c9e4734051d1f36b36dc92bd80b0ecedc6481a02ff3"),
            ("rc32-backup-archive","fbf564d52568aa9ebea763a8a643d4c46a3b826e7121e8fbc050e94a7c8dec00")):
            directory=ROOT/folder
            info=directory.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid==0
                    and stat.S_IMODE(info.st_mode)==0o700,"PRIOR_ARCHIVE_CHANGED")
            path=directory/"manifest.json"
            info=path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and info.st_nlink==1
                    and sha(path)==digest,"PRIOR_ARCHIVE_CHANGED")
            protected_hashes[path]=digest
        manifest={"schemaVersion":1,"state":"RC33_ARCHIVE_MANIFEST_PREPARED",
            "sourceGeneration":GENERATION,"sourceController":policy["controllerCommit"],
            "batches":[{"batch":p.name,"originalPath":str(p),"archivePath":str(archive/p.name),
                        "receiptSha256":e["receiptSha256"],"snapshotSha256":e["snapshots"]}
                       for p,e in selected],
            "historicalReferences":historical_proofs,
            "historicalReferenceException":"tenant-pilot-6vus4xix",
            "reason":"Owner-confirmed exact RC29 historical pair. The RC31 ancestor marker reference is conservatively classified active_or_unknown; the sole exception is the verified before-state restore receipt after two subsequent successful generations. Preserve all legacy, current, prior and other unknown sets and original records.",
            "rehydration":"Separate owner-reviewed operation: verify hashes, capacity, original path absence, then restore exact directory under operation lock. Never restore into live databases automatically."}
        print(json.dumps({"state":"RC33_ARCHIVE_PREVIEW",
            "selected":[{"batch":p.name,"receiptSha256":e["receiptSha256"],"historicalReference":historical_proofs[p.name]["reference"]} for p,e in selected],
            "historicalReferenceException":"tenant-pilot-6vus4xix","activeBackups":18,"expectedActiveBackups":16,"deleted":0,"productionChanged":False},indent=2),flush=True)
        with open("/dev/tty","r") as terminal:
            print("Type exactly: ARCHIVE RC33 HISTORICAL RC29 PAIR INCLUDING RC31 MARKER REFERENCE",flush=True)
            require(terminal.readline().strip()=="ARCHIVE RC33 HISTORICAL RC29 PAIR INCLUDING RC31 MARKER REFERENCE","OWNER_APPROVAL_REQUIRED")
        require(all(sha(p)==h for p,h in protected_hashes.items()),"CHECKPOINT_CHANGED")
        require(len(list(backup.glob("tenant-pilot-*")))==18,"CAPACITY_CHANGED")
        require(not os.path.lexists(archive),"ARCHIVE_ALREADY_EXISTS_REVIEW_REQUIRED")
        # Recheck source paths and identities before creating a transaction.
        require(all(verify(p,guilds)==e for p,e in selected),"BACKUP_CHANGED")
        require(ROOT.stat().st_dev==backup.stat().st_dev,"UNSAFE_ARCHIVE")
        archive.mkdir(mode=0o700)
        fsync_dir(ROOT)
        st=archive.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700
                and st.st_dev==backup.stat().st_dev,"UNSAFE_ARCHIVE")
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
        moved=[]
        try:
            for path,evidence in selected:
                require(verify(path,guilds)==evidence,"BACKUP_CHANGED")
                destination=archive/path.name
                require(not os.path.lexists(destination),"ARCHIVE_COLLISION")
                os.rename(path,destination)
                moved.append((path,destination))
                require(verify(destination,guilds)==evidence,"ARCHIVE_INTEGRITY_FAILED")
                fsync_dir(archive)
                fsync_dir(backup)
            require(all(sha(p)==h for p,h in protected_hashes.items()),"CHECKPOINT_CHANGED")
            require(all(verify(backup/row["batch"],guilds)["receiptSha256"]==row["receiptSha256"]
                        for row in result if row["batch"] not in expected),
                "RETAINED_BACKUP_REJECTED")
            require(len(list(backup.glob("tenant-pilot-*")))==16,"CAPACITY_CHANGED")
            write_manifest({**manifest,"state":"RC33_ARCHIVE_MANIFEST_COMMITTED"})
        except BaseException:
            # Never claim committed on an interrupted move. Preserve the manifest.
            for source,destination in reversed(moved):
                require(not os.path.lexists(source),"ROLLBACK_COLLISION_REVIEW_REQUIRED")
                os.rename(destination,source)
            fsync_dir(archive)
            fsync_dir(backup)
            raise
        print(json.dumps({"state":"RC33_BACKUP_CAPACITY_READY",
            "archived":[{"batch":p.name,"receiptSha256":e["receiptSha256"]} for p,e in selected],
            "activeBackups":16,"freeSlots":4,"requiredFreeSlots":4,
            "archiveDirectory":str(archive),"manifestSha256":sha(archive/"manifest.json"),
            "integrity":"PASS","deleted":0,"gatewayChanged":False,"databaseChanged":False,
            "productionChanged":False},indent=2))

if __name__=="__main__":
    main()
