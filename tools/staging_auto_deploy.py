"""Automatic Staging updates from a branch head with green CI.

Installed once by ``deploy/staging/install-auto-deploy.sh`` (root) and run by a
systemd timer as the existing ``gamerhq-staging-bridge`` account against its
rootless Docker daemon. Production, its Docker daemon and its data are never
touched: the account has no access to them.

One run:

1. Read the active Staging container (image, health, Compose labels).
2. Ask the public GitHub API for the branch head and its check runs. Only a
   head whose required checks all succeeded is a candidate.
3. Download that exact commit, build a Host overlay on top of the active image
   (Python packages and private Skill wheels stay byte-identical), add changed
   public Skill pins from ``requirements-skills.lock`` and pinned private wheels
   from ``deploy/staging/private-skills.json``.
4. Probe the image offline, stop the bot, snapshot the data directory, start the
   candidate through the same Compose files and wait for health.
5. On any failure after the stop: restore the snapshot, start the previous
   image and verify health. If that also fails, latch ``RECOVERY_REQUIRED`` and
   do nothing further until the owner clears it.

After a server restart a run first brings Staging back: it finishes an update
the restart interrupted, or starts the containers that were running before.

Standard library only; runs on Python 3.9+.
"""
import argparse
import datetime
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

CONFIG = Path(os.environ.get('GAMERHQ_AUTO_DEPLOY_CONFIG', '/etc/gamerhq-staging-auto-deploy/config.json'))
DEFAULT_CHECKS = ('staging-web', 'staging-access', 'staging-rhel', 'test (3.12)', 'test (3.14)')
SHA = re.compile(r'[0-9a-f]{40}')
IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}')
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_WHEEL = 32 * 1024 * 1024
MAX_BUILD_ATTEMPTS = 3
KEEP_SNAPSHOTS = 5
KEEP_IMAGES = 3
MAX_BOOT_STARTS = 3
# A clean shutdown stops containers shortly before the boot, a crash is noted
# after it. Anything stopped earlier was stopped on purpose and stays off.
SHUTDOWN_WINDOW = 600
IMAGE_REPOSITORY = 'gamerhq-staging-auto'
BASE_TAG = 'gamerhq-staging-auto:base'
FLAT_TAG = 'gamerhq-staging-auto:flat'
# Every overlay stacks ~20 layers on the active image. Too many layers make
# overlayfs fail ("mount options is too long", 2026-12-20), so a deep base is
# flattened into one layer first (docker export | import, config kept).
MAX_BASE_LAYERS = 40
OVERLAY_DOCKERFILE = 'deploy/staging/Dockerfile.auto-overlay'
PRIVATE_SKILLS = 'deploy/staging/private-skills.json'
BASE_INPUTS = ('requirements.txt', 'requirements.lock')
SKILLS_LOCK = 'requirements-skills.lock'
SAFE_RUN = ('run', '--rm', '--pull', 'never', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges:true', '--user', '10001:10001',
            '--tmpfs', '/tmp:rw,noexec,nosuid,size=32m')


class Stop(Exception):
    """Expected end of a run with a public state code; never contains secrets."""

    def __init__(self, state, **details):
        super().__init__(state)
        self.state = state
        self.details = details


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def boot_info():
    """Identity and start time (epoch seconds) of the running system."""
    identity = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    for line in Path('/proc/stat').read_text().splitlines():
        if line.startswith('btime '):
            return identity, int(line.split()[1])
    raise ValueError('BOOT_TIME_UNKNOWN')


def epoch(value):
    """Docker timestamp to epoch seconds; 0 when missing."""
    match = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$', value or '')
    if not match or value.startswith('0001-'):
        return 0
    return datetime.datetime.fromisoformat(match.group(1) + match.group(2).replace('Z', '+00:00')).timestamp()


def stopped_by_reboot(state, booted):
    """True only for a container that ran until the last server restart."""
    started, finished = epoch(state.get('StartedAt')), epoch(state.get('FinishedAt'))
    return (state.get('Running') is not True and 0 < started < booted
            and finished >= booted - SHUTDOWN_WINDOW)


