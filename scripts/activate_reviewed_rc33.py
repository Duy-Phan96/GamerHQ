#!/usr/bin/env python3
"""Owner-invoked RC24 -> RC33 Production switch. DRAFT until independently reviewed.

Narrow successor of update-reviewed-image.sh for exactly one image pair and two
reviewed Skill changes. Never builds, pulls, migrates or restores a database,
changes configuration, or runs twice. Python 3.9+ standard library only.

  check TARGET             every gate and an online rehearsal; no downtime
  activate TARGET PHRASE   the same gates, then the single switch
  recover                  return to RC24, only if RC33 never may have started
  rollback PHRASE          faulty RC33: RC24 with the backup taken at the stop
  status                   print the recorded phases

Until RC33 may have started, a failure returns to the untouched RC24 container.
After that point nothing is rolled back automatically: the database may have
been written by RC33. The owner then chooses rollback, which restores the exact
image and backup pair rehearsed during the stop, loses later changes and keeps
the RC33 database as evidence. The private journal decides, never an assumption.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path("/opt/gamerhq")
OLD = "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
NEW = "sha256:3631517490007141a87da56a1d7fa9521952c3f33bb157178244b6b646d78424"
OLD_MAIN = "cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce"
SOURCE = "de5ad4f6be004494e6b20d4da11b18260c8c9613"
NEW_VERSION = "1.0.0-beta.2-rc33"
ORIGIN = "https://github.com/Duy-Phan96/GamerHQ.git"
OLD_SKILLS = ("0.1.7", "0.2.0")
NEW_SKILLS = ("0.1.12", "0.3.0")
PHRASE = "APPROVE RC33 PRODUCTION ACTIVATION"
ROLLBACK_PHRASE = "RETURN TO RC24 WITH THE STOP BACKUP"
SELF = "scripts/activate_reviewed_rc33.py"
PROBE_PATH = "scripts/rc33_restore_probe.py"
# Byte identity of the probe that passed the online qualification (#503).
PROBE_SHA256 = "dbd51aea48736524251c30fb7956f403e56c78f2e91ae05004d065f78f99941d"
PROBE_TAIL = """
try:
    exec(compile(source,'<rc33-restore-probe>','exec'),globals())
except Exception as exc:
    frames=[f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename=='<rc33-restore-probe>']
    print(json.dumps({'state':'PROBE_REJECTED','exceptionType':type(exc).__name__,'probeLines':frames}),flush=True)
    raise SystemExit(1) from None
"""
CONTAINER, SERVICE, PROJECT, LOCAL = "gamerhq-bot", "gamerhq", "app", "gamerhq-bot:local"
LABEL = "com.docker.compose."
MAX_DB = 256 * 1024 ** 2
MIN_FREE = 4 * 1024 ** 3
HEALTH_WAIT = 240
SETTLE = 45
# Children inherit the lock: if this process dies during a Compose command, no
# recovery can start before that command has really ended.
LOCK_FDS = []
# Everything that enters the image; the approved main must equal its source.
BUILD_INPUTS = ("Dockerfile .dockerignore requirements.txt requirements.lock requirements-skills.lock "
                ".env.example bot.py config.py release_info.py VERSION CHANGELOG.md cogs skill_runtime hosts "
                "skills services database tools data/games_seed.json data/game_catalog_expansion.json").split()
PRESTART = ("STOPPING", "CHECKPOINTED", "SOURCE", "TAGGING")
POSTSTART = ("CANDIDATE_MAY_HAVE_STARTED", "VERIFYING")
ROLLBACK = ("ROLLING_BACK", "DATABASE_RESTORED")
TERMINAL = ("ACTIVE", "RECOVERED_PRESTART", "ROLLED_BACK_RC24")
PAYLOAD = """
import json
from hashlib import sha256
from importlib.metadata import distribution
out={}
for n in ("gamerhq-skill-sdk","gamerhq-skill-awin-affiliate","gamerhq-skill-recurring-posts"):
    d=distribution(n); r={}
    for f in d.files:
        s=str(f)
        if "__pycache__" in s or s.endswith((".pyc","/RECORD")): continue
        r[s]=sha256(d.locate_file(f).read_bytes()).hexdigest()
    assert r
    out[n]=[d.version,r]
