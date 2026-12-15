"""Fault injection for the RC33 switch: every command, signal and crash point.

Docker, Compose and Git are simulated; files, journal, lock and signals are real.
A simulated switch is not Production or live Discord acceptance.
"""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import signal

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("activate_reviewed_rc33", REPO / "scripts/activate_reviewed_rc33.py")
rc33 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc33)

TARGET = "f" * 40
PRIVATE = "synthetic private value"


class Crash(BaseException):
    """Power loss: the process does nothing at all from here on."""


class World:
    """Minimal Production host; mutations happen only through known commands."""

    def __init__(self, root):
        self.root, self.head, self.local = root, rc33.OLD_MAIN, rc33.OLD
        self.container = self.new("c" * 64, rc33.OLD, "t0")
        self.env = {"GAMERHQ_DB_PATH": "/app/runtime/data/gamerhq.db", "DISCORD_TOKEN": PRIVATE}
        self.hash, self.calls, self.mutations, self.hook = "h1", [], [], None
        self.extra, self.override, self.dead = [], {}, False

    def new(self, identity, image, started):
        app = str(self.root / "app")
        return {"Id": identity, "Image": image, "RestartCount": 0,
                "State": {"Running": True, "StartedAt": started, "Health": {"Status": "healthy"}},
                "Mounts": [{"Source": str(self.root / a), "Destination": b, "RW": True} for a, b in
                           (("data", "/app/runtime/data"), ("backups", "/app/backups"))],
                "Config": {"Env": ["GAMERHQ_DB_PATH=/app/runtime/data/gamerhq.db", "=".join(("DISCORD_TOKEN", PRIVATE))],
                           "Labels": {rc33.LABEL + k: v for k, v in {
                               "project": "app", "service": "gamerhq", "oneoff": "False", "config-hash": "h1",
                               "project.working_dir": app, "project.config_files": app + "/compose.yaml"}.items()}}}

    def name(self, argv):
        if argv[0] == "runuser":
            return "git " + argv[7]
        if argv[1] == "compose":
            return "compose " + " ".join(argv[8:11])
        if argv[1] == "run":
            image = "old" if rc33.OLD in argv else "new"
            tail = argv[argv.index(rc33.OLD if image == "old" else rc33.NEW) + 1:]
            kind = ("inventory" if "inventory" in tail else "pip" if "pip" in tail else
                    "backup" if "tools.backup_database" in tail else "payload" if rc33.PAYLOAD in tail else
                    "identity" if rc33.IDENTITY in tail else "probe")
            return "run %s %s" % (image, kind)
        return " ".join(argv[1:4])

    def run(self, argv, code, *, data=None, stdin=None, timeout=180):
        if self.dead:
            raise Crash
        name, index = self.name(argv), len(self.calls)
        self.calls.append(name)
        if self.hook:
            self.hook(index, name, "before")
        if name in self.override:
            value = self.override[name]
            if isinstance(value, Exception):
                raise value
            return value
        out = self.execute(argv, name, code, stdin)
        if self.hook:
            self.hook(index, name, "after")
        return out

    def execute(self, argv, name, code, stdin):
        if name.startswith("git "):
            args = argv[7:]
            if args[0] == "rev-parse":
                return (self.head if args[1] == "HEAD" else TARGET).encode()
            if args[0] == "branch":
                return b"main\n"
            if args[0] == "remote":
                return rc33.ORIGIN.encode()
            if args[0] == "show":
                return (REPO / args[1].split(":", 1)[1]).read_bytes()
            if args[0] == "merge":
                self.head = TARGET
            return b""
        if name.startswith("compose config --format"):
            return json.dumps({"services": {"gamerhq": {"image": "gamerhq-bot:local", "container_name": "gamerhq-bot",
                                                        "environment": self.env}}}).encode()
        if name.startswith("compose config --hash"):
            return ("gamerhq " + self.hash).encode()
        if name.startswith("compose stop"):
            self.mutations.append("stop")
            self.container["State"].update(Running=False)
            return b""
        if name.startswith("compose up"):
            assert not self.container["State"]["Running"], "two instances"
            database = self.root / "data/gamerhq.db"
            if self.local == rc33.NEW:
                assert self.phase() == "CANDIDATE_MAY_HAVE_STARTED"
                self.mutations.append("up")
                database.write_bytes(b"written by RC33")
                (self.root / "data/gamerhq.db-journal").write_bytes(b"hot journal")
            else:
                assert self.phase() == "DATABASE_RESTORED"
                assert database.read_bytes().startswith(b"synthetic database")
                assert not (self.root / "data/gamerhq.db-journal").exists()
                self.mutations.append("up old")
                database.write_bytes(database.read_bytes() + b"+RC24")
            self.container = self.new("d" * 64, self.local, "t1")
            return b""
        if name.startswith("run "):
            _, image, kind = name.split()
            event, xp = rc33.OLD_SKILLS if image == "old" else rc33.NEW_SKILLS
            if kind == "inventory":
                return json.dumps(rc33.expected_inventory(event, xp)).encode()
            if kind == "identity":
                return (rc33.SOURCE + " " + rc33.NEW_VERSION).encode()
            if kind == "backup":
                (self.root / "backups" / Path(argv[-1]).name).write_bytes((self.root / "data/gamerhq.db").read_bytes())
            if kind == "probe":
                first, rest = stdin.read().split(b"\n", 1)
                assert json.loads(first) == self.env and rest == b"synthetic database"
                assert PRIVATE not in " ".join(argv)
                return json.dumps({"state": "PASS", "version": event, "progressionVersion": xp,
                                   "eventStatePreserved": True, "progressionStatePreserved": True,
                                   "gatewayStarted": False, "schedulerStarted": False}).encode()
            return b"same"
        if name == "image inspect --format":
            return (self.local if argv[-1] == rc33.LOCAL else argv[-1]).encode()
        if name.startswith("image tag"):
            if argv[4] == rc33.LOCAL:
                self.mutations.append("tag " + ("old" if argv[3] == rc33.OLD else "new"))
                self.local = argv[3]
            return b""
        if name.startswith("inspect"):
            return json.dumps([self.container]).encode()
        if name.startswith("ps -aq"):
            return "\n".join([self.container["Id"], *self.extra]).encode()
        if name.startswith("ps -q") and argv[-1].startswith("label="):
            return self.container["Id"].encode() if self.container["State"]["Running"] else b""
        if name.startswith("ps -q"):
            same = argv[-1] == "ancestor=" + self.container["Image"] and self.container["State"]["Running"]
            return self.container["Id"].encode() if same else b""
        if name.startswith("start"):
            assert argv[2] == self.container["Id"]
            self.mutations.append("start")
            self.container["State"].update(Running=True, Health={"Status": "healthy"})
            return b""
        if name.startswith("exec"):
            skills = rc33.NEW_SKILLS if self.container["Image"] == rc33.NEW else rc33.OLD_SKILLS
            return json.dumps(rc33.expected_inventory(*skills)).encode() if "inventory" in argv else b""
        raise AssertionError(argv)

    def phase(self):
        return rc33.Journal().phase()

    def rc24_intact(self):
        state = self.container
        return (state["Id"] == "c" * 64 and state["Image"] == rc33.OLD and state["State"]["Running"]
                and self.local == rc33.OLD and "up" not in self.mutations)