def load_config(path=CONFIG):
    value = json.loads(Path(path).read_text())
    defaults = {'repository': 'Duy-Phan96/GamerHQ', 'branch': 'develop', 'requiredChecks': list(DEFAULT_CHECKS),
                'container': 'gamerhq-staging-bot', 'stateDir': '/var/lib/gamerhq-staging-auto-deploy',
                'wheelDirs': ['/var/lib/gamerhq-staging-auto-deploy/wheels', '/opt/gamerhq-staging/artifacts'],
                'companions': ['gamerhq-translator', 'gamerhq-web-staging'],
                'tokenFile': '/etc/gamerhq-staging-auto-deploy/github-token', 'healthTimeout': 300}
    config = {**defaults, **value}
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', config['repository']):
        raise ValueError('CONFIG_REJECTED')
    if not re.fullmatch(r'[A-Za-z0-9._/-]+', config['branch']) or '..' in config['branch']:
        raise ValueError('CONFIG_REJECTED')
    if not config['requiredChecks'] or not all(isinstance(name, str) for name in config['requiredChecks']):
        raise ValueError('CONFIG_REJECTED')
    return config


# --------------------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, repository, *, opener=None, token=None):
        self.repository = repository
        self.opener = opener or urllib.request.urlopen
        self.token = token

    def _get(self, url, *, accept='application/vnd.github+json', limit=4 * 1024 * 1024, auth=False):
        headers = {'Accept': accept, 'User-Agent': 'GamerHQ-Staging-Auto-Deploy',
                   'X-GitHub-Api-Version': '2022-11-28'}
        if auth and self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        try:
            with self.opener(urllib.request.Request(url, headers=headers), timeout=60) as response:
                body = response.read(limit + 1)
        except urllib.error.HTTPError as error:
            raise Stop('GITHUB_UNAVAILABLE', status=error.code) from None
        except (urllib.error.URLError, OSError):
            raise Stop('GITHUB_UNAVAILABLE') from None
        if len(body) > limit:
            raise Stop('DOWNLOAD_LIMIT')
        return body

    def api(self, path, **kwargs):
        return json.loads(self._get('https://api.github.com/repos/' + self.repository + path, **kwargs))

    def head(self, branch):
        sha = self.api('/branches/' + branch)['commit']['sha']
        if not SHA.fullmatch(sha):
            raise Stop('GITHUB_UNAVAILABLE')
        return sha

    def check_runs(self, sha):
        runs, page = [], 1
        while True:
            body = self.api('/commits/%s/check-runs?per_page=100&page=%d' % (sha, page))
            batch = body.get('check_runs', [])
            runs.extend(batch)
            if len(batch) < 100 or page >= 5:
                return runs
            page += 1

    def archive(self, sha):
        return self._get('https://codeload.github.com/%s/tar.gz/%s' % (self.repository, sha),
                         accept='application/octet-stream', limit=MAX_ARCHIVE)

    def release_asset(self, repository, tag, name):
        release = json.loads(self._get('https://api.github.com/repos/%s/releases/tags/%s' % (repository, tag),
                                       auth=True))
        assets = [asset for asset in release.get('assets', []) if asset.get('name') == name]
        if len(assets) != 1:
            raise Stop('PRIVATE_WHEEL_MISSING', distribution=name)
        return self._get(assets[0]['url'], accept='application/octet-stream', limit=MAX_WHEEL, auth=True)


def ci_verdict(runs, required):
    """PASS only if every required check has a successful latest run."""
    latest = {}
    for run in runs:
        name = run.get('name')
        if name in required:
            previous = latest.get(name)
            if previous is None or (run.get('id') or 0) > (previous.get('id') or 0):
                latest[name] = run
    missing = [name for name in required if name not in latest]
    pending = [name for name, run in latest.items() if run.get('status') != 'completed']
    failed = [name for name, run in latest.items()
              if run.get('status') == 'completed' and run.get('conclusion') != 'success']
    if failed:
        return 'CI_FAILED', sorted(failed)
    if missing or pending:
        return 'WAITING_FOR_CI', sorted(missing + pending)
    return 'PASS', []


# --------------------------------------------------------------------------- source

def extract_archive(body, destination):
    """Extract a codeload tarball without its top directory; reject links/escapes."""
    destination = Path(destination)
    total = 0
    with tarfile.open(fileobj=io.BytesIO(body), mode='r:gz') as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if len(parts) < 2:
                continue
            relative = PurePosixPath(*parts[1:])
            if (member.name.startswith('/') or '..' in relative.parts or '\\' in member.name):
                raise Stop('SOURCE_REJECTED')
            if member.isdir():
                (destination / relative).mkdir(parents=True, exist_ok=True)
                continue
            if member.issym() or member.islnk():
                continue  # The build context allowlist contains no links.
            if not member.isfile():
                raise Stop('SOURCE_REJECTED')
            total += member.size
            if total > 4 * MAX_ARCHIVE:
                raise Stop('DOWNLOAD_LIMIT')
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as incoming, open(target, 'xb') as output:
                shutil.copyfileobj(incoming, output)
            target.chmod(0o644)


