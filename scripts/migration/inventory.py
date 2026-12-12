#!/usr/bin/env python3
"""Read-only, secret-minimized host inventory; never an authoritative export."""
import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys

SCHEMA = 1
ROOT = pathlib.Path("/opt")
ACCOUNT = "gamerhq-staging-bridge"
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,255}$")
IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")

def name(value):
    return value if isinstance(value, str) and SAFE_NAME.fullmatch(value) else "[redacted]"

def run(args, timeout=20):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root"})
        return p.stdout if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None

def docker_json(prefix, args):
    out = run(prefix + args, timeout=45)
    if out is None:
        raise ValueError("DOCKER_QUERY_FAILED")
    return json.loads(out)

def path_class(source):
    # Do not publish arbitrary host paths, usernames or domain names.
    for prefix, tag in [
        ("/opt/gamerhq-staging/", "staging"),
        ("/opt/gamerhq/", "production"),
        ("/opt/amazon-affiliate/", "amazon"),
        ("/opt/hostedapps/", "hostedapps"),
        ("/var/lib/docker/volumes/", "rootful-volume"),
        ("/var/lib/gamerhq-staging-bridge/", "rootless-home"),
        ("/etc/", "etc"),
        ("/run/", "runtime"),
    ]:
        if source.startswith(prefix):
            return tag
    return "other"

def daemon(prefix):
    result = {"available": False, "complete": False, "containers": [], "volumes": [], "errors": []}
    version = run(prefix + ["version", "--format", "{{.Server.Version}}"])
    if version is None:
        result["errors"].append("DAEMON_UNAVAILABLE")
        return result
    result.update(available=True, version=name(version.strip()))
    try:
        ids = run(prefix + ["ps", "-aq", "--no-trunc"])
        if ids is None:
            raise ValueError("CONTAINER_LIST_FAILED")
        start = sorted(ids.split())
        if any(not re.fullmatch(r"[a-f0-9]{64}", i) for i in start):
            raise ValueError("INVALID_CONTAINER_ID")
        for cid in start:
            # Go template projects only necessary metadata; never request Env,
            # Cmd, labels wholesale, raw inspect, network addresses or logs.
            fields = [
                "{{json .Name}}", "{{json .Image}}", "{{json .State.Status}}",
                "{{json .State.Health}}", "{{json .HostConfig.Memory}}",
                "{{json .HostConfig.RestartPolicy.Name}}",
                "{{json .Mounts}}",
                '{{json (index .Config.Labels "com.docker.compose.project")}}',
                '{{json (index .Config.Labels "com.docker.compose.service")}}',
            ]
            # Health logs and mount paths remain local and are immediately projected.
            # Select Health.Status instead of Health object to avoid log contents.
            fields[3] = '{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}}'
            out = run(prefix + ["inspect", "--format", "\t".join(fields), cid])
            if out is None:
                raise ValueError("CONTAINER_INSPECT_FAILED")
            nm, im, state, health, mem, restart, mounts, project, service = [
                json.loads(x) for x in out.rstrip("\n").split("\t")]
            if not IMAGE_ID.fullmatch(im):
                raise ValueError("INVALID_IMAGE_ID")
            safe_mounts = []
            for mount in mounts or []:
                safe_mounts.append({"type": name(mount.get("Type")),
                                    "sourceClass": path_class(mount.get("Source") or ""),
                                    "writable": bool(mount.get("RW")),
                                    "volume": name(mount["Name"]) if mount.get("Name") else None})
            result["containers"].append({"name": name(nm.lstrip("/")), "imageId": im,
                                         "status": name(state), "health": name(health) if health else None,
                                         "memoryLimitBytes": mem, "restartPolicy": name(restart),
                                         "composeProject": name(project) if project else None,
                                         "composeService": name(service) if service else None,
                                         "mounts": safe_mounts})
        volumes = run(prefix + ["volume", "ls", "-q"])
        if volumes is None:
            raise ValueError("VOLUME_LIST_FAILED")
        result["volumes"] = [name(x) for x in sorted(volumes.splitlines())]
        end = run(prefix + ["ps", "-aq", "--no-trunc"])
        if end is None or sorted(end.split()) != start:
            raise ValueError("CONTAINER_SET_CHANGED")
        result["complete"] = True
    except (ValueError, KeyError, TypeError, AttributeError):
        result["errors"].append("INVENTORY_INCOMPLETE_OR_CHANGED")
    return result

