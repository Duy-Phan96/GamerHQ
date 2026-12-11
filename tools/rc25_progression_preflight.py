"""Read-only RC24 Progression inventory before the RC25 staging cutover."""
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import sqlite3
import stat
import subprocess
from contextlib import closing

ROOT = Path("/opt/gamerhq-staging")
CONTROL = Path("/etc/gamerhq-staging")
IMAGE = "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
CONTROLLER = "a8a1f8294ee6f2a42e232a27379726b451250171"
GENERATION = "active-pilot-rc24-v23"
HOST = "f5390dd15784a204049ec6a25b9f60001fc23a08"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_json(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 4*1024**2,
            "UNSAFE_CHECKPOINT_PATH")
    return json.loads(path.read_bytes())


def inspect(profile, uid):
    command = ["/usr/sbin/runuser", "-u", "gamerhq-staging-bridge", "--",
               "/usr/bin/env", "-i", "PATH=/usr/bin:/bin",
               f"XDG_RUNTIME_DIR=/run/user/{uid}",
               f"DOCKER_HOST=unix:///run/user/{uid}/docker.sock",
               "docker", "inspect", "gamerhq-staging-bot"]
    result = subprocess.run(command, capture_output=True, check=True, timeout=30)
    require(len(result.stdout) <= 262144, "CONTAINER_INSPECTION_REJECTED")
    rows = json.loads(result.stdout)
    require(isinstance(rows,list) and len(rows)==1, "CONTAINER_IDENTITY_REJECTED")
    row = rows[0]
    mounts = {(m["Source"],m["Destination"]) for m in row["Mounts"] if m["Type"]!="tmpfs"}
    labels = row["Config"]["Labels"]
    require(row["Name"]=="/gamerhq-staging-bot" and row["Image"]==IMAGE
            and labels.get("org.opencontainers.image.revision")==HOST
            and labels.get("com.docker.compose.project")=="gamerhq-staging"
            and row["State"]["Running"] is True and row["State"]["Health"]["Status"]=="healthy"
            and mounts=={(str(Path(profile["database"]).parent),"/app/runtime/data"),
                         (profile["backupRoot"],"/app/backups")},
            "ACTIVE_RC24_REQUIRED")
    return row["Id"]


def inventory(path, guild, secondary=False):
    require(path.resolve(strict=True)==path and path.is_file() and not path.is_symlink()
            and path.stat().st_nlink==1, "TENANT_PATH_REJECTED")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if secondary:
            require(db.execute("SELECT guild_id,ready FROM gamerhq_tenant_identity").fetchall()==[(guild,1)],
                    "TENANT_IDENTITY_REJECTED")
        flags=db.execute("SELECT installed,configured,enabled,version FROM skill_guild_state WHERE guild_id=? AND skill_id=?",
                         (guild,"progression")).fetchone()
        require(flags is None or all(v in (0,1) for v in flags[:3]), "LIFECYCLE_REJECTED")
        config_row=db.execute("SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?",
                              (guild,"progression","config.v1")).fetchone()
        config=json.loads(config_row[0]) if config_row else {}
        require(isinstance(config,dict), "PROGRESSION_CONFIG_REJECTED")
        rewards=config.get("rewards",[])
        require(isinstance(rewards,list), "PROGRESSION_CONFIG_REJECTED")
        role_ids=set()
        access_grants=0
        role_grants=0
        for reward in rewards:
            require(isinstance(reward,dict) and isinstance(reward.get("grants"),list),
                    "PROGRESSION_CONFIG_REJECTED")
            for grant in reward["grants"]:
                require(isinstance(grant,dict) and grant.get("type") in
                        {"role","channel_access","badge","title","announcement","xp_bonus"},
                        "PROGRESSION_CONFIG_REJECTED")
                if grant["type"] in ("role","channel_access"):
                    role=int(grant["roleId"])
                    require(role>0,"PROGRESSION_CONFIG_REJECTED")
                    role_ids.add(role)
                    role_grants+=1
                    access_grants+=int(grant["type"]=="channel_access")
        members=0
        claimed=0
        owned=0
        owned_ids=set()
        pending=0
        for (raw,) in db.execute("SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key GLOB ?",
                                 (guild,"progression","member.v1:*")):
            value=json.loads(raw)
            require(isinstance(value,dict),"PROGRESSION_MEMBER_STATE_REJECTED")
            members+=1
            claims=value.get("claimedRewards",[])
            roles=value.get("ownedRoleGrants",[])
            require(isinstance(claims,list) and isinstance(roles,list),"PROGRESSION_MEMBER_STATE_REJECTED")
            claimed+=len(claims)
            owned+=len(roles)
            for item in roles:
                require(isinstance(item,str) and ":" in item,"PROGRESSION_MEMBER_STATE_REJECTED")
                role=int(item.rsplit(":",1)[1])
                require(role>0,"PROGRESSION_MEMBER_STATE_REJECTED")
                owned_ids.add(role)
            pending+=bool(value.get("pendingRewards"))
        epoch=db.execute("SELECT value FROM settings WHERE key=?",("progression_event_completion_not_before:"+str(guild),)).fetchone()
        return {"installed":bool(flags and flags[0]),"configured":bool(flags and flags[1]),
                "enabled":bool(flags and flags[2]),"persistedVersion":flags[3] if flags else None,
                "configPresent":config_row is not None,"rewardCount":len(rewards),
                "roleGrantCount":role_grants,"channelAccessGrantCount":access_grants,
                "configuredRoleCount":len(role_ids),"memberStateCount":members,
                "claimedRewardCount":claimed,"ownedRoleGrantCount":owned,
                "ownedRoleCount":len(owned_ids),"membersWithPendingRewards":pending,
                "completionEpochPresent":epoch is not None,
                "roleAndHolderReviewRequired":bool(role_ids or owned_ids or pending or claimed)}