def load_private_skills(source):
    path = Path(source) / PRIVATE_SKILLS
    if not path.exists():
        return []
    entries = json.loads(path.read_text())
    if not isinstance(entries, list):
        raise Stop('PRIVATE_SKILLS_REJECTED')
    for entry in entries:
        if (not isinstance(entry, dict)
                or not re.fullmatch(r'gamerhq-skill-[a-z0-9-]+', str(entry.get('distribution', '')))
                or not re.fullmatch(r'[0-9A-Za-z.+-]+', str(entry.get('version', '')))
                or not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('sha256', '')))
                or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', str(entry.get('repository', '')))
                or not re.fullmatch(r'[A-Za-z0-9._+-]+', str(entry.get('tag', '')))):
            raise Stop('PRIVATE_SKILLS_REJECTED')
    return entries


def wheel_name(entry):
    return '%s-%s-py3-none-any.whl' % (entry['distribution'].replace('-', '_'), entry['version'])


def find_wheel(entry, directories, github, token_available):
    """Return verified wheel bytes from a local folder or the private release."""
    name = wheel_name(entry)
    for folder in directories:
        candidate = Path(folder) / name
        try:
            if candidate.is_file() and not candidate.is_symlink():
                body = candidate.read_bytes()
                if hashlib.sha256(body).hexdigest() == entry['sha256']:
                    return body
        except OSError:
            continue
    if not token_available:
        raise Stop('PRIVATE_WHEEL_MISSING', distribution=entry['distribution'], version=entry['version'])
    body = github.release_asset(entry['repository'], entry['tag'], name)
    if hashlib.sha256(body).hexdigest() != entry['sha256']:
        raise Stop('PRIVATE_WHEEL_REJECTED', distribution=entry['distribution'])
    return body


# --------------------------------------------------------------------------- Docker

class Docker:
    def __init__(self, runner=None):
        self.runner = runner or subprocess.run

    def __call__(self, *args, timeout=120, stdin=None, env=None, binary=False, check=True):
        try:
            result = self.runner(['docker', *args], input=stdin, capture_output=True, timeout=timeout,
                                 env=env, check=False, text=not binary)
        except subprocess.TimeoutExpired:
            raise Stop('DOCKER_TIMEOUT', command=args[0] if args else '') from None
        if check and result.returncode != 0:
            raise Stop('DOCKER_FAILED', command=args[0] if args else '',
                       detail=(result.stderr or b'')[-400:] if not binary else '')
        return result

    def out(self, *args, **kwargs):
        return self(*args, **kwargs).stdout.strip()

    def inspect(self, name):
        rows = json.loads(self.out('inspect', name))
        if len(rows) != 1:
            raise Stop('CONTAINER_MISSING')
        return rows[0]


def compose_facts(container):
    """Where Compose created this container from."""
    labels = container['Config'].get('Labels') or {}
    files = [item for item in (labels.get('com.docker.compose.project.config_files') or '').split(',') if item]
    return {
        'image': container['Image'],
        'project': labels.get('com.docker.compose.project'),
        'service': labels.get('com.docker.compose.service'),
        'workingDir': labels.get('com.docker.compose.project.working_dir'),
        'environmentFile': labels.get('com.docker.compose.project.environment_file'),
        'composeFiles': files,
    }


def container_facts(container):
    facts = {
        **compose_facts(container),
        'id': container['Id'],
        'running': container['State'].get('Running') is True,
        'health': (container['State'].get('Health') or {}).get('Status'),
        'revision': (container['Config'].get('Labels') or {}).get('org.opencontainers.image.revision'),
        'mounts': {m['Destination']: m['Source'] for m in container.get('Mounts', []) if m.get('Type') == 'bind'},
    }
    if not IMAGE_ID.fullmatch(facts['image'] or '') or not facts['project'] or not facts['service'] \
            or not facts['composeFiles']:
        raise Stop('CONTAINER_IDENTITY_REJECTED')
    if '/app/runtime/data' not in facts['mounts']:
        raise Stop('CONTAINER_IDENTITY_REJECTED')
    return facts


IMAGE_OVERRIDE = 'compose-image.json'


def compose_command(facts, override=None):
    """Reuse the container's own Compose files; our image override always comes last.

    The legacy pilot override pins ``image`` itself, so the
    ``GAMERHQ_STAGING_IMAGE`` variable alone does not switch the image.
    """
    command = ['compose', '--project-name', facts['project']]
    if facts['workingDir']:
        command += ['--project-directory', facts['workingDir']]
    for item in (facts['environmentFile'] or '').split(','):
        if item:
            command += ['--env-file', item]
    for item in facts['composeFiles']:
        if Path(item).name != IMAGE_OVERRIDE:
            command += ['--file', item]
    if override:
        command += ['--file', str(override)]
    return command + ['--profile', 'live-acceptance']


