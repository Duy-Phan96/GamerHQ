"""Read-only RC33 backup reference inventory; never archive, delete or alter state."""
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
        print(json.dumps({"state":"RC33_ARCHIVE_REFERENCE_REVIEW","activeBackups":len(batches),
            "freeSlots":LIMIT-len(batches),"required":max(0,len(batches)-TARGET),"currentCheckpointsVerified":True,"priorCheckpointsVerified":True,
            "records":result,"readOnly":True,"archived":0,"deleted":0,"productionChanged":False},indent=2))

if __name__=="__main__":
    main()