print(json.dumps(out,sort_keys=True))
"""
IDENTITY = ("from pathlib import Path; "
            "print(Path('/app/BUILD_COMMIT').read_text().strip(), Path('/app/VERSION').read_text().strip())")


class Rejected(RuntimeError):
    """Carries a fixed reason code, never command output or private values."""


def require(ok, code):
    if not ok:
        raise Rejected(code)


def say(text):
    # A lost SSH session must not turn a progress line into a failure.
    with contextlib.suppress(OSError, ValueError):
        print(text, flush=True)


def run(argv, code, *, data=None, stdin=None, timeout=180):
    # A separate session keeps Ctrl-C or a hangup away from docker/compose;
    # this process finishes the current step and then decides.
    try:
        done = subprocess.run(argv, input=data, stdin=stdin if data is None else None,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=timeout, start_new_session=True, check=False,
                              pass_fds=tuple(LOCK_FDS))
    except (OSError, subprocess.SubprocessError):
        raise Rejected(code) from None
    require(done.returncode == 0, code)
    return done.stdout


def text(argv, code, **kwargs):
    return run(argv, code, **kwargs).decode().strip()


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git(*args, code="CHECKOUT_REJECTED"):
    return run(["runuser", "-u", "gamerhq", "--", "git", "-C", str(ROOT / "app"), *args], code)


def compose(*args):
    app = ROOT / "app"
    return ["docker", "compose", "--project-name", PROJECT, "--project-directory", str(app),
            "--file", str(app / "compose.yaml"), *args]


def offline(image, *extra):
    return ["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none", "--read-only",
            "--no-healthcheck", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001", "--memory", "768m",
            "--pids-limit", "64", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=640m,mode=1777",
            *extra, "--entrypoint", "python", image]


def image_id(name, code):
    return text(["docker", "image", "inspect", "--format", "{{.Id}}", name], code)


def inspect(code="CONTAINER_REJECTED"):
    try:
        return json.loads(run(["docker", "inspect", CONTAINER], code))[0]
    except (ValueError, IndexError):
        raise Rejected(code) from None


def health(data):
    return (data["State"].get("Health") or {}).get("Status")


def binding(data, image):
    """The one container of the existing Production Compose project."""
    labels = data["Config"].get("Labels") or {}
    app = ROOT / "app"
    require(data["Image"] == image, "IMAGE_IDENTITY")
    require({key: labels.get(LABEL + key) for key in
             ("project", "service", "oneoff", "project.working_dir", "project.config_files")} ==
            {"project": PROJECT, "service": SERVICE, "oneoff": "False",
             "project.working_dir": str(app), "project.config_files": str(app / "compose.yaml")},
            "COMPOSE_BINDING")
    require({(m["Source"], m["Destination"], m["RW"]) for m in data["Mounts"]} ==
            {(str(ROOT / "data"), "/app/runtime/data", True), (str(ROOT / "backups"), "/app/backups", True)},
            "MOUNTS_CHANGED")
    ids = text(["docker", "ps", "-aq", "--no-trunc", "--filter", "label=" + LABEL + "service=" + SERVICE],
               "CONTAINER_LIST").split()
    require(ids == [data["Id"]], "SECOND_INSTANCE")
    for other in (OLD, NEW):
        running = text(["docker", "ps", "-q", "--no-trunc", "--filter", "ancestor=" + other], "CONTAINER_LIST").split()
        require(set(running) <= {data["Id"]}, "SECOND_INSTANCE")
    return labels.get(LABEL + "config-hash")


def configuration():
    """Resolved Compose values stay in memory; only digests are compared."""
    raw = run(compose("config", "--format", "json"), "COMPOSE_CONFIG")
    service = json.loads(raw)["services"][SERVICE]
    values = service["environment"]
    require(service.get("image") == LOCAL and service.get("container_name") == CONTAINER
            and isinstance(values, dict) and all(isinstance(v, str) for v in values.values())
            and values.get("GAMERHQ_DB_PATH") == "/app/runtime/data/gamerhq.db"
            and not any(v for k, v in values.items() if k.startswith("GAMERHQ_STAGING_")),
            "COMPOSE_CONFIG")
    parts = text(compose("config", "--hash", SERVICE), "COMPOSE_CONFIG").split()
    require(len(parts) == 2 and parts[0] == SERVICE, "COMPOSE_CONFIG")
    return values, parts[1], hashlib.sha256(raw).hexdigest(), sha(ROOT / ".env")


def expected_inventory(event, xp):
    versions = {"awin-affiliate": "0.9.3", "event-manager": event, "xp-progression": xp, "recurring-posts": "1.2.3"}
    packages = {"gamerhq-skill-" + key: value for key, value in versions.items()}
    entries = {("progression" if key == "xp-progression" else key):
               ["gamerhq-skill-" + key, value, "gamerhq_skill_" + key.replace("-", "_") + ":create_skill"]
               for key, value in versions.items()}
    return {"packages": {**packages, "gamerhq-skill-sdk": "0.3.3"}, "entries": entries}


def probe_program(inner):
    program = "import json,sys,traceback\nsource=" + json.dumps(inner.decode()) + PROBE_TAIL
    require(hashlib.sha256(program.encode()).hexdigest() == PROBE_SHA256, "PROBE_IDENTITY")
    return program


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    """Append-only, fsynced phases of one attempt; readable after any crash."""

    def __init__(self):
        self.folder = ROOT / "rc33-activation"
        self.path = self.folder / "journal.jsonl"

    def rows(self):
        if not os.path.lexists(self.folder):
            return []
        for path, kind in ((self.folder, stat.S_ISDIR), (self.path, stat.S_ISREG)):
            if path == self.path and not os.path.lexists(path):
                return []
            info = path.lstat()
            require(kind(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
                    "JOURNAL_REJECTED")
        try:
            rows = [json.loads(line) for line in self.path.read_text().splitlines()]
            known = PRESTART + POSTSTART + ROLLBACK + TERMINAL
            require(rows and all(row["phase"] in known for row in rows), "JOURNAL_REJECTED")
        except (ValueError, KeyError, TypeError):
            # A torn line means the last phase is unknown: never guess.
            raise Rejected("JOURNAL_REJECTED") from None
        return rows

    def phase(self):
        rows = self.rows()
        return rows[-1]["phase"] if rows else None

    def write(self, phase, **facts):
        self.folder.mkdir(mode=0o700, exist_ok=True)
        row = {"phase": phase, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **facts}
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            data = (json.dumps(row, sort_keys=True) + "\n").encode()
            require(os.write(fd, data) == len(data), "JOURNAL_WRITE")
            os.fsync(fd)
        finally:
            os.close(fd)
        for folder in (self.folder, ROOT):
            sync(folder)
        say("PHASE " + phase)


class Signals:
    """Remember a request to stop; act on it only between complete steps."""
    caught = False

    def __enter__(self):
        self.previous = {s: signal.signal(s, self.note) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        return self

    def note(self, *_):
        self.caught = True

    def __exit__(self, *_):
        for number, handler in self.previous.items():
            signal.signal(number, handler)

    def boundary(self):
        require(not self.caught, "INTERRUPTED")


@contextlib.contextmanager
def maintenance_lock():
    try:
        fd = os.open(ROOT / ".maintenance.lock", os.O_RDWR | os.O_NOFOLLOW)
    except OSError:
        raise Rejected("LOCK_REJECTED") from None
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "LOCK_REJECTED")
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Rejected("MAINTENANCE_LOCK_BUSY") from None
        LOCK_FDS[:] = [stream.fileno()]
        try:
            yield
        finally:
            LOCK_FDS.clear()


class Activation:
    def __init__(self, target, signals):
        require(re.fullmatch(r"[0-9a-f]{40}", target) is not None, "TARGET_REJECTED")
        self.target, self.signals, self.journal = target, signals, Journal()
        self.stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())

    # -- gates; nothing here changes the running service ---------------------
    def checkout(self):
        head = git("rev-parse", "HEAD").decode().strip()
        require(head in (OLD_MAIN, self.target) and git("branch", "--show-current").decode().strip() == "main"
                and not git("status", "--porcelain").strip(), "CHECKOUT_CHANGED")
        return head

    def source_gate(self):
        require(git("remote", "get-url", "origin").decode().strip() == ORIGIN, "ORIGIN_CHANGED")
        self.checkout()
        git("fetch", "origin", "main", code="FETCH_FAILED")
        require(git("rev-parse", "origin/main").decode().strip() == self.target, "TARGET_IS_NOT_MAIN")
        git("merge-base", "--is-ancestor", OLD_MAIN, self.target, code="NOT_FAST_FORWARD")
        git("merge-base", "--is-ancestor", SOURCE, self.target, code="SOURCE_NOT_IN_MAIN")
        git("diff", "--quiet", OLD_MAIN, self.target, "--", "compose.yaml", code="COMPOSE_SOURCE_CHANGED")
        git("diff", "--quiet", SOURCE, self.target, "--", *BUILD_INPUTS, code="BUILD_INPUTS_CHANGED")
        # What runs here must be what was reviewed and merged.
        require(git("show", self.target + ":" + SELF, code="SCRIPT_NOT_IN_MAIN") == Path(__file__).read_bytes(),
                "SCRIPT_DIFFERS_FROM_MAIN")
        self.probe = probe_program(git("show", self.target + ":" + PROBE_PATH, code="PROBE_IDENTITY"))

    def host_gate(self):
        require(not any(key.startswith("COMPOSE_") for key in os.environ), "COMPOSE_OVERRIDE")
        app = ROOT / "app"
        require(not any(p.name != "compose.yaml" for pattern in ("compose*.y*ml", "docker-compose*.y*ml")
                        for p in app.glob(pattern)), "COMPOSE_OVERRIDE")
        info = (ROOT / ".env").lstat()
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600, "ENV_FILE_REJECTED")
        for name in ("data", "backups"):
            info = (ROOT / name).lstat()
            # A later rollback keeps the RC33 file by link and rename.
            require(stat.S_ISDIR(info.st_mode) and info.st_dev == ROOT.lstat().st_dev, "STORAGE_REJECTED")
        info = (ROOT / "data" / "gamerhq.db").lstat()
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_DB, "DATABASE_REJECTED")
        require(shutil.disk_usage(ROOT).free >= MIN_FREE, "DISK_SPACE")

    def live_gate(self):
        data = inspect()
        require(data["State"]["Running"] is True and health(data) == "healthy", "PRODUCTION_NOT_HEALTHY")
        recorded = binding(data, OLD)
        require(image_id(LOCAL, "IMAGE_MISSING") == OLD, "LOCAL_TAG_CHANGED")
        self.values, self.config_hash, self.config_digest, self.env_digest = configuration()
        require(recorded == self.config_hash, "CONFIG_DIFFERS_FROM_CONTAINER")
        running = dict(item.split("=", 1) for item in data["Config"]["Env"])
        require(all(running.get(k) == v for k, v in self.values.items()), "CONFIG_DIFFERS_FROM_CONTAINER")
        self.container, self.started = data["Id"], data["State"]["StartedAt"]

    def image_gate(self):
        for image in (OLD, NEW):
            require(image_id(image, "IMAGE_MISSING") == image, "IMAGE_MISSING")
        require(text(offline(NEW) + ["-I", "-B", "-c", IDENTITY], "IMAGE_IDENTITY") == SOURCE + " " + NEW_VERSION,
                "IMAGE_IDENTITY")
        payloads = []
        for image, skills in ((OLD, OLD_SKILLS), (NEW, NEW_SKILLS)):
            require(self.inventory(offline(image)) == expected_inventory(*skills), "SKILL_INVENTORY")
            run(offline(image) + ["-m", "pip", "check"], "PACKAGE_DEPENDENCIES")
            payloads.append(run(offline(image) + ["-I", "-B", "-c", PAYLOAD], "UNCHANGED_PAYLOADS"))
        require(payloads[0] == payloads[1], "UNCHANGED_PAYLOADS")

    @staticmethod
    def inventory(prefix):
        raw = run(prefix + ["-m", "tools.production_reviewed_update", "inventory"], "SKILL_INVENTORY")
        try:
            return json.loads(raw)
        except ValueError:
            raise Rejected("SKILL_INVENTORY") from None

    def unchanged(self):
        require(configuration()[1:] == (self.config_hash, self.config_digest, self.env_digest), "CONFIG_CHANGED")

    # -- backup and dual restore ----------------------------------------------
    def backup(self, kind):
        name = "gamerhq-rc33-%s-%s.db" % (kind, self.stamp)
        mounts = ["-v", "%s:/app/runtime/data:ro,z" % (ROOT / "data"), "-v", "%s:/app/backups:z" % (ROOT / "backups")]
        # Existing reviewed tool: exclusive name, SQLite backup API, integrity.
        run(offline(OLD, *mounts) + ["-m", "tools.backup_database", "--source", "/app/runtime/data/gamerhq.db",
                                     "/app/backups/" + name], "BACKUP_FAILED")
        path = ROOT / "backups" / name
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_DB, "BACKUP_FAILED")
        sync(path)
        return path, sha(path)

    def rehearse(self, path, digest):
        for image, skills in ((OLD, OLD_SKILLS), (NEW, NEW_SKILLS)):
            code = "RESTORE_REJECTED_" + ("RC24" if image == OLD else "RC33")
            # Private values and the copy travel in a pipe; the copy is tmpfs-only.
            with tempfile.TemporaryFile(dir=self.private()) as feed:
                feed.write(json.dumps(self.values, separators=(",", ":")).encode() + b"\n")
                with open(path, "rb") as stream:
                    shutil.copyfileobj(stream, feed, 1024 * 1024)
                feed.seek(0)
                raw = run(offline(image) + ["-I", "-B", "-c", self.probe, *skills], code, stdin=feed)
            try:
                proof = json.loads(raw)
            except ValueError:
                raise Rejected(code) from None
            require(proof == {"state": "PASS", "version": skills[0], "progressionVersion": skills[1],
                              "eventStatePreserved": True, "progressionStatePreserved": True,
                              "gatewayStarted": False, "schedulerStarted": False}, code)
            require(sha(path) == digest, "BACKUP_CHANGED")

    @staticmethod
    def private():
        folder = ROOT / "rc33-activation"
        folder.mkdir(mode=0o700, exist_ok=True)
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077 and info.st_uid == os.geteuid(),
                "JOURNAL_REJECTED")
        return folder

    def check(self):
        phase = self.journal.phase()
        require(phase != "ACTIVE", "ALREADY_ACTIVE")
        require(phase != "ROLLED_BACK_RC24", "ROLLED_BACK_NEW_REVIEW_REQUIRED")
        require(phase in (None, "RECOVERED_PRESTART"), "UNFINISHED_ATTEMPT")
        for name in ("host_gate", "source_gate", "live_gate", "image_gate"):
            getattr(self, name)()
            say("PASS " + name)
            self.signals.boundary()
        path, digest = self.backup("preview")
        self.rehearse(path, digest)
        self.unchanged()
        data = inspect()
        require((data["Id"], data["Image"], data["State"]["StartedAt"], health(data)) ==
                (self.container, OLD, self.started, "healthy"), "PRODUCTION_CHANGED")
        self.signals.boundary()
        say("PASS online_backup_and_dual_restore")

    # -- the switch -------------------------------------------------------------
    def activate(self):
        self.check()
        self.journal.write("STOPPING", container=self.container, target=self.target, oldImage=OLD, newImage=NEW,
                           configHash=self.config_hash)
        try:
            run(compose("stop", SERVICE), "STOP_FAILED")
            data = inspect()
            require(data["Id"] == self.container and data["State"]["Running"] is False, "STOP_FAILED")
            self.signals.boundary()
            path, digest = self.backup("cutover")
            self.rehearse(path, digest)
            self.journal.write("CHECKPOINTED", backup=str(path), backupSha256=digest)
            self.signals.boundary()
            self.journal.write("SOURCE")
            git("merge", "--ff-only", self.target, code="FAST_FORWARD_FAILED")
            require(self.checkout() == self.target, "FAST_FORWARD_FAILED")
            self.unchanged()
            self.signals.boundary()
            self.journal.write("TAGGING")
            run(["docker", "image", "tag", OLD, "gamerhq-bot:rc24-rollback-" + self.stamp.lower()], "TAG_FAILED")
            run(["docker", "image", "tag", NEW, LOCAL], "TAG_FAILED")
            require(image_id(LOCAL, "TAG_FAILED") == NEW and inspect()["State"]["Running"] is False, "TAG_FAILED")
            self.signals.boundary()
            # Written before the command: from here RC33 may touch live state.
            self.journal.write("CANDIDATE_MAY_HAVE_STARTED")
        except BaseException as error:
            # Decide from the durable record, not from where we believe we were.
            if self.journal.phase() in PRESTART:
                say("REASON " + reason(error))
                recover(self.journal)
                raise Rejected("ACTIVATION_ABORTED_RC24_RUNNING") from None
            raise
        start_container("CANDIDATE_NOT_HEALTHY")
        self.journal.write("VERIFYING")
        first = self.verify()
        time.sleep(SETTLE)
        require(self.verify() == first, "CANDIDATE_RESTARTED")
        self.journal.write("ACTIVE", container=first[0])

    def verify(self):
        return verify_running(NEW, NEW_SKILLS, self.config_hash, "CANDIDATE_NOT_HEALTHY")


def verify_running(image, skills, config_hash, code):
    data = inspect(code)
    require(data["State"]["Running"] is True and health(data) == "healthy" and data["RestartCount"] == 0, code)
    require(binding(data, image) == config_hash, "CONFIG_CHANGED")
    run(["docker", "exec", CONTAINER, "python", "-m", "tools.container_health"], code)
    require(Activation.inventory(["docker", "exec", CONTAINER, "python"]) == expected_inventory(*skills),
            "SKILL_INVENTORY")
    return data["Id"], data["State"]["StartedAt"]


def start_container(code):
    run(compose("up", "-d", "--no-build", "--pull", "never", "--force-recreate", "--wait", "--wait-timeout",
                str(HEALTH_WAIT), SERVICE), code, timeout=HEALTH_WAIT + 120)


def recover(journal):
    """Restart the very container that was stopped; RC33 provably never ran."""
    rows = journal.rows()
    phase = rows[-1]["phase"] if rows else None
    require(phase in PRESTART, "RECOVERY_NOT_APPLICABLE" if phase is None or phase in TERMINAL
            else "RC33_MAY_HAVE_STARTED_OWNER_DECISION")
    known = [row["container"] for row in rows if row["phase"] == "STOPPING"][-1]
    data = inspect("RECOVERY_INCOMPLETE")
    require(data["Id"] == known, "RECOVERY_IDENTITY")
    binding(data, OLD)
    run(["docker", "image", "tag", OLD, LOCAL], "RECOVERY_INCOMPLETE")
    if data["State"]["Running"] is not True:
        run(["docker", "start", known], "RECOVERY_INCOMPLETE")
    deadline = time.monotonic() + HEALTH_WAIT
    while True:
        data = inspect("RECOVERY_INCOMPLETE")
        if data["State"]["Running"] is True and health(data) == "healthy":
            break
        require(time.monotonic() < deadline, "RECOVERY_INCOMPLETE")
        time.sleep(2)
    require(data["Id"] == known and data["Image"] == OLD and image_id(LOCAL, "RECOVERY_INCOMPLETE") == OLD,
            "RECOVERY_INCOMPLETE")
    journal.write("RECOVERED_PRESTART")


def none_running(code):
    for flag in ("label=" + LABEL + "service=" + SERVICE, "ancestor=" + OLD, "ancestor=" + NEW):
        require(not text(["docker", "ps", "-q", "--no-trunc", "--filter", flag], code), code)


def restore_database(backup, digest, evidence):
    """Replace the live file atomically; keep the RC33 file and its sidecars."""
    live = ROOT / "data" / "gamerhq.db"
    owner = (ROOT / "data").lstat()
    fresh = live.with_name("gamerhq.db.rc24-restore")
    with contextlib.suppress(FileNotFoundError):
        fresh.unlink()  # Only ever our own incomplete copy of the backup.
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as target, open(backup, "rb") as stream:
        shutil.copyfileobj(stream, target, 1024 * 1024)
        target.flush()
        os.fchown(target.fileno(), owner.st_uid, owner.st_gid)
        os.fsync(target.fileno())
    require(sha(fresh) == digest, "BACKUP_CHANGED")
    evidence.mkdir(mode=0o700, exist_ok=True)
    if os.path.lexists(live) and not os.path.lexists(evidence / live.name):
        os.link(live, evidence / live.name, follow_symlinks=False)
    # A leftover journal of the RC33 file must never be applied to the backup.
    for suffix in ("-journal", "-wal", "-shm"):
        side = live.with_name(live.name + suffix)
        if os.path.lexists(side):
            os.rename(side, evidence / side.name)
    sync(evidence)
    sync(ROOT / "data")
    os.replace(fresh, live)
    sync(ROOT / "data")


def rollback(journal):
    """Owner decision: RC24 plus the stop backup, the pair rehearsed together."""
    rows = journal.rows()
    phase = rows[-1]["phase"] if rows else None
    require(phase in POSTSTART + ROLLBACK + ("ACTIVE",), "USE_RECOVER" if phase in PRESTART
            else "ROLLBACK_NOT_APPLICABLE")
    begun = [row for row in rows if row["phase"] == "STOPPING"][-1]
    sealed = [row for row in rows if row["phase"] == "CHECKPOINTED"][-1]
    backup, digest = Path(sealed["backup"]), sealed["backupSha256"]
    # Everything that can be checked is checked before RC33 is stopped.
    require(backup.parent == ROOT / "backups" and stat.S_ISREG(backup.lstat().st_mode)
            and sha(backup) == digest, "BACKUP_CHANGED")
    require(image_id(OLD, "IMAGE_MISSING") == OLD, "IMAGE_MISSING")
    require(configuration()[1] == begun["configHash"], "CONFIG_CHANGED")
    require(shutil.disk_usage(ROOT).free >= 2 * MAX_DB, "DISK_SPACE")
    if phase not in ROLLBACK:
        journal.write("ROLLING_BACK", backup=str(backup), backupSha256=digest)
    run(compose("stop", SERVICE), "ROLLBACK_INCOMPLETE")
    none_running("ROLLBACK_INCOMPLETE")
    if phase != "DATABASE_RESTORED":  # Afterwards RC24 may already have written.
        restore_database(backup, digest, journal.folder / ("rejected-" + digest[:16]))
        journal.write("DATABASE_RESTORED")
    run(["docker", "image", "tag", OLD, LOCAL], "ROLLBACK_INCOMPLETE")
    start_container("ROLLBACK_INCOMPLETE")
    verify_running(OLD, OLD_SKILLS, begun["configHash"], "ROLLBACK_INCOMPLETE")
    journal.write("ROLLED_BACK_RC24")


def reason(error):
    return str(error) if isinstance(error, Rejected) else "UNEXPECTED_" + type(error).__name__


def usage():
    print('Usage: check TARGET | activate TARGET "%s" | recover | rollback "%s" | status'
          % (PHRASE, ROLLBACK_PHRASE), file=sys.stderr)
    return 2


def main(argv):
    operation = argv[0] if argv else ""
    if {"check": 2, "activate": 3, "recover": 1, "rollback": 2, "status": 1}.get(operation) != len(argv):
        return usage()
    if argv[-1] != {"activate": PHRASE, "rollback": ROLLBACK_PHRASE}.get(operation, argv[-1]):
        return usage()
    journal = Journal()
    try:
        require(os.geteuid() == 0, "ROOT_REQUIRED")
        os.umask(0o077)
        os.environ.pop("DOCKER_CONTEXT", None)
        os.environ["DOCKER_HOST"] = "unix:///run/docker.sock"
        if operation == "status":
            for row in journal.rows():
                say(json.dumps(row, sort_keys=True))
            say("RC33_STATUS phase=%s" % journal.phase())
            return 0
        with Signals() as signals, maintenance_lock():
            if operation == "recover":
                recover(journal)
                say("RC33_RECOVERED_RC24_RUNNING")
            elif operation == "rollback":
                rollback(journal)
                say("RC33_ROLLED_BACK_RC24_RUNNING")
            else:
                getattr(Activation(argv[1], signals), operation)()
                say("RC33_CHECK_PASS productionChanged=false" if operation == "check"
                    else "RC33_ACTIVE live member acceptance still required")
        return 0
    except Exception as error:
        try:
            phase = journal.phase()
        except (Rejected, OSError):
            phase = "UNREADABLE"
        say("RC33_REJECTED reason=%s phase=%s" % (reason(error), phase))
        if phase in POSTSTART or phase == "UNREADABLE":
            say("No automatic rollback was attempted: RC33 may have written to the database. "
                "Keep the state as it is and send this output for review.")
        elif phase in ROLLBACK:
            say("Rollback is incomplete. Run the same rollback command again.")
        elif phase in PRESTART:
            say("RC24 is not confirmed running. Run the same script with: recover")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