def image_file(docker, image, path):
    return docker.out(*SAFE_RUN, '--entrypoint', 'cat', image, path, check=False)


def layer_count(docker, image):
    raw = docker.out('image', 'inspect', image, '--format', '{{len .RootFS.Layers}}', check=False)
    return int(raw) if raw.isdigit() else 0


def _quoted(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def flatten(docker, image, scratch):
    """One-layer copy of ``image`` with its runtime config (env, workdir, user, cmd)."""
    config = json.loads(docker.out('image', 'inspect', image, '--format', '{{json .Config}}'))
    changes = []
    for entry in config.get('Env') or ():
        name, _, value = entry.partition('=')
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            changes += ['--change', 'ENV %s=%s' % (name, _quoted(value))]
    if config.get('WorkingDir'):
        changes += ['--change', 'WORKDIR ' + config['WorkingDir']]
    if config.get('User'):
        changes += ['--change', 'USER ' + config['User']]
    for key in ('Entrypoint', 'Cmd'):
        if config.get(key):
            changes += ['--change', '%s %s' % (key.upper(), json.dumps(config[key]))]
    container = docker.out('create', '--pull', 'never', '--network', 'none', image)
    archive = scratch / 'rootfs.tar'
    try:
        docker('export', '--output', str(archive), container, timeout=1800)
    finally:
        docker('rm', '--force', container, check=False)
    try:
        flat = docker.out('import', *changes, str(archive), FLAT_TAG, timeout=1800)
    finally:
        archive.unlink(missing_ok=True)
    if not IMAGE_ID.fullmatch(flat):
        raise Stop('FLATTEN_FAILED')
    return flat


def image_inventory(docker, image):
    raw = docker.out(*SAFE_RUN, '--entrypoint', 'python', image, '-I', '-c', INVENTORY)
    return json.loads(raw)


INVENTORY = (
    "import json\n"
    "from importlib import metadata\n"
    "p={}\n"
    "for d in metadata.distributions():\n"
    "    n=str(d.metadata['Name']).lower().replace('_','-')\n"
    "    if n.startswith('gamerhq-skill'): p[n]=d.version\n"
    "print(json.dumps(p,sort_keys=True))\n")

PROBE = (
    "import pathlib,sys\n"
    "bad=0\n"
    "for f in pathlib.Path('/app').rglob('*.py'):\n"
    "    try: compile(f.read_bytes(),str(f),'exec')\n"
    "    except SyntaxError: bad+=1\n"
    "sys.exit(1 if bad else 0)\n")

RESTORE = (
    "import os,shutil,sys,tarfile\n"
    "root='/app/runtime/data'\n"
    "for name in os.listdir(root):\n"
    "    path=os.path.join(root,name)\n"
    "    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)\n"
    "with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as t:\n"
    "    for m in t:\n"
    "        parts=m.name.split('/')\n"
    "        if parts[0]!='data' or '..' in parts or m.issym() or m.islnk(): raise SystemExit(2)\n"
    "        if len(parts)==1: continue\n"
    "        m.name='/'.join(parts[1:])\n"
    "        t.extract(m,root,set_attrs=False)\n"
    "        os.chmod(os.path.join(root,m.name),m.mode&0o777)\n")


# --------------------------------------------------------------------------- state

class State:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / 'state.json'
        self.value = json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self):
        temporary = self.path.with_suffix('.tmp')
        with open(temporary, 'w') as stream:
            stream.write(json.dumps(self.value, indent=2, sort_keys=True) + '\n')
            stream.flush()
            os.fsync(stream.fileno())  # must survive a power loss right after
        temporary.chmod(0o600)
        temporary.replace(self.path)

    def record(self, result):
        self.value['lastRun'] = result
        history = self.value.setdefault('history', [])
        if result['state'] not in ('UP_TO_DATE', 'WAITING_FOR_CI', 'PAUSED') or not history \
                or history[-1].get('state') != result['state']:
            history.append(result)
        del history[:-50]
        self.save()


# --------------------------------------------------------------------------- run

