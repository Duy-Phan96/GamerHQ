"""Archive only fully verified, unreferenced older Staging backup batches."""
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
BASELINE = "sha256:94ab6d3e4c4a563859ae7fd07ea3239d7da462f1e83b9d5a3634ec4a52e974a3"
GENERATION = "active-pilot-rc18-v17"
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
        journal = read_json(worker/"tenant-pilot-cutover-rc18-v17.json")
        require(profile.get("environment") == "staging" and Path(profile["workRoot"]) == worker
                and Path(profile["backupRoot"]) == ROOT/"backups", "STAGING_PROFILE_CHANGED")
        require(policy.get("controllerCommit") == "2900173c86ea5201ec2f9940d26a5307d30fd5a8"
                and policy.get("tenantPilotGeneration", {}).get("id") == GENERATION
                and state.get("pilotGeneration") == GENERATION and state.get("approvedImage") == BASELINE
                and state.get("recoveryRequired") is False and state.get("enabled") is True
                and journal.get("phase") == "PILOT_ACTIVE" and journal.get("activationRun") == "48510486875"
                and not os.path.lexists(worker/"access-revoked"), "ACTIVE_RC18_REQUIRED")
        prepared = state["tenantPilotActivationPrepared"]
        require(prepared.get("candidateImage") == BASELINE and journal.get("binding", {}).get("preparedSha256")
                == hashlib.sha256(json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                "CHECKPOINT_BINDING_CHANGED")
        guilds = [str(g) for g in policy["tenantPilot"]["guildIds"]]
        require(len(guilds)==2 and len(set(guilds))==2 and all(g.isdigit() for g in guilds), "COHORT_CHANGED")
        backup = ROOT/"backups"
        archive = ROOT/"rc19-backup-archive"
        require(backup.is_dir() and not backup.is_symlink() and not worker.is_symlink(), "UNSAFE_ROOT")
        require(min(shutil.disk_usage(p).free for p in (backup, worker)) >= MIN_FREE, "DISK_BUDGET")
        batches = list(backup.glob("tenant-pilot-*"))
        require(all(NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink() for p in batches), "UNSAFE_BATCH")
        batches.sort(key=lambda p: (p.stat().st_mtime_ns, p.name))
        needed = max(0, len(batches)-TARGET)
        # Retain active and immediate fallback checkpoints plus explicit
        # previously protected recovery batches and the two newest.
        protected = {p.name for p in batches[-2:]} | {
            "tenant-pilot-"+suffix for suffix in (
                "3a4qluhv", "3g8tyc91", "8jfi7bma", "j8092unv", "kl6dya9p", "ysn_96p6",
                "tqyd3kp2", "fwoy55q5"
            )
        }
        active_names = {
            "tenant-pilot-cutover-rc18-v17.json",
            "tenant-pilot-cutover-rc17-v16.json",
            "pilot-rc18-upgrade-transition.json",
            "pilot-rc17-upgrade-transition.json",
        }
        current_marker = read_json(CONTROL/"pilot-rc18-upgrade-transition.json")
        require(current_marker.get("phase") == "COMMITTED"
                and current_marker.get("source") == policy.get("controllerCommit"),
                "ACTIVE_TRANSITION_CHANGED")
        refs = set(worker.glob("*.json")) | set(CONTROL.glob("*.json")) | set((CONTROL/"settings").glob("*.json"))
        contents, historical = [], []
        # Older terminal journal references and committed transition
        # receipts are historical, not active rollback inputs. Never edit
        # them; keep unknown files and nonterminal operations protected.
        terminal = {"PILOT_ACTIVE", "PILOT_ROLLED_BACK", "PILOT_STOP_CANCELLED"}
        def is_historical(path, record):
            if path.name in active_names:
                return False
            if (path.parent == worker
                    and re.fullmatch(r"tenant-pilot-cutover-(?:rc[0-9]+-v[0-9]+|v[0-9]+)\.json", path.name)
                    and record.get("phase") in terminal):
                return True
            if (path.parent == CONTROL
                    and re.fullmatch(r"pilot-rc[0-9]+-upgrade-transition\.json", path.name)
                    and record.get("phase") == "COMMITTED"
                    and current_marker.get("ancestorSha256", {}).get(path.name) == sha(path)):
                return True
            return False
        for path in sorted(refs):
            record = read_json(path)
            require(isinstance(record, dict), "UNEXPECTED_CHECKPOINT_FORMAT")
            if is_historical(path, record):
                historical.append(path.name)
                continue
            raw = path.read_bytes()
            # Enrollment transition plans encode before/after state as hex.
            # Decode those entries for active/unknown records as well.
            expanded = [raw]
            plan = record.get("plan", {})
            if isinstance(plan, dict):
                for row in plan.get("files", []):
                    if isinstance(row, dict):
                        for key in ("before", "after"):
                            if isinstance(row.get(key), str):
                                expanded.append(bytes.fromhex(row[key]))
            contents.append((path.name, expanded))
        selected, skipped, exclusions = [], [], {}
        for batch in batches:
            reasons = []
            if batch.name in protected:
                reasons.append("EXPLICIT_OR_NEWEST")
            reasons.extend(name for name, bodies in contents if any(batch.name.encode() in raw for raw in bodies))
            if reasons:
                exclusions[batch.name] = sorted(set(reasons))
                continue
            try:
                evidence = verify(batch, guilds)
            except (OSError, RuntimeError, sqlite3.Error, ValueError, KeyError, TypeError):
                skipped.append(batch.name)
                continue
            reasons = [name for name, bodies in contents if any(evidence["receiptSha256"].encode() in raw for raw in bodies)]
            if reasons:
                exclusions[batch.name] = sorted(set(reasons))
                continue
            selected.append((batch, evidence))
        if len(selected) < needed:
            print(json.dumps({"state":"RC19_ARCHIVE_REVIEW_REQUIRED","activeBackups":len(batches),
                              "required":needed,"eligible":len(selected),
                              "eligibleBatches":[p.name for p,_ in selected],
                              "protectedBy":exclusions,"historicalRecords":historical,
                              "invalidOrUnverified":skipped,
                              "deleted":0,"productionChanged":False}, indent=2))
            raise SystemExit(1)
        selected = selected[:needed]
        if needed:
            if not os.path.lexists(archive):
                archive.mkdir(mode=0o700)
            st = archive.lstat()
            require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode)==0o700
                    and st.st_dev == backup.stat().st_dev, "UNSAFE_ARCHIVE")
            require(all(not os.path.lexists(archive/b.name) for b,_ in selected), "ARCHIVE_COLLISION")
            moved = []
            try:
                for batch,evidence in selected:
                    require(verify(batch,guilds)==evidence, "BACKUP_CHANGED")
                    dest = archive/batch.name
                    os.rename(batch,dest)
                    moved.append((batch,dest))
                    require(verify(dest,guilds)==evidence, "ARCHIVE_INTEGRITY_FAILED")
                fsync_dir(archive)
                fsync_dir(backup)
            except BaseException:
                for source,dest in reversed(moved):
                    os.rename(dest,source)
                fsync_dir(archive)
                fsync_dir(backup)
                raise
        remaining = len(list(backup.glob("tenant-pilot-*")))
        require(remaining == len(batches)-needed and remaining<=TARGET, "CAPACITY_CHANGED")
        print(json.dumps({"state":"RC19_BACKUP_CAPACITY_READY","archived":[{"batch":p.name,"receiptSha256":e["receiptSha256"]} for p,e in selected],
                          "activeBackups":remaining,"freeSlots":LIMIT-remaining,"requiredFreeSlots":4,
                          "archiveDirectory":str(archive),"integrity":"PASS","deleted":0,
                          "gatewayChanged":False,"databaseChanged":False,"productionChanged":False},indent=2))

if __name__ == "__main__":
    main()