@pytest.fixture(autouse=True)
def keep_umask():
    """main() tightens the umask; other test modules must not inherit it."""
    previous = os.umask(0o022)
    yield
    os.umask(previous)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build(tmp_path, monkeypatch)


def build(root, monkeypatch):
    for name in ("app", "data", "backups"):
        (root / name).mkdir(parents=True)
    (root / "app/compose.yaml").write_text("synthetic")
    (root / "data/gamerhq.db").write_bytes(b"synthetic database")
    (root / ".maintenance.lock").touch()
    (root / ".env").write_text("=".join(("DISCORD_TOKEN", PRIVATE)))
    (root / ".env").chmod(0o600)
    for key in list(os.environ):
        if key.startswith("COMPOSE_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("DOCKER_HOST", "unset")
    monkeypatch.setattr(rc33, "ROOT", root)
    monkeypatch.setattr(rc33, "SETTLE", 0)
    monkeypatch.setattr(rc33, "HEALTH_WAIT", 0)
    monkeypatch.setattr(rc33, "MIN_FREE", 1)
    monkeypatch.setattr(rc33.time, "sleep", lambda _: None)
    uid = os.getuid()
    real = os.lstat
    monkeypatch.setattr(rc33.os, "geteuid", lambda: 0)
    if uid:  # CI is not root; only the owner check is translated.
        class Stat:
            def __init__(self, info):
                self.info = info

            def __getattr__(self, key):
                return 0 if key == "st_uid" and self.info.st_uid == uid else getattr(self.info, key)
        monkeypatch.setattr(Path, "lstat", lambda self: Stat(real(self)) if "rc33-activation" in self.parts else real(self))
    made = World(root)
    monkeypatch.setattr(rc33, "run", made.run)
    return made


def activate():
    return rc33.main(["activate", TARGET, rc33.PHRASE])


def calls_of_success(tmp_path, monkeypatch):
    made = build(tmp_path / "reference", monkeypatch)
    assert activate() == 0
    return made.calls


def test_check_is_read_only_and_activation_is_single_use(world, capsys):
    assert rc33.main(["check", TARGET]) == 0
    assert world.mutations == [] and world.phase() is None and world.head == rc33.OLD_MAIN
    assert activate() == 0
    assert world.mutations == ["stop", "tag new", "up"] and world.phase() == "ACTIVE" and world.head == TARGET
    assert [row["phase"] for row in rc33.Journal().rows()] == [
        "STOPPING", "CHECKPOINTED", "SOURCE", "TAGGING", "CANDIDATE_MAY_HAVE_STARTED", "VERIFYING", "ACTIVE"]
    assert activate() == 1 and world.mutations.count("up") == 1
    assert rc33.main(["recover"]) == 1 and world.container["Image"] == rc33.NEW
    output = capsys.readouterr().out
    assert "ALREADY_ACTIVE" in output and "RECOVERY_NOT_APPLICABLE" in output and PRIVATE not in output


@pytest.mark.parametrize("kind", ["failure", "late_failure", "signal"])
def test_every_step_either_keeps_rc24_or_stops_without_rollback(tmp_path, monkeypatch, capsys, kind):
    """late_failure: the command took effect, yet reported an error (timeout)."""
    reference = calls_of_success(tmp_path, monkeypatch)
    outcomes = set()
    for index in range(len(reference)):
        world = build(tmp_path / ("run%d" % index), monkeypatch)

        def hook(at, _name, moment, index=index):
            if at == index and moment == ("after" if kind == "late_failure" else "before"):
                if kind == "signal":
                    os.kill(os.getpid(), signal.SIGTERM)
                else:
                    raise rc33.Rejected("INJECTED")
        world.hook = hook
        code, phase = activate(), world.phase()
        if code == 0:
            assert kind == "signal" and phase == "ACTIVE"
            assert "compose up -d --no-build" in reference[:index + 1]
        elif phase in (None, "RECOVERED_PRESTART"):
            assert world.rc24_intact(), reference[index]
            world.hook = None
            assert activate() == 0, "a clean retry must work after " + reference[index]
        else:
            assert kind != "signal" and phase in rc33.POSTSTART, reference[index]
            assert world.mutations == ["stop", "tag new"] + ["up"] * ("up" in world.mutations)
            before = list(world.mutations)
            world.hook = None
            assert rc33.main(["recover"]) == 1 and activate() == 1 and world.mutations == before
        outcomes.add(phase)
    assert {None, "RECOVERED_PRESTART"} < outcomes
    assert PRIVATE not in capsys.readouterr().out


@pytest.mark.parametrize("moment", ["before", "after"])
def test_power_loss_at_every_step(tmp_path, monkeypatch, moment):
    reference = calls_of_success(tmp_path, monkeypatch)
    seen = set()
    for index in range(len(reference)):
        world = build(tmp_path / ("crash%d" % index), monkeypatch)

        def hook(at, _name, when, index=index, world=world):
            if at == index and when == moment:
                world.dead = True
                raise Crash
        world.hook = hook
        with pytest.raises(Crash):
            activate()
        world.hook, world.dead = None, False
        phase = world.phase()
        seen.add(phase)
        if phase is None:
            assert world.rc24_intact()
            continue
        assert activate() == 1, "an unfinished attempt is never repeated blindly"
        if phase in rc33.PRESTART:
            assert rc33.main(["recover"]) == 0 and world.rc24_intact()
            assert activate() == 0
        else:
            before = list(world.mutations)
            assert rc33.main(["recover"]) == 1 and world.mutations == before
    # CHECKPOINTED is followed by SOURCE without a command; covered below.
    assert {None, "STOPPING", "SOURCE", "TAGGING", "CANDIDATE_MAY_HAVE_STARTED", "VERIFYING"} == seen


@pytest.mark.parametrize("last", rc33.PRESTART + rc33.POSTSTART + ("ACTIVE",))
def test_power_loss_directly_after_each_recorded_phase(world, monkeypatch, last):
    write = rc33.Journal.write

    def dying(self, phase, **facts):
        write(self, phase, **facts)
        if phase == last:
            world.dead = True
            raise Crash
    monkeypatch.setattr(rc33.Journal, "write", dying)
    with pytest.raises(Crash):
        activate()
    monkeypatch.setattr(rc33.Journal, "write", write)
    world.dead = False
    assert world.phase() == last and activate() == 1
    if last in rc33.PRESTART:
        assert rc33.main(["recover"]) == 0 and world.rc24_intact() and activate() == 0
    else:
        before = list(world.mutations)
        assert rc33.main(["recover"]) == 1 and world.mutations == before


@pytest.mark.parametrize("change,code", [
    (lambda w: w.container.update(Image="sha256:" + "0" * 64), "IMAGE_IDENTITY"),
    (lambda w: w.container["Config"]["Labels"].update({rc33.LABEL + "project": "other"}), "COMPOSE_BINDING"),
    (lambda w: w.container["Config"]["Labels"].update({rc33.LABEL + "project.config_files": "/x"}), "COMPOSE_BINDING"),
    (lambda w: w.container["Mounts"].pop(), "MOUNTS_CHANGED"),
    (lambda w: w.container["State"].update(Health={"Status": "unhealthy"}), "PRODUCTION_NOT_HEALTHY"),
    (lambda w: w.extra.append("e" * 64), "SECOND_INSTANCE"),
    (lambda w: setattr(w, "local", rc33.NEW), "LOCAL_TAG_CHANGED"),
    (lambda w: setattr(w, "hash", "h2"), "CONFIG_DIFFERS_FROM_CONTAINER"),
    (lambda w: w.env.update(DISCORD_TOKEN="changed"), "CONFIG_DIFFERS_FROM_CONTAINER"),
    (lambda w: w.env.update(GAMERHQ_STAGING_TENANT="1"), "COMPOSE_CONFIG"),
    (lambda w: setattr(w, "head", "1" * 40), "CHECKOUT_CHANGED"),
    (lambda w: w.override.update({"git status": b" M bot.py"}), "CHECKOUT_CHANGED"),
    (lambda w: w.override.update({"git show": b"other script"}), "SCRIPT_DIFFERS_FROM_MAIN"),
    (lambda w: w.override.update({"run new identity": b"other 1.0"}), "IMAGE_IDENTITY"),
    (lambda w: w.override.update({"run new payload": b"different"}), "UNCHANGED_PAYLOADS"),
    (lambda w: w.override.update({"run new inventory": json.dumps(rc33.expected_inventory("0.1.11", "0.3.0")).encode()}), "SKILL_INVENTORY"),
    (lambda w: w.override.update({"run old probe": b'{"state":"PROBE_REJECTED"}'}), "RESTORE_REJECTED_RC24"),
    (lambda w: w.override.update({"run new probe": b'{"state":"PROBE_REJECTED"}'}), "RESTORE_REJECTED_RC33"),
    (lambda w: w.override.update({"run old backup": b""}), "UNEXPECTED_FileNotFoundError"),
    (lambda w: (w.root / "app/compose.override.yaml").touch(), "COMPOSE_OVERRIDE"),
    (lambda w: (w.root / ".env").chmod(0o644), "ENV_FILE_REJECTED"),
])
def test_changed_preconditions_never_stop_production(world, capsys, change, code):
    change(world)
    assert activate() == 1 and world.mutations == [] and world.phase() is None
    assert "reason=" + code in capsys.readouterr().out


def test_quiesced_restore_failure_returns_to_rc24(world, capsys):
    def hook(_index, name, _moment):
        if name == "run new probe" and "stop" in world.mutations:
            raise rc33.Rejected("RESTORE_REJECTED_RC33")
    world.hook = hook
    assert activate() == 1 and world.rc24_intact() and world.phase() == "RECOVERED_PRESTART"
    assert world.mutations == ["stop", "tag old", "start"] and world.head == rc33.OLD_MAIN
    assert "RESTORE_REJECTED_RC33" in capsys.readouterr().out


def test_configuration_change_during_downtime_returns_to_rc24(world):
    def hook(_index, name, _moment):
        if name == "git merge":
            (world.root / ".env").write_text("changed")
    world.hook = hook
    assert activate() == 1 and world.rc24_intact()


@pytest.mark.parametrize("field,value", [("RestartCount", 1), ("Image", rc33.OLD)])
def test_bad_candidate_is_not_rolled_back(world, capsys, field, value):
    def hook(_index, name, moment):
        if name.startswith("compose up") and moment == "after":
            world.container[field] = value
    world.hook = hook
    assert activate() == 1 and world.phase() == "VERIFYING" and world.mutations == ["stop", "tag new", "up"]
    assert "No automatic rollback" in capsys.readouterr().out


def rollback():
    return rc33.main(["rollback", rc33.ROLLBACK_PHRASE])


def rolled_back(world):
    evidence, = (world.root / "rc33-activation").glob("rejected-*")
    data = world.root / "data"
    return (world.phase() == "ROLLED_BACK_RC24" and world.container["Image"] == rc33.OLD and world.local == rc33.OLD
            and world.container["State"]["Running"]
            and (data / "gamerhq.db").read_bytes().startswith(b"synthetic database+RC24")
            and (evidence / "gamerhq.db").read_bytes() == b"written by RC33"
            and (evidence / "gamerhq.db-journal").read_bytes() == b"hot journal")


def test_owner_rollback_restores_the_rehearsed_pair_once(world, capsys):
    assert rollback() == 1 and world.mutations == []
    assert activate() == 0 and rollback() == 0 and rolled_back(world)
    before = list(world.mutations)
    assert rollback() == 1 and activate() == 1 and rc33.main(["recover"]) == 1 and world.mutations == before
    assert "ROLLED_BACK_NEW_REVIEW_REQUIRED" in capsys.readouterr().out


def test_rollback_checks_everything_before_stopping_rc33(world, capsys):
    assert activate() == 0
    backup, = (world.root / "backups").glob("*cutover*")
    original, before = backup.read_bytes(), list(world.mutations)
    backup.write_bytes(b"damaged")
    assert rollback() == 1 and "BACKUP_CHANGED" in capsys.readouterr().out
    backup.write_bytes(original)
    world.hash = "h2"
    assert rollback() == 1 and "CONFIG_CHANGED" in capsys.readouterr().out
    assert world.mutations == before and world.phase() == "ACTIVE"


def test_rollback_is_refused_while_rc33_never_started(world, capsys):
    rc33.Journal().write("STOPPING", container="c" * 64)
    assert rollback() == 1 and "USE_RECOVER" in capsys.readouterr().out and world.mutations == []


@pytest.mark.parametrize("kind", ["failure", "late_failure", "crash", "late_crash"])
def test_rollback_can_be_repeated_after_any_failure(tmp_path, monkeypatch, kind):
    reference = build(tmp_path / "reference", monkeypatch)
    assert activate() == 0
    start = len(reference.calls)
    assert rollback() == 0
    for index in range(start, len(reference.calls)):
        world = build(tmp_path / ("run%d" % index), monkeypatch)
        assert activate() == 0

        def hook(at, _name, moment, index=index, world=world):
            if at == index and moment == ("after" if kind.startswith("late") else "before"):
                if kind.endswith("crash"):
                    world.dead = True
                    raise Crash
                raise rc33.Rejected("INJECTED")
        world.hook = hook
        if kind.endswith("crash"):
            with pytest.raises(Crash):
                rollback()
        else:
            assert rollback() == 1
        world.hook, world.dead = None, False
        assert activate() == 1
        assert rollback() == 0 and rolled_back(world), reference.calls[index]


@pytest.mark.parametrize("call", ["link", "rename", "replace", "fchown"])
def test_rollback_survives_an_interrupted_database_exchange(world, monkeypatch, call):
    assert activate() == 0
    real = getattr(os, call)

    def broken(*_args, **_kwargs):
        raise OSError("synthetic")
    monkeypatch.setattr(rc33.os, call, broken)
    assert rollback() == 1 and world.phase() == "ROLLING_BACK" and not world.container["State"]["Running"]
    monkeypatch.setattr(rc33.os, call, real)
    assert rollback() == 0 and rolled_back(world)


def test_children_keep_the_lock_after_the_parent_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(rc33, "ROOT", tmp_path)
    (tmp_path / ".maintenance.lock").touch()
    with rc33.maintenance_lock():
        child = rc33.subprocess.Popen(["sleep", "30"], pass_fds=tuple(rc33.LOCK_FDS))
    try:
        with pytest.raises(rc33.Rejected, match="MAINTENANCE_LOCK_BUSY"), rc33.maintenance_lock():
            pass
    finally:
        child.kill()
        child.wait()
    with rc33.maintenance_lock():
        pass


def test_busy_lock_and_damaged_journal_change_nothing(world, capsys):
    with open(world.root / ".maintenance.lock") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        assert activate() == 1 and "MAINTENANCE_LOCK_BUSY" in capsys.readouterr().out
    journal = rc33.Journal()
    journal.write("STOPPING", container="c" * 64)
    with open(journal.path, "a") as stream:
        stream.write('{"phase": "CAND')
    assert activate() == 1 and rc33.main(["recover"]) == 1 and world.mutations == []
    assert "JOURNAL_REJECTED phase=UNREADABLE" in capsys.readouterr().out


def test_probe_is_the_qualified_one_and_arguments_are_exact():
    inner = (REPO / rc33.PROBE_PATH).read_bytes()
    rc33.probe_program(inner)
    with pytest.raises(rc33.Rejected, match="PROBE_IDENTITY"):
        rc33.probe_program(inner + b"\n")
    for wrong in ([], ["activate", TARGET], ["activate", TARGET, "yes"], ["check"], ["rollback"], ["rollback", rc33.PHRASE]):
        assert rc33.main(wrong) == 2