class Updater:
    def __init__(self, config, *, docker=None, github=None, sleep=time.sleep, log=None, boot=boot_info):
        self.config = config
        self.docker = docker or Docker()
        token = None
        token_file = Path(config['tokenFile'])
        try:
            if token_file.is_file():
                token = token_file.read_text().strip() or None
        except OSError:
            token = None
        self.token_available = token is not None
        self.github = github or GitHub(config['repository'], token=token)
        self.state = State(config['stateDir'])
        self.sleep = sleep
        self.boot = boot
        self.log = log or (lambda message: print(message, file=sys.stderr, flush=True))

    # -- helpers
    def wait_healthy(self, name, image):
        deadline = time.monotonic() + int(self.config['healthTimeout'])
        while time.monotonic() < deadline:
            try:
                facts = container_facts(self.docker.inspect(name))
            except Stop:
                facts = None
            if facts and facts['image'] == image:
                if not facts['running'] or facts['health'] == 'unhealthy':
                    return False
                if facts['health'] == 'healthy':
                    return self.docker(*('exec', name, 'python', '-m', 'tools.container_health'),
                                       check=False).returncode == 0
            self.sleep(5)
        return False

    def start(self, facts, image):
        env = {**os.environ, 'GAMERHQ_STAGING_IMAGE': image}
        override = Path(self.config['stateDir']) / IMAGE_OVERRIDE
        temporary = override.with_suffix('.tmp')
        temporary.write_text(json.dumps({'services': {facts['service']: {'image': image}}}) + '\n')
        temporary.chmod(0o600)
        temporary.replace(override)
        try:
            result = self.docker(*compose_command(facts, override), 'up', '-d', '--no-build', '--pull', 'never',
                                 '--force-recreate', facts['service'], env=env, timeout=240, check=False)
        except Stop:
            self.log('compose up timed out for %s' % image)
            return False
        if result.returncode != 0:
            self.log('compose up failed for %s: %s' % (image, (result.stderr or '').strip()[-800:]))
            return False
        try:
            actual = self.docker.inspect(self.config['container'])['Image']
        except Stop:
            actual = None
        if actual != image:
            self.log('compose up kept image %s instead of %s' % (actual, image))
            return False
        return self.wait_healthy(self.config['container'], image)

    def snapshot(self, revision):
        folder = Path(self.config['stateDir']) / 'snapshots'
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / ('%s-%s.tar' % (datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
                                         (revision or 'unknown')[:12]))
        result = self.docker('cp', self.config['container'] + ':/app/runtime/data', '-', binary=True, timeout=300)
        if not result.stdout:
            raise Stop('SNAPSHOT_FAILED')
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(result.stdout)
        for old in sorted(folder.glob('*.tar'))[:-KEEP_SNAPSHOTS]:
            old.unlink()
        return path

    def keep_failure_log(self, head):
        """Retain the failed candidate's state and log before the container is recreated."""
        name = self.config['container']
        try:
            state = self.docker.out('inspect', name, '--format',
                                    '{{.Image}} {{.State.Status}} exit={{.State.ExitCode}} '
                                    'health={{if .State.Health}}{{.State.Health.Status}}{{end}}', check=False)
            logs = self.docker('logs', '--tail', '200', name, check=False)
        except Stop:
            return
        text = 'container: %s\n%s%s' % (state, logs.stdout or '', logs.stderr or '')
        folder = Path(self.config['stateDir']) / 'failures'
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / ('%s-%s.log' % (datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
                                        head[:12]))
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(text)
        for old in sorted(folder.glob('*.log'))[:-10]:
            old.unlink()
        self.log('candidate %s; last log lines (full log %s):' % (state, path))
        for line in text.splitlines()[-30:]:
            self.log('  | ' + line[:300])

    def restore(self, facts, image, snapshot):
        source = facts['mounts']['/app/runtime/data']
        self.docker('run', '--rm', '--pull', 'never', '--network', 'none', '--cap-drop', 'ALL',
                    '--security-opt', 'no-new-privileges:true', '--user', '10001:10001', '-i',
                    '--volume', source + ':/app/runtime/data:Z', '--entrypoint', 'python', image,
                    '-I', '-c', RESTORE, stdin=Path(snapshot).read_bytes(), binary=True, timeout=300)

    def prune_images(self, keep):
        rows = self.docker.out('image', 'ls', IMAGE_REPOSITORY, '--format', '{{.Tag}} {{.ID}} {{.CreatedAt}}',
                               check=False)
        tags = [line.split(' ', 2) for line in rows.splitlines() if line.startswith('c-')]
        tags.sort(key=lambda row: row[2] if len(row) > 2 else '', reverse=True)
        for row in tags[KEEP_IMAGES:]:
            if not any(row[1] and value and value.startswith('sha256:' + row[1]) for value in keep):
                self.docker('image', 'rm', IMAGE_REPOSITORY + ':' + row[0], check=False)

    # -- after a server restart
    def boot_start(self, name):
        """Start one container the last server restart stopped; at most three tries per boot."""
        identity, booted = self.boot()
        rows = self.docker('inspect', name, check=False)
        if rows.returncode != 0:
            return False
        if not stopped_by_reboot(json.loads(rows.stdout)[0]['State'], booted):
            return False
        starts = self.state.value.get('bootStarts') or {}
        if starts.get('boot') != identity:
            starts = {'boot': identity, 'tries': {}}
        tries = starts['tries'].get(name, 0)
        if tries >= MAX_BOOT_STARTS:
            return False
        starts['tries'][name] = tries + 1
        self.state.value['bootStarts'] = starts
        self.state.save()
        self.log('starting %s after the server restart' % name)
        result = self.docker('start', name, check=False)
        if result.returncode != 0:
            self.log('%s did not start: %s' % (name, (result.stderr or '').strip()[-400:]))
            result = self.recreate(json.loads(rows.stdout)[0])
        return result is not None and result.returncode == 0

    def recreate(self, container):
        """Replace a container Docker can no longer start, from its own Compose files.

        2026-12-29: after the restart the website failed with "container with given
        ID already exists" until it was removed and created again. Data lives in
        bind mounts or files next to it, never in the container.
        """
        facts = compose_facts(container)
        if not facts['project'] or not facts['service'] or not facts['composeFiles']:
            return None
        override = next((item for item in facts['composeFiles'] if Path(item).name == IMAGE_OVERRIDE), None)
        self.log('creating %s again' % facts['service'])
        result = self.docker(*compose_command(facts, override), 'up', '-d', '--no-build', '--pull', 'never',
                             '--no-deps', '--force-recreate', facts['service'], timeout=240, check=False,
                             env={**os.environ, 'GAMERHQ_STAGING_IMAGE': facts['image']})
        if result.returncode != 0:
            self.log('%s was not created: %s' % (facts['service'], (result.stderr or '').strip()[-400:]))
        return result

    def start_companions(self):
        """Best effort: a missing website or translator never blocks the bot."""
        for name in self.config.get('companions', ()):
            try:
                self.boot_start(name)
            except Stop as stop:
                self.log('%s did not start: %s' % (name, stop.state))

    def require_docker(self):
        """A stopping server takes Docker away first: that is no verdict on a version."""
        if self.docker('version', check=False).returncode != 0:
            raise Stop('DOCKER_UNAVAILABLE')

    def resume(self, pending):
        """Finish the update that a restart or a killed run interrupted."""
        name, facts = self.config['container'], pending['facts']
        head, current, image = pending['commit'], pending['previousCommit'], pending['image']
        self.log('resuming interrupted update to %s (%s)' % (head, pending['phase']))
        if pending['phase'] == 'stopping':  # data and image are unchanged
            if not self.start(facts, facts['image']):
                self.require_docker()
                self.latch(head, 'INTERRUPTED_START_FAILED')
                raise Stop('RECOVERY_REQUIRED', commit=head)
            self.finish_pending()
            raise Stop('INTERRUPTED_UPDATE_REVERTED', commit=head)
        snapshot = Path(pending['snapshot'])
        if pending['phase'] == 'starting':
            try:
                now = container_facts(self.docker.inspect(name))
            except Stop:
                now = None
            running = now is not None and now['running'] and now['image'] == image
            if self.wait_healthy(name, image) if running else self.start(facts, image):
                return self.deployed(head, current, facts, pending, snapshot)
        self.roll_back(head, current, facts, snapshot)

    # -- main
    def run(self, *, force=False):
        value = self.state.value
        if value.get('recoveryRequired'):
            raise Stop('RECOVERY_REQUIRED', commit=value.get('recoveryCommit'))
        if value.get('paused') and not force:
            raise Stop('PAUSED')
        name = self.config['container']
        if value.get('pending'):
            result = self.resume(value['pending'])
            self.start_companions()
            return result
        started = self.boot_start(name)
        facts = container_facts(self.docker.inspect(name))
        if started:
            healthy = self.wait_healthy(name, facts['image'])
            self.start_companions()
            if not healthy:
                raise Stop('HOST_NOT_HEALTHY', afterRestart=True)
            raise Stop('STARTED_AFTER_RESTART')
        self.start_companions()
        if not facts['running'] or facts['health'] != 'healthy':
            raise Stop('HOST_NOT_HEALTHY')
        current = image_file(self.docker, facts['image'], '/app/BUILD_COMMIT') or facts['revision'] or ''
        current = current if SHA.fullmatch(current) else value.get('deployedCommit', '')
        head = self.github.head(self.config['branch'])
        if head == current:
            value['deployedCommit'] = current
            raise Stop('UP_TO_DATE', commit=head)
        attempts = value.setdefault('attempts', {})
        if value.get('failedCommit') == head and not force:
            raise Stop('SKIPPED_FAILED_COMMIT', commit=head)
        if attempts.get(head, 0) >= MAX_BUILD_ATTEMPTS and not force:
            raise Stop('SKIPPED_BUILD_ATTEMPTS', commit=head)
        verdict, names = ci_verdict(self.github.check_runs(head), self.config['requiredChecks'])
        if verdict != 'PASS':
            raise Stop(verdict, commit=head, checks=names)

        attempts = {head: attempts.get(head, 0) + 1}
        value['attempts'] = attempts
        self.state.save()
        self.log('candidate %s (deployed %s)' % (head, current or 'unknown'))
        candidate = self.build(head, facts)
        return self.activate(head, current, facts, candidate)

    def build(self, head, facts):
        with tempfile.TemporaryDirectory(prefix='build-', dir=self.config['stateDir']) as scratch:
            source = Path(scratch) / 'src'
            source.mkdir()
            extract_archive(self.github.archive(head), source)
            if not (source / OVERLAY_DOCKERFILE).is_file():
                raise Stop('OVERLAY_MISSING', commit=head)
            for path in BASE_INPUTS:
                if image_file(self.docker, facts['image'], '/app/' + path) != (source / path).read_text().strip():
                    raise Stop('BASE_DEPENDENCIES_CHANGED', commit=head, file=path)
            skills_changed = image_file(self.docker, facts['image'], '/app/' + SKILLS_LOCK) != \
                (source / SKILLS_LOCK).read_text().strip()
            installed = image_inventory(self.docker, facts['image'])
            wheels = source / 'private-wheels'
            wheels.mkdir()
            private = [entry for entry in load_private_skills(source)
                       if installed.get(entry['distribution']) != entry['version']]
            for entry in private:
                (wheels / wheel_name(entry)).write_bytes(
                    find_wheel(entry, self.config['wheelDirs'], self.github, self.token_available))
            # The .dockerignore allowlist keeps everything else out of the context.
            with (source / '.dockerignore').open('a') as ignore:
                ignore.write('\n!private-wheels/\n!private-wheels/*.whl\n')
            base = facts['image']
            if layer_count(self.docker, base) > MAX_BASE_LAYERS:
                self.log('flattening base %s' % base)
                base = flatten(self.docker, base, Path(scratch))
            self.docker('image', 'tag', base, BASE_TAG)
            tag = '%s:c-%s' % (IMAGE_REPOSITORY, head[:12])
            build = self.docker('build', '--pull=false', '--file', str(source / OVERLAY_DOCKERFILE),
                                '--build-arg', 'BASE_IMAGE=' + BASE_TAG, '--build-arg', 'VCS_REF=' + head,
                                '--build-arg', 'INSTALL_SKILLS=' + ('1' if skills_changed else '0'),
                                '--label', 'org.opencontainers.image.revision=' + head,
                                '--tag', tag, str(source), timeout=1800, check=False)
            if build.returncode != 0:
                raise Stop('BUILD_FAILED', commit=head, detail=(build.stderr or '')[-600:])
        image = self.docker.out('image', 'inspect', tag, '--format', '{{.Id}}')
        if not IMAGE_ID.fullmatch(image):
            raise Stop('BUILD_FAILED', commit=head)
        if image_file(self.docker, image, '/app/BUILD_COMMIT') != head:
            raise Stop('PROBE_FAILED', commit=head, check='BUILD_COMMIT')
        if self.docker(*SAFE_RUN, '--entrypoint', 'python', image, '-I', '-m', 'pip', 'check',
                       check=False, timeout=300).returncode != 0:
            raise Stop('PROBE_FAILED', commit=head, check='pip')
        if self.docker(*SAFE_RUN, '--entrypoint', 'python', image, '-I', '-c', PROBE,
                       check=False, timeout=300).returncode != 0:
            raise Stop('PROBE_FAILED', commit=head, check='compile')
        new = image_inventory(self.docker, image)
        missing = sorted(set(installed) - set(new))
        if missing:
            raise Stop('PROBE_FAILED', commit=head, check='skills-removed', skills=missing)
        if any(new.get(entry['distribution']) != entry['version'] for entry in private):
            raise Stop('PROBE_FAILED', commit=head, check='private-skill-version')
        return {'image': image, 'skills': new, 'skillsChanged': skills_changed or bool(private)}

    def activate(self, head, current, facts, candidate):
        name = self.config['container']
        previous = facts['image']
        pending = {'phase': 'stopping', 'commit': head, 'previousCommit': current, 'image': candidate['image'],
                   'skills': candidate['skills'], 'facts': facts}
        self.set_pending(pending)
        self.docker('stop', '--time', '30', name, timeout=90)
        try:
            snapshot = self.snapshot(current)
        except Stop:
            if not self.start(facts, previous):
                self.require_docker()
                self.latch(head, 'SNAPSHOT_FAILED')
            self.finish_pending()
            raise
        self.set_pending({**pending, 'phase': 'starting', 'snapshot': str(snapshot)})
        self.log('snapshot %s; starting %s' % (snapshot.name, candidate['image']))
        if self.start(facts, candidate['image']):
            return self.deployed(head, current, facts, candidate, snapshot)
        self.roll_back(head, current, facts, snapshot)

    def set_pending(self, pending):
        """Written before each step, so a run after a restart knows where to continue."""
        self.state.value['pending'] = pending
        self.state.save()

    def finish_pending(self):
        self.state.value.pop('pending', None)
        self.state.save()

    def deployed(self, head, current, facts, candidate, snapshot):
        value, previous = self.state.value, facts['image']
        value.update(deployedCommit=head, deployedImage=candidate['image'], previousImage=previous,
                     previousCommit=current, lastSnapshot=str(snapshot), attempts={})
        value.pop('failedCommit', None)
        self.finish_pending()
        self.prune_images((candidate['image'], previous))
        return {'state': 'DEPLOYED', 'commit': head, 'previousCommit': current or None,
                'image': candidate['image'], 'skills': candidate['skills']}

    def roll_back(self, head, current, facts, snapshot):
        name, previous = self.config['container'], facts['image']
        self.require_docker()
        self.log('candidate unhealthy; rolling back')
        if self.state.value['pending']['phase'] != 'restoring':
            self.keep_failure_log(head)
        self.set_pending({**self.state.value['pending'], 'phase': 'restoring'})
        self.docker('stop', '--time', '30', name, timeout=90, check=False)
        try:
            self.restore(facts, previous, snapshot)
            healthy = self.start(facts, previous)
        except (Stop, OSError):
            healthy = False
        if not healthy:
            self.require_docker()
            self.latch(head, 'ROLLBACK_FAILED')
            raise Stop('RECOVERY_REQUIRED', commit=head, snapshot=str(snapshot))
        self.state.value['failedCommit'] = head
        self.finish_pending()
        raise Stop('ROLLED_BACK', commit=head, restoredCommit=current or None)

    def latch(self, head, reason):
        self.state.value.update(recoveryRequired=True, recoveryCommit=head, recoveryReason=reason)
        self.finish_pending()  # the owner repairs by hand; never resume over that


