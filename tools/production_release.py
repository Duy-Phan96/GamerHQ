"""Approved Production releases on the VPS, started by GitHub Actions over SSH.

Installed once by ``deploy/production/install-release-access.sh`` (root). The
restricted account ``gamerhq-release`` can only reach this file through its SSH
forced command and one sudo rule. Accepted requests, nothing else:

    status ID
    deploy ID COMMIT     COMMIT must be the current head of ``main``
    rollback ID          back to the image that ran before the active release

ID is the GitHub run ("<run>-<attempt>"). Repeating a request with the same ID
never repeats the work: it follows the running job or replays its result. The
work itself runs in a systemd unit, so a lost SSH connection cannot interrupt it.

``deploy`` does what the owner used to paste: build the overlay on the active
image, then run the reviewed ``scripts/update-reviewed-image.sh`` of COMMIT
(backup, rehearsal, stop, switch, health). If the bot is not healthy on its old
or new image afterwards, the previous image is started again. The database is
never restored automatically.

The SSH output ends up in a public Actions log: only ``say`` lines go there.
Everything else stays in the root-only run folder. Standard library, Python 3.9+.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path('/opt/gamerhq')
APP = ROOT / 'app'
STATE = Path('/var/lib/gamerhq-release')
PROGRAM = '/usr/local/sbin/gamerhq-release'
UNIT = 'gamerhq-release-job'
CONTAINER = 'gamerhq-bot'
LOCAL_TAG = 'gamerhq-bot:local'
BASE_TAG = 'gamerhq-bot:release-base'
FLAT_TAG = 'gamerhq-bot:release-flat'
# Each overlay stacks ~20 layers; a deep base is flattened first (see AUTO_DEPLOY.md).
MAX_BASE_LAYERS = 40
MIN_FREE_BYTES = 6 * 1024 ** 3
MAX_WHEEL = 32 * 1024 * 1024
KEEP_RUNS = 40
WHEEL_DIRS = (STATE / 'wheels', Path('/var/lib/gamerhq-staging-auto-deploy/wheels'),
              Path('/opt/gamerhq-staging/artifacts'))
TOKEN_FILES = (Path('/etc/gamerhq-release/github-token'),
               Path('/etc/gamerhq-staging-auto-deploy/github-token'))
SHA = re.compile(r'[0-9a-f]{40}')
IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}')
RUN_ID = re.compile(r'[0-9]{1,20}-[0-9]{1,4}')
RELEASE_VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?')
RECOVERY = re.compile(r'recovery=(/opt/gamerhq/reviewed-update\.[A-Za-z0-9]{6})')
# Categorical lines of update-reviewed-image.sh; the rest stays private.
PUBLIC_LINE = re.compile(r'(?:REVIEWED_|UNCHANGED_|Reviewed image validation failed|No automatic database )')
SAFE_RUN = ('run', '--rm', '--pull', 'never', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges:true', '--user', '10001:10001',
            '--tmpfs', '/tmp:rw,noexec,nosuid,size=32m')
GOOD_STATES = ('ACTIVE', 'ALREADY_ACTIVE', 'ROLLBACK_DONE', 'STATUS')
INVENTORY = (
    "import json\n"
    "from importlib import metadata\n"
    "p={}\n"
    "for d in metadata.distributions():\n"
    "    n=str(d.metadata['Name']).lower().replace('_','-')\n"
    "    if n.startswith('gamerhq-skill-'): p[n]=d.version\n"
    "print(json.dumps(p,sort_keys=True))\n")


class Stop(Exception):
    """Expected end with a public state code; never contains secrets."""

    def __init__(self, state, **details):
        super().__init__(state)
        self.state = state
        self.details = details


def parse_request(text):
    """Exact grammar of the SSH command; anything else is rejected."""
    parts = (text or '').split(' ')
    if len(parts) == 2 and parts[0] in ('status', 'rollback') and RUN_ID.fullmatch(parts[1]):
        return {'operation': parts[0], 'id': parts[1]}
    if len(parts) == 3 and parts[0] == 'deploy' and RUN_ID.fullmatch(parts[1]) and SHA.fullmatch(parts[2]):
        return {'operation': 'deploy', 'id': parts[1], 'commit': parts[2]}
    raise Stop('REQUEST_REJECTED')


def upgrades_needed(upgrade, installed):
    """Wheel entries for reviewed Skill upgrades that the active image lacks."""
    needed = []
    for name, versions in (upgrade.get('upgrades') or {}).items():
        source, target = versions
        if installed.get(name) == target:
            continue
        if installed.get(name) != source:
            raise Stop('SKILL_VERSION_UNEXPECTED', skill=name, active=installed.get(name), expected=source)
        prefix = '%s-%s-' % (name.replace('-', '_'), target)
        wheels = [entry for entry in upgrade.get('wheels') or () if str(entry.get('file', '')).startswith(prefix)]
        if len(wheels) != 1:
            raise Stop('SKILL_WHEEL_NOT_LISTED', skill=name, version=target)
        entry = wheels[0]
        if (not re.fullmatch(r'[A-Za-z0-9_.+-]+\.whl', entry['file'])
                or not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('sha256', '')))
                or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', str(entry.get('repository', '')))
                or not re.fullmatch(r'[A-Za-z0-9._+-]+', str(entry.get('tag', '')))):
            raise Stop('SKILL_UPGRADE_REJECTED', skill=name)
        needed.append(entry)
    return needed


def pins(text):
    return sorted(line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#'))


def read_token():
    for path in TOKEN_FILES:
        try:
            value = path.read_text().strip()
        except OSError:
            continue
        if value:
            return value
    return None


def download(url, *, token=None, accept='application/octet-stream', opener=None):
    request = urllib.request.Request(url, headers={'Accept': accept, 'User-Agent': 'GamerHQ-Release'})
    if token:  # Never forwarded to the storage host behind the redirect.
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    try:
        with (opener or urllib.request.urlopen)(request, timeout=60) as response:
            body = response.read(MAX_WHEEL + 1)
    except (urllib.error.URLError, OSError):
        return None
    return body if len(body) <= MAX_WHEEL else None


def find_wheel(entry, *, directories=WHEEL_DIRS, token=None, fetch=download):
    """Wheel bytes from a local folder, the public release or the private release."""
    def verified(body):
        return body is not None and hashlib.sha256(body).hexdigest() == entry['sha256']
    for folder in directories:
        candidate = Path(folder) / entry['file']
        try:
            if candidate.is_file() and not candidate.is_symlink() and candidate.stat().st_size <= MAX_WHEEL:
                body = candidate.read_bytes()
                if verified(body):
                    return body
        except OSError:
            continue
    body = fetch('https://github.com/%s/releases/download/%s/%s' % (entry['repository'], entry['tag'], entry['file']))
    if verified(body):
        return body
    if token:
        raw = fetch('https://api.github.com/repos/%s/releases/tags/%s' % (entry['repository'], entry['tag']),
                    token=token, accept='application/vnd.github+json')
        assets = [a for a in (json.loads(raw) if raw else {}).get('assets', []) if a.get('name') == entry['file']]
        if len(assets) == 1:
            body = fetch(assets[0]['url'], token=token)
            if verified(body):
                return body
    raise Stop('SKILL_WHEEL_MISSING', file=entry['file'], token='present' if token else 'missing')


class Job:
    """One request inside the systemd unit."""

    def __init__(self, request, folder):
        self.request = request
        self.folder = Path(folder)
        self.public = (self.folder / 'public.log').open('a', buffering=1)
        self.private = (self.folder / 'full.log').open('a', buffering=1)

    def say(self, text):
        self.public.write(text + '\n')
        self.private.write(text + '\n')

    def run(self, *args, check=True, timeout=600, cwd=None):
        """Run quietly; stdout is returned, stderr goes to the private log."""
        try:
            result = subprocess.run([str(a) for a in args], stdout=subprocess.PIPE, stderr=self.private,
                                    stdin=subprocess.DEVNULL, timeout=timeout, cwd=cwd, check=False)
        except subprocess.TimeoutExpired:
            if check:
                raise Stop('COMMAND_TIMEOUT', command=' '.join(map(str, args[:2]))) from None
            return None
        if result.returncode:
            if check:
                raise Stop('COMMAND_FAILED', command=' '.join(map(str, args[:2])))
            return None
        return result.stdout.decode(errors='replace').strip()

    def docker(self, *args, **kwargs):
        return self.run('docker', *args, **kwargs)

    def git(self, *args, **kwargs):
        return self.run('runuser', '-u', 'gamerhq', '--', 'git', '-C', APP, *args, **kwargs)

    # -- facts
    def container(self):
        raw = self.docker('inspect', CONTAINER, '--format',
                          '{{.Image}} {{.State.Running}} {{if .State.Health}}{{.State.Health.Status}}{{end}}',
                          check=False)
        image, running, health = ((raw or '').split(' ') + ['', '', ''])[:3]
        return {'image': image, 'running': running == 'true', 'health': health}

    def healthy_on(self, image):
        facts = self.container()
        return facts['running'] and facts['health'] == 'healthy' and facts['image'] == image

    def image_file(self, image, path):
        return self.docker(*SAFE_RUN, '--entrypoint', 'cat', image, path)

    def layers(self, image):
        return int(self.docker('image', 'inspect', image, '--format', '{{len .RootFS.Layers}}'))

    # -- operations
    def execute(self):
        return getattr(self, self.request['operation'])()

    def status(self):
        facts = self.container()
        details = {'health': facts['health'] or 'missing'}
        if IMAGE_ID.fullmatch(facts['image']):
            details.update(version=self.image_file(facts['image'], '/app/VERSION'),
                           commit=self.image_file(facts['image'], '/app/BUILD_COMMIT'),
                           layers=self.layers(facts['image']),
                           skills=json.loads(self.docker(*SAFE_RUN, '--entrypoint', 'python', facts['image'],
                                                         '-I', '-c', INVENTORY)))
        details['freeGB'] = shutil.disk_usage(ROOT).free // 1024 ** 3
        details['privateSkillToken'] = 'present' if read_token() else 'missing'
        details['appClean'] = self.git('status', '--porcelain') == ''
        return 'STATUS', details

    def deploy(self):
        commit = self.request['commit']
        active = self.container()
        previous = active['image']
        if not IMAGE_ID.fullmatch(previous) or not active['running'] or active['health'] != 'healthy':
            raise Stop('BOT_NOT_HEALTHY', health=active['health'] or 'missing')
        if self.docker('image', 'inspect', LOCAL_TAG, '--format', '{{.Id}}') != previous:
            raise Stop('ACTIVE_IMAGE_UNEXPECTED')
        self.git('fetch', 'origin', 'main')
        if self.git('rev-parse', 'origin/main') != commit:
            raise Stop('NOT_CURRENT_MAIN', commit=commit)
        version = self.git('show', commit + ':VERSION')
        if not RELEASE_VERSION.fullmatch(version) or version.endswith('-dev'):
            raise Stop('VERSION_REJECTED', version=version[:60])
        current = self.image_file(previous, '/app/BUILD_COMMIT')
        if current == commit:
            return 'ALREADY_ACTIVE', {'version': version, 'commit': commit}
        if self.git('branch', '--show-current') != 'main' or self.git('status', '--porcelain'):
            raise Stop('APP_FOLDER_NOT_CLEAN')
        if not SHA.fullmatch(current) or self.git('merge-base', '--is-ancestor', current, commit, check=False) is None:
            raise Stop('NOT_A_SUCCESSOR', active=current[:40])
        if shutil.disk_usage(ROOT).free < MIN_FREE_BYTES:
            raise Stop('DISK_SPACE_LOW', freeGB=shutil.disk_usage(ROOT).free // 1024 ** 3)
        for path in ('requirements.txt', 'requirements.lock', 'compose.yaml'):
            if self.git('diff', '--quiet', current, commit, '--', path, check=False) is None:
                raise Stop('BASE_CHANGED_MANUAL_RELEASE', file=path)
        self.say('Release %s (%s) on top of %s' % (version, commit[:12],
                                                  self.image_file(previous, '/app/VERSION')))
        image = self.build(commit, version, current, previous)
        return self.activate(commit, version, previous, image)

    def build(self, commit, version, current, previous):
        with tempfile.TemporaryDirectory(prefix='build-', dir=STATE) as scratch:
            scratch = Path(scratch)
            source = scratch / 'src'
            source.mkdir()
            with (scratch / 'src.tar').open('wb') as output:
                archive = subprocess.run(['runuser', '-u', 'gamerhq', '--', 'git', '-C', str(APP), 'archive', commit],
                                         stdout=output, stderr=self.private, check=False)
            if archive.returncode:
                raise Stop('SOURCE_FAILED')
            self.run('tar', '-x', '-f', scratch / 'src.tar', '-C', source)
            (scratch / 'src.tar').unlink()
            installed = json.loads(self.docker(*SAFE_RUN, '--entrypoint', 'python', previous, '-I', '-c', INVENTORY))
            listed = source / 'deploy/production/skill-upgrade.json'
            needed = upgrades_needed(json.loads(listed.read_text()) if listed.is_file() else {}, installed)
            lock = 'requirements-skills.lock'
            if not needed and pins(self.git('show', current + ':' + lock)) != pins((source / lock).read_text()):
                raise Stop('SKILL_LOCK_WITHOUT_UPGRADE')
            if needed:
                folder = source / 'skill-wheels'
                folder.mkdir()
                for entry in needed:
                    (folder / entry['file']).write_bytes(find_wheel(entry, token=read_token()))
                    self.say('Skill upgrade: %s (SHA-256 verified)' % entry['file'])
                with (source / '.dockerignore').open('a') as ignore:
                    ignore.write('\n!skill-wheels/\n!skill-wheels/*.whl\n')
            base = previous
            if self.layers(base) > MAX_BASE_LAYERS:
                self.say('Flattening the base image')
                base = self.flatten(base, scratch)
            self.docker('image', 'tag', base, BASE_TAG)
            tag = 'gamerhq-bot:' + (version.rsplit('-', 1)[-1] if re.search(r'-rc[0-9]+$', version) else version)
            self.say('Building %s' % tag)
            dockerfile = 'Dockerfile.skill-overlay' if needed else 'Dockerfile.host-overlay'
            with (self.folder / 'build.log').open('w+') as log:
                built = subprocess.run(['docker', 'build', '--progress=plain', '--pull=false',
                                        '-f', str(source / 'deploy/production' / dockerfile),
                                        '--build-arg', 'VCS_REF=' + commit, '-t', tag, str(source)],
                                       stdout=log, stderr=subprocess.STDOUT, timeout=3600, check=False)
                if built.returncode:
                    log.seek(0)
                    for line in log.read().splitlines()[-25:]:
                        self.say('  | ' + line[:300])
                    raise Stop('BUILD_FAILED')
        image = self.docker('image', 'inspect', tag, '--format', '{{.Id}}')
        if not IMAGE_ID.fullmatch(image) or self.image_file(image, '/app/BUILD_COMMIT') != commit:
            raise Stop('BUILD_FAILED')
        return image

    def flatten(self, image, scratch):
        """One-layer copy of ``image`` with its runtime config."""
        config = json.loads(self.docker('image', 'inspect', image, '--format', '{{json .Config}}'))
        changes = []
        for entry in config.get('Env') or ():
            name, _, value = entry.partition('=')
            if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
                changes += ['--change', 'ENV %s="%s"' % (name, value.replace('\\', '\\\\').replace('"', '\\"'))]
        if config.get('WorkingDir'):
            changes += ['--change', 'WORKDIR ' + config['WorkingDir']]
        if config.get('User'):
            changes += ['--change', 'USER ' + config['User']]
        for key in ('Entrypoint', 'Cmd'):
            if config.get(key):
                changes += ['--change', '%s %s' % (key.upper(), json.dumps(config[key]))]
        container = self.docker('create', '--pull', 'never', '--network', 'none', image)
        archive = scratch / 'rootfs.tar'
        try:
            self.docker('export', '--output', archive, container, timeout=1800)
        finally:
            self.docker('rm', '--force', container, check=False)
        flat = self.docker('import', *changes, archive, FLAT_TAG, timeout=1800)
        archive.unlink()
        if not IMAGE_ID.fullmatch(flat):
            raise Stop('FLATTEN_FAILED')
        return flat

    def activate(self, commit, version, previous, image):
        script = self.folder / 'update-reviewed-image.sh'
        script.write_text(self.git('show', commit + ':scripts/update-reviewed-image.sh') + '\n')
        with self.maintenance_lock():
            pass  # Wait for a running backup; the script takes the lock itself.
        self.say('Backup, rehearsal and switch are running')
        process = subprocess.Popen(['bash', str(script), commit, image], cwd=APP, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
        recovery = None
        for line in process.stdout:
            line = line.rstrip('\n')
            if PUBLIC_LINE.match(line):
                self.say(line)
            else:
                self.private.write(line + '\n')
            found = RECOVERY.search(line)
            recovery = found.group(1) if found else recovery
        details = {'version': version, 'commit': commit, 'recovery': recovery}
        if process.wait() == 0 and self.healthy_on(image):
            return 'ACTIVE', details
        if self.healthy_on(previous):
            raise Stop('FAILED_OLD_VERSION_KEPT', **details)
        self.keep_bot_log()
        self.say('Switch failed, starting the previous version again')
        if self.start(previous):
            raise Stop('FAILED_ROLLED_BACK', **details)
        raise Stop('RECOVERY_REQUIRED', **details)

    def rollback(self):
        active = self.container()['image']
        receipts = []
        for folder in ROOT.glob('reviewed-update.*'):
            try:
                if ((folder / 'approved-image').read_text().strip() == active
                        and (folder / 'result').read_text().strip() == 'REVIEWED_IMAGE_ACTIVE'):
                    receipts.append((folder.stat().st_mtime, (folder / 'previous-image').read_text().strip()))
            except OSError:
                continue
        if not receipts:
            raise Stop('NO_PREVIOUS_VERSION')
        previous = max(receipts)[1]
        if not IMAGE_ID.fullmatch(previous) or previous == active:
            raise Stop('NO_PREVIOUS_VERSION')
        details = {'version': self.image_file(previous, '/app/VERSION')}
        self.say('Going back to %s' % details['version'])
        if self.start(previous):
            return 'ROLLBACK_DONE', details
        self.keep_bot_log()
        self.say('Previous version is not healthy, starting the active version again')
        raise Stop('ROLLBACK_FAILED_ACTIVE_KEPT' if self.start(active) else 'RECOVERY_REQUIRED', **details)

    # -- container switch
    def maintenance_lock(self, wait=600):
        lock = (ROOT / '.maintenance.lock').open('a')
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lock
            except OSError:
                if time.monotonic() > deadline:
                    lock.close()
                    raise Stop('MAINTENANCE_LOCK_BUSY') from None
                time.sleep(5)

    def start(self, image):
        with self.maintenance_lock():
            self.docker('image', 'tag', image, LOCAL_TAG)
            self.docker('compose', '--file', APP / 'compose.yaml', 'up', '-d', '--no-build', '--pull', 'never',
                        '--force-recreate', '--wait', '--wait-timeout', '240', 'gamerhq',
                        timeout=600, cwd=APP, check=False)
            return self.healthy_on(image)

    def keep_bot_log(self):
        """Private only: bot output may name members."""
        with (self.folder / 'bot.log').open('w') as output:
            subprocess.run(['docker', 'logs', '--tail', '300', CONTAINER], stdout=output,
                           stderr=subprocess.STDOUT, check=False)
        self.say('Bot log kept on the server: %s' % (self.folder / 'bot.log'))


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, sort_keys=True) + '\n')
    temporary.replace(path)


def work(identifier):
    """Entry of the systemd unit; always leaves a result."""
    if not RUN_ID.fullmatch(identifier):
        raise SystemExit(2)
    folder = STATE / 'runs' / identifier
    job = Job(json.loads((folder / 'request.json').read_text()), folder)
    try:
        state, details = job.execute()
    except Stop as stop:
        state, details = stop.state, stop.details
    except Exception as error:  # Public class name only, details stay private.
        job.private.write(repr(error) + '\n')
        state, details = 'INTERNAL_ERROR', {'type': type(error).__name__}
    write_json(folder / 'result.json', {'state': state, **details})


def unit_active():
    return subprocess.run(['systemctl', 'is-active', '--quiet', UNIT + '.service'], check=False).returncode == 0


def launch(identifier):
    result = subprocess.run(['systemd-run', '--quiet', '--collect', '--unit=' + UNIT, '--property=UMask=0077',
                             '--setenv=HOME=/root', '--setenv=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin',
                             PROGRAM, 'work', identifier], capture_output=True, check=False)
    if result.returncode:
        raise Stop('RELEASE_JOB_NOT_STARTED')


def serve(text, *, out=None, sleep=time.sleep, start=launch, active=unit_active):
    """Start the request once, follow its public log and return the result."""
    out = out or (lambda line: print(line, flush=True))
    request = parse_request(text)
    runs = STATE / 'runs'
    runs.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = runs / request['id']
    if folder.exists():
        if json.loads((folder / 'request.json').read_text()) != request:
            raise Stop('REQUEST_ID_REUSED')
    else:
        if active():
            raise Stop('RELEASE_ALREADY_RUNNING')
        for old in sorted((p for p in runs.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[:-KEEP_RUNS]:
            shutil.rmtree(old)
        folder.mkdir(mode=0o700)
        write_json(folder / 'request.json', request)
        start(request['id'])
    offset, idle = 0, 0
    log, result = folder / 'public.log', folder / 'result.json'
    while True:
        done = result.exists()
        if log.exists():
            with log.open('rb') as stream:
                stream.seek(offset)
                chunk = stream.read()
            chunk = chunk[:chunk.rfind(b'\n') + 1]
            offset += len(chunk)
            for line in chunk.decode(errors='replace').splitlines():
                out(line)
        if done:
            return json.loads(result.read_text())
        idle = 0 if active() else idle + 1
        if idle > 5:
            return {'state': 'RELEASE_JOB_LOST'}
        sleep(1)


def main(argv):
    if os.geteuid() != 0:
        raise SystemExit('run as root')
    os.umask(0o077)
    if len(argv) == 2 and argv[0] == 'work':
        work(argv[1])
        return 0
    try:
        if len(argv) != 2 or argv[0] != 'request':
            raise Stop('REQUEST_REJECTED')
        result = serve(argv[1])
    except Stop as stop:
        result = {'state': stop.state, **stop.details}
    print('RELEASE_RESULT ' + json.dumps(result, sort_keys=True), flush=True)
    return 0 if result['state'] in GOOD_STATES else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
