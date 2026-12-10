#!/usr/bin/env python3
"""Local-only dependency inventory. No env values, content, exports or live changes."""
import datetime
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

OUT = Path("/root/gamerhq-migration")
ACCOUNT = "gamerhq-staging-bridge"
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
CID = re.compile(r"[0-9a-f]{64}")
KNOWN = {"gamerhq-bot", "gamerhq-staging-bot", "amazon-affiliate-bot-1", "n8n", "traefik"}
LEGACY = {"gamerhq-bot-rc3"}

def query(args):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       text=True, timeout=45, check=True,
                       env={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","HOME":"/root"})
    return p.stdout

def decode(prefix, args, template):
    return json.loads(query(prefix + args + ["--format", template]))

def info(raw):
    # lstat only; don't open, follow or archive arbitrary sources.
    if not isinstance(raw, str) or not raw.startswith("/"):
        return {"kind":"invalid"}
    p = Path(raw)
    try:
        s = p.lstat()
    except OSError:
        return {"kind":"missing-or-inaccessible"}
    kinds = [(stat.S_ISDIR,"directory"), (stat.S_ISREG,"file"),
             (stat.S_ISSOCK,"socket"), (stat.S_ISLNK,"symlink"),
             (stat.S_ISCHR,"device"), (stat.S_ISBLK,"device")]
    return {"kind": next((label for test,label in kinds if test(s.st_mode)), "special"),
            "uid": s.st_uid, "gid": s.st_gid, "mode": oct(stat.S_IMODE(s.st_mode)),
            "sizeBytes": s.st_size}

def mount(m):
    # Paths and ownership are private metadata. No file contents or volume options.
    row = {k:m.get(k) for k in ("Type","Source","Destination","Name","Driver","Mode","RW","Propagation")}
    row["sourceInfo"] = info(row["Source"])
    k = row["sourceInfo"]["kind"]
    if k == "socket":
        row["migrationClass"] = "recreate-host-socket"
    elif row["Type"] == "volume":
        row["migrationClass"] = "volume-consistent-export-review"
    elif row["Type"] == "bind" and k in ("directory","file"):
        row["migrationClass"] = "bind-consistent-export-or-recreate-review"
    else:
        row["migrationClass"] = "manual-review"
    return row

def daemon(prefix, label):
    version = query(prefix + ["version","--format","{{.Server.Version}}"]).strip()
    start = sorted(query(prefix + ["ps","-aq","--no-trunc"]).split())
    if any(not CID.fullmatch(x) for x in start):
        raise ValueError("invalid container id")
    rows = []
    for cid in start:
        # Explicit projection: no Config.Env, Cmd, full labels, logs, network
        # addresses, credentials or application file contents in report.
        fields = [
            "{{json .Name}}","{{json .Image}}","{{json .State.Status}}",
            "{{json .HostConfig.RestartPolicy.Name}}","{{json .Mounts}}",
            '{{json (index .Config.Labels "com.docker.compose.project")}}',
            '{{json (index .Config.Labels "com.docker.compose.service")}}',
            '{{json (index .Config.Labels "com.docker.compose.project.working_dir")}}',
            '{{json (index .Config.Labels "com.docker.compose.project.config_files")}}',
            "{{json .HostConfig.PortBindings}}","{{json .HostConfig.NetworkMode}}",
            "{{json .HostConfig.Memory}}","{{json .Config.User}}",
        ]
        def read():
            raw = query(prefix + ["inspect","--format","\t".join(fields),cid])
            return [json.loads(v) for v in raw.rstrip("\n").split("\t")]
        first = read()
        nm, image, state, restart, mounts, project, service, workdir, configs, ports, network, memory, user = first
        if not IMAGE.fullmatch(image):
            raise ValueError("invalid image id")
        nm = nm.lstrip("/")
        cfg = [{"path": p,"info":info(p)} for p in (configs or "").split(",") if p]
        role = ("legacy-retain-evidence-do-not-start" if nm in LEGACY and state == "exited"
                else "known-review" if nm in KNOWN else "unknown-manual-review")
        row = {"name":nm,"imageId":image,"status":state,"restartPolicy":restart,
               "migrationRole":role,"mounts":[mount(m) for m in mounts or []],
               "composeProject":project,"composeService":service,"workingDir":workdir,
               "workingDirInfo":info(workdir),"composeFiles":cfg,
               "ports":ports,"networkMode":network,"memoryLimitBytes":memory,"containerUser":user}
        if first != read():
            raise ValueError("container changed during inspection")
        rows.append(row)
    volumes = sorted(query(prefix + ["volume","ls","-q"]).splitlines())
    networks = sorted(query(prefix + ["network","ls","--format","{{.Name}}"]).splitlines())
    if sorted(query(prefix + ["ps","-aq","--no-trunc"]).split()) != start:
        raise ValueError("container set changed")
    if sorted(query(prefix + ["volume","ls","-q"]).splitlines()) != volumes:
        raise ValueError("volume set changed")
    return {"daemon":label,"version":version,"containers":rows,"volumes":volumes,"networks":networks}

def private_dir():
    OUT.mkdir(mode=0o700,exist_ok=True)
    s = OUT.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or stat.S_IMODE(s.st_mode) != 0o700:
        raise ValueError("unsafe report directory; require root:root private mode 700")

def main():
    if os.geteuid() != 0:
        return 2
    os.umask(0o077)
    try:
        private_dir()
        uid = pwd.getpwnam(ACCOUNT).pw_uid
        rootful = daemon(["/usr/bin/docker","--host","unix:///var/run/docker.sock"],"rootful")
        rootless = daemon(["/usr/sbin/runuser","-u",ACCOUNT,"--","/usr/bin/env","-i",
                          "PATH=/usr/bin:/bin","HOME=/var/lib/gamerhq-staging-bridge",
                          "DOCKER_CONFIG=/etc/gamerhq-staging/docker-client",
                          "DOCKER_HOST=unix:///run/user/%d/docker.sock"%uid,"/usr/bin/docker"],"rootless")
        rows = rootful["containers"] + rootless["containers"]
        now = datetime.datetime.now(datetime.timezone.utc)
        record = {"schemaVersion":1,"purpose":"private-dependency-discovery",
                  "capturedUtc":now.isoformat(),"rootful":rootful,"rootless":rootless,
                  "exportReady":False,"snapshotConsistent":False,
                  "notes":["Owner-local metadata only, not a backup.",
                           "Review exact paths, Compose dependencies, scheduler/cron and user units separately.",
                           "Recreate sockets, host trust and machine-specific state; do not copy them.",
                           "Regenerate before final cutover; unknown dependencies require explicit review."]}
        raw = (json.dumps(record,indent=2,ensure_ascii=False)+"\n").encode()
        # Exclusive new report, never overwrite a previous inventory or follow a symlink.
        fd, report = tempfile.mkstemp(prefix="private-inventory-",suffix=".json",dir=OUT)
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        summary = {"state":"VPS_PRIVATE_DEPENDENCY_INVENTORY_COMPLETE",
                   "report":report,"reportSha256":hashlib.sha256(raw).hexdigest(),
                   "containers":len(rows),"running":sum(r["status"]=="running" for r in rows),
                   "stoppedLegacy":sum(r["migrationRole"].startswith("legacy") for r in rows),
                   "unknownContainers":sum(r["migrationRole"].startswith("unknown") for r in rows),
                   "namedVolumes":len(rootful["volumes"])+len(rootless["volumes"]),
                   "mountClasses":{},"services":[],"exportReady":False,"productionChanged":False}
        for r in rows:
            classes = {}
            for m in r["mounts"]:
                k = m["migrationClass"]
                classes[k] = classes.get(k,0)+1
                summary["mountClasses"][k] = summary["mountClasses"].get(k,0)+1
            summary["services"].append({"name":r["name"] if r["name"] in KNOWN|LEGACY else "[unclassified]",
                                        "status":r["status"],"migrationRole":r["migrationRole"],
                                        "mountClasses":classes,
                                        "composeFilesFound":sum(x["info"]["kind"]=="file" for x in r["composeFiles"]),
                                        "composeFilesListed":len(r["composeFiles"])})
        print(json.dumps(summary,indent=2))
        return 0
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print(json.dumps({"state":"VPS_PRIVATE_DEPENDENCY_INVENTORY_INCOMPLETE","exportReady":False,
                          "productionChanged":False,"reason":"Local path, Docker or consistency check failed. No export attempted."}))
        return 1

if __name__ == "__main__":
    sys.exit(main())