def run_once(config, *, force=False, **kwargs):
    updater = Updater(config, **kwargs)
    lock_path = Path(config['stateDir']) / 'lock'
    with open(lock_path, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'state': 'ALREADY_RUNNING'}
        try:
            result = updater.run(force=force)
        except Stop as stop:
            result = {'state': stop.state, **stop.details}
        result = {'time': now_iso(), **result}
        updater.state.record(result)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('run', 'status', 'pause', 'resume', 'clear-recovery', 'retry'))
    args = parser.parse_args(argv)
    config = load_config()
    if args.command in ('run', 'retry'):
        result = run_once(config, force=args.command == 'retry')
        print(json.dumps(result, sort_keys=True))
        return 0 if result['state'] not in ('RECOVERY_REQUIRED', 'ROLLBACK_FAILED') else 1
    if args.command == 'status':
        state = State(config['stateDir'])
        value = state.value
        print(json.dumps({key: value.get(key) for key in (
            'deployedCommit', 'deployedImage', 'previousCommit', 'previousImage', 'paused', 'recoveryRequired',
            'recoveryCommit', 'recoveryReason', 'failedCommit', 'pending', 'lastRun')}, indent=2, sort_keys=True))
        return 0
    # Changes wait for a running pass so it cannot write back stale state.
    with open(Path(config['stateDir']) / 'lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        change(State(config['stateDir']), args.command)
    print(json.dumps({'state': args.command.upper().replace('-', '_') + '_OK'}))
    return 0


def change(state, command):
    if command == 'pause':
        state.value['paused'] = True
    elif command == 'resume':
        state.value['paused'] = False
    elif command == 'clear-recovery':
        for key in ('recoveryRequired', 'recoveryCommit', 'recoveryReason'):
            state.value.pop(key, None)
    state.save()


if __name__ == '__main__':
    raise SystemExit(main())