def memory():
    values = {}
    for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        if key in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
            values[key + "KiB"] = int(value.split()[0])
    return values

def os_release():
    # Parse only public OS metadata; never source this file.
    out = {}
    for line in pathlib.Path("/etc/os-release").read_text().splitlines():
        k, sep, v = line.partition("=")
        if sep and k in {"ID", "VERSION_ID"}:
            out[k] = name(v.strip('"'))
    return out

def checkout(path, user):
    if not (path / ".git").exists():
        return {"present": False}
    args = ["/usr/sbin/runuser", "-u", user, "--", "/usr/bin/git", "-C", str(path)]
    commit = run(args + ["rev-parse", "HEAD"])
    dirty = run(args + ["status", "--porcelain", "--untracked-files=normal"])
    return {"present": True, "commit": commit.strip() if commit and COMMIT.fullmatch(commit.strip()) else None,
            "clean": not bool(dirty.strip()) if dirty is not None else None}

def report():
    import pwd
    start = datetime.datetime.now(datetime.timezone.utc).isoformat()
    rootful = daemon(["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"])
    try:
        uid = pwd.getpwnam(ACCOUNT).pw_uid
        rootless = daemon(["/usr/sbin/runuser", "-u", ACCOUNT, "--", "/usr/bin/env", "-i",
                           "PATH=/usr/bin:/bin", "HOME=/var/lib/gamerhq-staging-bridge",
                           "DOCKER_CONFIG=/etc/gamerhq-staging/docker-client",
                           "DOCKER_HOST=unix:///run/user/%d/docker.sock" % uid, "/usr/bin/docker"])
    except KeyError:
        rootless = {"available": False, "complete": False, "errors": ["STAGING_ACCOUNT_MISSING"]}
    units = run(["systemctl", "list-units", "--type=service", "--state=running",
                 "--plain", "--no-legend", "--no-pager"])
    timers = run(["systemctl", "list-unit-files", "--type=timer", "--no-legend", "--no-pager"])
    disk = shutil.disk_usage("/")
    roots = []
    for p in sorted(ROOT.iterdir()):
        info = p.lstat()
        roots.append({"name": name(p.name), "directory": stat.S_ISDIR(info.st_mode),
                      "symlink": stat.S_ISLNK(info.st_mode)})
    prod = checkout(ROOT / "gamerhq/app", "gamerhq")
    return {
        "schemaVersion": SCHEMA, "purpose": "discovery-only", "capturedFromUtc": start,
        "capturedUntilUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "host": {"os": os_release(), "architecture": os.uname().machine,
                 "kernel": os.uname().release, "logicalCpuCount": os.cpu_count(),
                 "memory": memory(), "diskBytes": dict(zip(("total", "used", "free"), disk)),
                 "cgroupV2": pathlib.Path("/sys/fs/cgroup/cgroup.controllers").is_file()},
        "rootful": rootful, "rootless": rootless, "productionCheckout": prod,
        "optEntries": roots,
        "runningServiceUnits": [name(line.split()[0]) for line in (units or "").splitlines() if line.split()],
        "timerUnitNames": [name(line.split()[0]) for line in (timers or "").splitlines()
                           if line.split() and line.split()[0].endswith(".timer")],
        "complete": bool(rootful["complete"] and rootless["complete"] and units is not None and timers is not None
                         and prod.get("commit") and prod.get("clean") is not None),
        "snapshotConsistent": False, "exportReady": False, "productionChanged": False,
        "notes": ["Point-in-time discovery, not a backup or restore manifest.",
                  "Application data, private configuration, mounts and all dependencies need a separate owner-local inventory.",
                  "Regenerate after changes and immediately before migration."],
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if os.geteuid() != 0:
        print(json.dumps({"state": "INVENTORY_ROOT_REQUIRED", "productionChanged": False}))
        return 2
    try:
        data = report()
    except (OSError, ValueError, KeyError):
        print(json.dumps({"state": "INVENTORY_FAILED", "productionChanged": False}))
        return 1
    data["state"] = "VPS_DISCOVERY_COMPLETE" if data["complete"] else "VPS_DISCOVERY_INCOMPLETE"
    print(json.dumps(data, indent=2))
    return 0 if data["complete"] else 1

if __name__ == "__main__":
    sys.exit(main())