def main():
    require(os.geteuid()==0,"ROOT_REQUIRED")
    uid=pwd.getpwnam("gamerhq-staging-bridge").pw_uid
    worker=ROOT/"worker"
    with os.fdopen(os.open(worker/"operation.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as lock:
        info=os.fstat(lock.fileno())
        require(info.st_uid==uid and stat.S_ISREG(info.st_mode) and info.st_nlink==1
                and stat.S_IMODE(info.st_mode)==0o600,"OPERATION_LOCK_REJECTED")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        profile=read_json(CONTROL/"settings/profile.json")
        policy=read_json(CONTROL/"automation-policy.json")
        state=read_json(worker/"automation-state.json")
        journal=read_json(worker/"tenant-pilot-cutover-rc24-v23.json")
        cohort=policy["tenantPilot"]
        guilds=cohort["guildIds"]
        require(profile["environment"]=="staging" and profile["workRoot"]==str(worker)
                and profile["backupRoot"]==str(ROOT/"backups")
                and profile["container"]=="gamerhq-staging-bot"
                and policy["controllerCommit"]==CONTROLLER
                and policy["tenantPilotGeneration"]["id"]==GENERATION
                and state["pilotGeneration"]==GENERATION and state["approvedImage"]==IMAGE
                and state["recoveryRequired"] is False and state["enabled"] is True
                and journal["phase"]=="PILOT_ACTIVE" and journal["activationRun"]=="48848254671"
                and len(guilds)==2 and len(set(guilds))==2
                and all(isinstance(g,str) and re.fullmatch("[1-9][0-9]{14,21}",g) for g in guilds)
                and profile["stagingGuildId"]==guilds[0]
                and profile["productionGuildId"] not in guilds
                and profile["stagingBotId"]==cohort["applicationId"]
                and profile["productionBotId"]!=cohort["applicationId"],
                "ACTIVE_RC24_REQUIRED")
        path=Path(profile["database"])
        require(path.is_absolute() and path.resolve(strict=True)==path
                and ROOT in path.parents and path.name=="gamerhq.db"
                and not (path.parent/"tenants").is_symlink(),"TENANT_PATH_REJECTED")
        before=inspect(profile,uid)
        records=[]
        for index,guild in enumerate(guilds):
            source=path if index==0 else path.parent/"tenants"/(guild+".sqlite")
            records.append({"tenant":"Staging" if index==0 else "Servertest",
                            **inventory(source,int(guild),secondary=bool(index))})
        require(inspect(profile,uid)==before,"CONTAINER_IDENTITY_CHANGED")
    print(json.dumps({"state":"RC25_PROGRESSION_READ_ONLY_INVENTORY","baselineGeneration":GENERATION,
                      "tenants":records,"readOnly":True,"databaseWrites":False,
                      "discordRequests":0,"gatewayChanged":False,"productionChanged":False,
                      "liveRolePermissionReviewComplete":False},indent=2))


if __name__=="__main__":
    try:
        main()
    except Exception as error:
        # Never disclose raw SQLite, profile, role, guild or Docker data.
        code=error.args[0] if error.args else None
        print(json.dumps({"state":"RC25_PROGRESSION_INVENTORY_REJECTED",
                          "reason":code if isinstance(code,str) and re.fullmatch("[A-Z_]{3,64}",code)
                          else "REVIEW_REQUIRED","productionChanged":False}))
        raise SystemExit(1) from None
