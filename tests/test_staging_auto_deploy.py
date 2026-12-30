import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

import pytest

from tools import staging_auto_deploy as auto

ROOT = Path(__file__).resolve().parents[1]
OLD = 'a' * 40
NEW = 'b' * 40
OLD_IMAGE = 'sha256:' + '1' * 64
NEW_IMAGE = 'sha256:' + '2' * 64
FLAT_IMAGE = 'sha256:' + '3' * 64
CHECKS = list(auto.DEFAULT_CHECKS)


def runs(conclusion='success', status='completed', names=CHECKS):
    return [{'id': index + 1, 'name': name, 'status': status, 'conclusion': conclusion}
            for index, name in enumerate(names)]


def archive(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as tar:
        for name, body in files.items():
            data = body.encode()
            info = tarfile.TarInfo('GamerHQ-' + NEW + '/' + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


SOURCE = {
    'requirements.txt': 'discord.py\n', 'requirements.lock': 'discord.py==2.7.1\n',
    'requirements-skills.lock': 'skill-a @ https://x/a.whl#sha256=00\n', '.dockerignore': '**\n',
    auto.OVERLAY_DOCKERFILE: 'FROM base\n',
}


class FakeGitHub:
    def __init__(self, head=NEW, checks=None, files=None):
        self.head_sha, self.checks, self.files = head, runs() if checks is None else checks, files or SOURCE

    def head(self, branch):
        return self.head_sha

    def check_runs(self, sha):
        return self.checks

    def archive(self, sha):
        return archive(self.files)

    def release_asset(self, repository, tag, name):
        raise auto.Stop('GITHUB_UNAVAILABLE')


class FakeDocker:
    """Simulates one Compose-managed container in the rootless daemon."""

    def __init__(self, *, candidate_healthy=True, previous_healthy=True, build_ok=True, skills=None):
        self.image = OLD_IMAGE
        self.running = True
        self.candidate_healthy = candidate_healthy
        self.previous_healthy = previous_healthy
        self.build_ok = build_ok
        self.calls = []
        self.files = {OLD_IMAGE: {'/app/BUILD_COMMIT': OLD, '/app/requirements.txt': 'discord.py',
                                  '/app/requirements.lock': 'discord.py==2.7.1',
                                  '/app/requirements-skills.lock': 'skill-a @ https://x/a.whl#sha256=00'}}
        self.skills = {OLD_IMAGE: skills or {'gamerhq-skill-event-manager': '0.1.12'}}
        self.restored = 0
        self.compose_files = []
        self.layers = {OLD_IMAGE: 12}

    def result(self, stdout='', code=0):
        return subprocess.CompletedProcess([], code, stdout, '')

    def __call__(self, cmd, input=None, capture_output=True, timeout=None, env=None, check=False, text=True):
        args = cmd[1:]
        self.calls.append(args)
        if args[0] == 'inspect':
            healthy = self.running and (self.image == OLD_IMAGE and self.previous_healthy
                                        or self.image == NEW_IMAGE and self.candidate_healthy)
            return self.result(json.dumps([{
                'Id': 'c' * 64, 'Image': self.image,
                'State': {'Running': self.running, 'Health': {'Status': 'healthy' if healthy else 'unhealthy'}},
                'Config': {'Labels': {
                    'com.docker.compose.project': 'gamerhq-staging',
                    'com.docker.compose.service': 'gamerhq-staging',
                    'com.docker.compose.project.config_files': '/etc/gamerhq-staging/settings/compose.json,'
                                                               '/opt/gamerhq-staging/worker/override.json',
                    'com.docker.compose.project.working_dir': '/etc/gamerhq-staging/settings'}},
                'Mounts': [{'Type': 'bind', 'Source': '/opt/gamerhq-staging/data',
                            'Destination': '/app/runtime/data'}]}]))
        if args[0] == 'run':
            image = next(a for a in args if a.startswith('sha256:'))
            tail = args[args.index(image) + 1:]
            if '--entrypoint' in args and args[args.index('--entrypoint') + 1] == 'cat':
                value = self.files.get(image, {}).get(tail[0])
                return self.result(value or '', 0 if value else 1)
            if tail[-1] == auto.INVENTORY:
                return self.result(json.dumps(self.skills[image]))
            if tail[-1] == auto.RESTORE:
                self.restored += 1
            return self.result()
        if args[0] == 'build':
            if not self.build_ok:
                return subprocess.CompletedProcess([], 1, '', 'pip failed')
            self.files[NEW_IMAGE] = {'/app/BUILD_COMMIT': NEW}
            self.skills[NEW_IMAGE] = dict(self.skills[OLD_IMAGE])
            return self.result()
        if tuple(args[:2]) == ('image', 'inspect') and '{{len .RootFS.Layers}}' in args:
            return self.result(str(self.layers.get(args[2], 1)))
        if tuple(args[:2]) == ('image', 'inspect') and '{{json .Config}}' in args:
            return self.result(json.dumps({'Env': ['PATH=/usr/local/bin:/usr/bin', 'NOTE=a "b" c'],
                                           'WorkingDir': '/app', 'User': 'gamerhq', 'Cmd': ['python', 'bot.py']}))
        if args[:2] == ('image', 'inspect') or (args[0] == 'image' and args[1] == 'inspect'):
            return self.result(NEW_IMAGE)
        if args[0] == 'create':
            return self.result('d' * 64)
        if args[0] == 'export':
            Path(args[args.index('--output') + 1]).write_bytes(b'rootfs')
            return self.result()
        if args[0] == 'import':
            self.files[FLAT_IMAGE] = dict(self.files[OLD_IMAGE])
            self.skills[FLAT_IMAGE] = dict(self.skills[OLD_IMAGE])
            return self.result(FLAT_IMAGE)
        if args[0] == 'stop':
            self.running = False
            return self.result()
        if args[0] == 'cp':
            return subprocess.CompletedProcess([], 0, b'tar-bytes', b'')
        if args[0] == 'compose':
            # Like the legacy pilot override, an earlier file pins the old image;
            # only a later file's ``image`` wins, the environment variable does not.
            files = [args[i + 1] for i, a in enumerate(args) if a == '--file']
            self.compose_files.append(files)
            override = json.loads(Path(files[-1]).read_text()) if files[-1].endswith('.json') \
                and Path(files[-1]).exists() else {}
            self.image = override.get('services', {}).get('gamerhq-staging', {}).get('image', self.image)
            self.running = True
            return self.result()
        if args[0] == 'exec':
            ok = self.image == OLD_IMAGE and self.previous_healthy or self.image == NEW_IMAGE and self.candidate_healthy
            return self.result(code=0 if ok else 1)
        return self.result()


def make(tmp_path, docker=None, github=None):
    config = {'repository': 'Duy-Phan96/GamerHQ', 'branch': 'develop', 'requiredChecks': CHECKS,
              'container': 'gamerhq-staging-bot', 'stateDir': str(tmp_path),
              'wheelDirs': [str(tmp_path / 'wheels')], 'tokenFile': str(tmp_path / 'missing-token'),
              'healthTimeout': 1}
    docker = docker or FakeDocker()
    github = github or FakeGitHub()
    return config, docker, github


def execute(tmp_path, docker=None, github=None, **kwargs):
    config, docker, github = make(tmp_path, docker, github)
    result = auto.run_once(config, docker=auto.Docker(docker), github=github, sleep=lambda _: None,
                           log=lambda _: None, **kwargs)
    return result, docker, json.loads((tmp_path / 'state.json').read_text())


def test_ci_verdict_requires_every_check_success():
    assert auto.ci_verdict(runs(), CHECKS) == ('PASS', [])
    assert auto.ci_verdict(runs(names=CHECKS[:-1]), CHECKS)[0] == 'WAITING_FOR_CI'
    assert auto.ci_verdict(runs(status='in_progress', conclusion=None), CHECKS)[0] == 'WAITING_FOR_CI'
    assert auto.ci_verdict(runs(conclusion='failure'), CHECKS)[0] == 'CI_FAILED'
    rerun = runs(conclusion='failure') + [{'id': 99, 'name': name, 'status': 'completed', 'conclusion': 'success'}
                                          for name in CHECKS]
    assert auto.ci_verdict(rerun, CHECKS) == ('PASS', [])


def test_extract_archive_rejects_escape(tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as tar:
        info = tarfile.TarInfo('top/../../etc/passwd')
        info.size = 1
        tar.addfile(info, io.BytesIO(b'x'))
    with pytest.raises(auto.Stop):
        auto.extract_archive(buffer.getvalue(), tmp_path)


def test_up_to_date_does_not_build(tmp_path):
    result, docker, _ = execute(tmp_path, github=FakeGitHub(head=OLD))
    assert result['state'] == 'UP_TO_DATE'
    assert not any(call[0] in ('build', 'stop') for call in docker.calls)


def test_waits_for_green_ci(tmp_path):
    result, docker, _ = execute(tmp_path, github=FakeGitHub(checks=runs(status='queued', conclusion=None)))
    assert result['state'] == 'WAITING_FOR_CI'
    assert not any(call[0] == 'build' for call in docker.calls)


def test_unhealthy_host_is_left_alone(tmp_path):
    result, docker, _ = execute(tmp_path, docker=FakeDocker(previous_healthy=False))
    assert result['state'] == 'HOST_NOT_HEALTHY'
    assert not any(call[0] in ('build', 'stop') for call in docker.calls)


def test_deploys_green_head_with_snapshot(tmp_path):
    result, docker, state = execute(tmp_path)
    assert result['state'] == 'DEPLOYED' and result['commit'] == NEW
    assert docker.image == NEW_IMAGE and docker.running
    assert state['deployedCommit'] == NEW and state['previousImage'] == OLD_IMAGE
    assert len(list((tmp_path / 'snapshots').glob('*.tar'))) == 1
    build = next(call for call in docker.calls if call[0] == 'build')
    assert 'INSTALL_SKILLS=0' in build and 'org.opencontainers.image.revision=' + NEW in build
    order = [call[0] for call in docker.calls if call[0] in ('build', 'stop', 'cp', 'compose')]
    assert order == ['build', 'stop', 'cp', 'compose']


def test_deep_base_is_flattened_before_overlay_build(tmp_path):
    """2026-12-20: stacked overlays hit "mount options is too long"."""
    docker = FakeDocker()
    docker.layers[OLD_IMAGE] = auto.MAX_BASE_LAYERS + 1
    result, docker, state = execute(tmp_path, docker=docker)
    assert result['state'] == 'DEPLOYED' and docker.image == NEW_IMAGE
    names = [call[0] for call in docker.calls]
    assert names.index('create') < names.index('export') < names.index('import') < names.index('build')
    imported = next(call for call in docker.calls if call[0] == 'import')
    assert 'WORKDIR /app' in imported and 'USER gamerhq' in imported and 'CMD ["python", "bot.py"]' in imported
    assert 'ENV NOTE="a \\"b\\" c"' in imported
    assert ['image', 'tag', FLAT_IMAGE, auto.BASE_TAG] in [list(call) for call in docker.calls]
    assert any(tuple(call[:2]) == ('rm', '--force') for call in docker.calls)
    assert not list(tmp_path.rglob('rootfs.tar'))
    # Rollback still targets the image that actually ran before.
    assert state['previousImage'] == OLD_IMAGE


def test_shallow_base_is_not_flattened(tmp_path):
    result, docker, _ = execute(tmp_path)
    assert result['state'] == 'DEPLOYED'
    assert not any(call[0] in ('create', 'export', 'import') for call in docker.calls)


def test_changed_skill_lock_installs_skills(tmp_path):
    files = {**SOURCE, 'requirements-skills.lock': 'skill-a @ https://x/a-0.4.0.whl#sha256=11\n'}
    result, docker, _ = execute(tmp_path, github=FakeGitHub(files=files))
    assert result['state'] == 'DEPLOYED'
    assert 'INSTALL_SKILLS=1' in next(call for call in docker.calls if call[0] == 'build')


def test_base_dependency_change_needs_owner(tmp_path):
    files = {**SOURCE, 'requirements.lock': 'discord.py==2.8.0\n'}
    result, docker, _ = execute(tmp_path, github=FakeGitHub(files=files))
    assert result == {**result, 'state': 'BASE_DEPENDENCIES_CHANGED', 'file': 'requirements.lock'}
    assert not any(call[0] in ('build', 'stop') for call in docker.calls)


def test_build_failure_keeps_old_bot_and_retries_limited(tmp_path):
    for _ in range(auto.MAX_BUILD_ATTEMPTS):
        result, docker, _ = execute(tmp_path, docker=FakeDocker(build_ok=False))
        assert result['state'] == 'BUILD_FAILED'
        assert not any(call[0] == 'stop' for call in docker.calls)
    result, _, _ = execute(tmp_path, docker=FakeDocker(build_ok=False))
    assert result['state'] == 'SKIPPED_BUILD_ATTEMPTS'


def test_unhealthy_candidate_rolls_back_and_restores_data(tmp_path):
    result, docker, state = execute(tmp_path, docker=FakeDocker(candidate_healthy=False))
    assert result['state'] == 'ROLLED_BACK'
    assert docker.image == OLD_IMAGE and docker.running and docker.restored == 1
    assert state['failedCommit'] == NEW and not state.get('recoveryRequired')
    again, _, _ = execute(tmp_path)
    assert again['state'] == 'SKIPPED_FAILED_COMMIT'


def test_failed_rollback_latches_recovery(tmp_path):
    docker = FakeDocker(candidate_healthy=False)
    original = docker.__call__

    def broken(cmd, **kwargs):
        result = original(cmd, **kwargs)
        if cmd[1] == 'compose' and docker.image == OLD_IMAGE:
            docker.previous_healthy = False
        return result
    result, _, state = execute(tmp_path, docker=broken)
    assert result['state'] == 'RECOVERY_REQUIRED'
    assert state['recoveryRequired'] is True
    again, docker2, _ = execute(tmp_path)
    assert again['state'] == 'RECOVERY_REQUIRED'
    assert not any(call[0] == 'inspect' for call in docker2.calls)


def test_private_wheel_from_local_folder(tmp_path):
    wheel = b'wheel-bytes'
    entry = {'distribution': 'gamerhq-skill-event-manager', 'version': '0.1.13',
             'repository': 'Duy-Phan96/gamerhq-skill-event-manager', 'tag': 'v0.1.13',
             'sha256': hashlib.sha256(wheel).hexdigest()}
    files = {**SOURCE, auto.PRIVATE_SKILLS: json.dumps([entry])}
    docker = FakeDocker()
    original_build = docker.__call__

    def build(cmd, **kwargs):
        result = original_build(cmd, **kwargs)
        if cmd[1] == 'build':
            context = Path(cmd[-1])
            assert (context / 'private-wheels' / auto.wheel_name(entry)).read_bytes() == wheel
            docker.skills[NEW_IMAGE]['gamerhq-skill-event-manager'] = '0.1.13'
        return result
    (tmp_path / 'wheels').mkdir()
    missing, _, _ = execute(tmp_path, docker=build, github=FakeGitHub(files=files))
    assert missing['state'] == 'PRIVATE_WHEEL_MISSING'
    (tmp_path / 'wheels' / auto.wheel_name(entry)).write_bytes(wheel)
    result, _, _ = execute(tmp_path, docker=build, github=FakeGitHub(files=files))
    assert result['state'] == 'DEPLOYED'


def test_pause_blocks_runs(tmp_path):
    (tmp_path / 'state.json').write_text(json.dumps({'paused': True}))
    result, docker, _ = execute(tmp_path)
    assert result['state'] == 'PAUSED' and not docker.calls


def test_installer_pins_updater_checksum():
    script = (ROOT / 'deploy/staging/install-auto-deploy.sh').read_text()
    pinned = re.search(r'^UPDATER_SHA256=([0-9a-f]{64})$', script, re.M).group(1)
    assert pinned == hashlib.sha256((ROOT / 'tools/staging_auto_deploy.py').read_bytes()).hexdigest()


def test_overlay_copies_same_sources_as_main_dockerfile():
    def sources(path):
        return [line for line in (ROOT / path).read_text().splitlines()
                if line.startswith('COPY --chown=gamerhq:gamerhq')]
    assert sources('deploy/staging/Dockerfile.auto-overlay') == sources('Dockerfile')


def test_private_skill_pins_are_valid():
    entries = auto.load_private_skills(ROOT)
    assert entries and all(entry['distribution'].startswith('gamerhq-skill-') for entry in entries)


def test_restore_script_keeps_private_modes(tmp_path):
    source = tmp_path / 'data'
    (source / 'tenants').mkdir(parents=True)
    (source / 'gamerhq.db').write_text('primary')
    (source / 'tenants').chmod(0o700)
    (source / 'tenants' / '2.sqlite').write_text('tenant')
    (source / 'tenants' / '2.sqlite').chmod(0o600)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as tar:
        tar.add(source, arcname='data')
    target = tmp_path / 'restore'
    target.mkdir()
    (target / 'stale-wal').write_text('x')
    script = auto.RESTORE.replace("'/app/runtime/data'", repr(str(target)))
    subprocess.run([sys.executable, '-I', '-c', script], input=buffer.getvalue(), check=True)
    assert not (target / 'stale-wal').exists()
    assert (target / 'tenants' / '2.sqlite').read_text() == 'tenant'
    assert (target / 'tenants' / '2.sqlite').stat().st_mode & 0o777 == 0o600
    assert (target / 'tenants').stat().st_mode & 0o777 == 0o700


def test_failed_candidate_log_is_kept(tmp_path):
    docker = FakeDocker(candidate_healthy=False)
    original = docker.__call__

    def with_logs(cmd, **kwargs):
        if cmd[1] == 'logs':
            return subprocess.CompletedProcess([], 0, 'PermissionError: boom\n', '')
        return original(cmd, **kwargs)
    lines = []
    config, _, github = make(tmp_path)
    result = auto.run_once(config, docker=auto.Docker(with_logs), github=github, sleep=lambda _: None,
                           log=lines.append)
    assert result['state'] == 'ROLLED_BACK'
    logs = list((tmp_path / 'failures').glob('*.log'))
    assert len(logs) == 1 and 'PermissionError: boom' in logs[0].read_text()
    assert any('PermissionError: boom' in line for line in lines)


def test_docker_timeout_is_a_stop():
    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)
    with pytest.raises(auto.Stop) as caught:
        auto.Docker(slow)('compose', 'up')
    assert caught.value.state == 'DOCKER_TIMEOUT'


def test_image_override_is_last_compose_file(tmp_path):
    result, docker, _ = execute(tmp_path)
    assert result['state'] == 'DEPLOYED'
    files = docker.compose_files[0]
    assert files[:2] == ['/etc/gamerhq-staging/settings/compose.json', '/opt/gamerhq-staging/worker/override.json']
    assert files[-1] == str(tmp_path / auto.IMAGE_OVERRIDE)


def test_kept_image_fails_fast(tmp_path):
    docker = FakeDocker()
    original = docker.__call__

    def ignoring(cmd, **kwargs):
        if cmd[1] == 'compose':
            docker.running = True
            return docker.result()
        return original(cmd, **kwargs)
    lines = []
    config, _, github = make(tmp_path)
    result = auto.run_once(config, docker=auto.Docker(ignoring), github=github, sleep=lambda _: None,
                           log=lines.append)
    assert result['state'] == 'ROLLED_BACK'
    assert any('kept image' in line for line in lines)


def test_clear_recovery_waits_for_lock(tmp_path, monkeypatch):
    (tmp_path / 'state.json').write_text(json.dumps({'recoveryRequired': True, 'recoveryCommit': NEW}))
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'stateDir': str(tmp_path)}))
    monkeypatch.setattr(auto, 'CONFIG', config)
    monkeypatch.setattr(auto, 'load_config', lambda path=config: auto.json.loads(config.read_text()))
    assert auto.main(['clear-recovery']) == 0
    assert 'recoveryRequired' not in json.loads((tmp_path / 'state.json').read_text())


def test_trial_skills_run_on_staging_only():
    overlay = (ROOT / 'deploy/staging/Dockerfile.auto-overlay').read_text()
    # None on trial; the explicit empty value ends the trial of the image below.
    assert re.search(r'^ENV GAMERHQ_TRIAL_SKILLS=$', overlay, re.M)
    for name in ('Dockerfile', 'deploy/production/Dockerfile.host-overlay',
                 'deploy/production/Dockerfile.skill-overlay'):
        assert 'GAMERHQ_TRIAL_SKILLS' not in (ROOT / name).read_text()


def test_trial_skills_are_loaded_next_to_the_configured_ones():
    result = subprocess.run(
        [sys.executable, '-c', 'import config; print(",".join(config.EXTERNAL_SKILLS))'],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, 'GAMERHQ_EXTERNAL_SKILLS': 'event-manager',
             'GAMERHQ_TRIAL_SKILLS': 'translator,event-manager'})
    assert result.stdout.strip() == 'event-manager,translator', result.stderr


BOOT = 1_798_565_460  # server restart, epoch seconds


def stamp(seconds):
    return auto.datetime.datetime.fromtimestamp(seconds, auto.datetime.timezone.utc).strftime(
        '%Y-%m-%dT%H:%M:%S.123456789Z')


class RebootDocker(FakeDocker):
    """All containers of the Staging daemon, stopped by a server restart."""

    def __init__(self, stopped=None, broken=(), **kwargs):
        super().__init__(**kwargs)
        self.running = False
        self.broken = broken
        crash = (BOOT - 3600, BOOT + 5)
        self.times = {name: crash for name in ('gamerhq-staging-bot', 'gamerhq-translator', 'gamerhq-web-staging')}
        self.times.update(stopped or {})
        self.up = set()
        self.labels = {}

    def __call__(self, cmd, **kwargs):
        if cmd[1] == 'inspect':
            name = cmd[2]
            if name not in self.times:
                self.calls.append(cmd[1:])
                return self.result(code=1)
            row = json.loads(super().__call__(cmd, **kwargs).stdout)[0]
            if name != 'gamerhq-staging-bot':
                row['State']['Running'] = name in self.up
                row['Config']['Labels'] = self.labels.get(name)
            row['State'].update(StartedAt=stamp(self.times[name][0]), FinishedAt=stamp(self.times[name][1]))
            return self.result(json.dumps([row]))
        if cmd[1] == 'start':
            self.calls.append(cmd[1:])
            if cmd[2] in self.broken:
                return self.result(code=1)
            self.up.add(cmd[2])
            self.running = self.running or cmd[2] == 'gamerhq-staging-bot'
            return self.result()
        return super().__call__(cmd, **kwargs)

    @property
    def started(self):
        return [call[1] for call in self.calls if call[0] == 'start']


COMPANIONS = ['gamerhq-translator', 'gamerhq-web-staging']


def after_reboot(tmp_path, docker, boot=('boot-1', BOOT)):
    config, _, github = make(tmp_path)
    config['companions'] = COMPANIONS
    result = auto.run_once(config, docker=auto.Docker(docker), github=github, sleep=lambda _: None,
                           log=lambda _: None, boot=lambda: boot)
    return result, json.loads((tmp_path / 'state.json').read_text())


def test_restart_brings_bot_then_companions_back(tmp_path):
    docker = RebootDocker()
    result, _ = after_reboot(tmp_path, docker)
    assert result['state'] == 'STARTED_AFTER_RESTART'
    assert docker.started == ['gamerhq-staging-bot', *COMPANIONS]
    assert not any(call[0] in ('build', 'compose') for call in docker.calls)
    # The next run is a normal one again.
    docker.times['gamerhq-staging-bot'] = (BOOT + 60, 0)
    assert after_reboot(tmp_path, docker)[0]['state'] == 'DEPLOYED'


def test_clean_shutdown_counts_as_restart(tmp_path):
    docker = RebootDocker({'gamerhq-staging-bot': (BOOT - 3600, BOOT - 40)})
    assert after_reboot(tmp_path, docker)[0]['state'] == 'STARTED_AFTER_RESTART'


def test_containers_stopped_on_purpose_stay_off(tmp_path):
    docker = RebootDocker({'gamerhq-staging-bot': (BOOT + 60, BOOT + 90),
                           'gamerhq-translator': (BOOT - 90000, BOOT - 80000)})
    assert after_reboot(tmp_path, docker)[0]['state'] == 'HOST_NOT_HEALTHY'
    assert docker.started == ['gamerhq-web-staging']


def test_paused_updater_starts_nothing(tmp_path):
    (tmp_path / 'state.json').write_text(json.dumps({'paused': True}))
    docker = RebootDocker()
    assert after_reboot(tmp_path, docker)[0]['state'] == 'PAUSED'
    assert not docker.started


def test_companion_starts_are_limited_per_boot_and_never_block_updates(tmp_path):
    docker = RebootDocker(broken=('gamerhq-web-staging',))
    del docker.times['gamerhq-translator']
    for _ in range(5):
        after_reboot(tmp_path, docker)
        docker.times['gamerhq-staging-bot'] = (BOOT + 60, 0)
    assert docker.started.count('gamerhq-web-staging') == auto.MAX_BOOT_STARTS
    assert docker.image == NEW_IMAGE
    after_reboot(tmp_path, docker, boot=('boot-2', BOOT))
    assert docker.started.count('gamerhq-web-staging') == auto.MAX_BOOT_STARTS + 1


def test_container_docker_cannot_start_is_created_again(tmp_path):
    """2026-12-29: "container with given ID already exists" on the website."""
    web = '/opt/gamerhq-web-staging'
    docker = RebootDocker(broken=('gamerhq-translator', 'gamerhq-web-staging'))
    docker.labels['gamerhq-web-staging'] = {
        'com.docker.compose.project': 'gamerhq-web-staging', 'com.docker.compose.service': 'web',
        'com.docker.compose.project.working_dir': web,
        'com.docker.compose.project.config_files': web + '/compose.yaml'}
    assert after_reboot(tmp_path, docker)[0]['state'] == 'STARTED_AFTER_RESTART'
    calls = [call for call in docker.calls if call[0] == 'compose']
    assert len(calls) == 1  # the translator was not created by Compose: logged only
    assert calls[0][1:7] == ['--project-name', 'gamerhq-web-staging', '--project-directory', web,
                             '--file', web + '/compose.yaml']
    assert '--force-recreate' in calls[0] and calls[0][-1] == 'web'


def test_bot_docker_cannot_start_is_created_again(tmp_path):
    docker = RebootDocker(broken=('gamerhq-staging-bot',))
    result, state = after_reboot(tmp_path, docker)
    assert result['state'] == 'STARTED_AFTER_RESTART' and docker.running and docker.image == OLD_IMAGE
    assert 'pending' not in state


class PowerLoss(BaseException):
    """The process disappears; nothing after this point runs."""


def interrupted(tmp_path, command, **kwargs):
    """Run an update that the server restart cuts off right after ``command``."""
    docker = FakeDocker(**kwargs)

    def cut(cmd, **call):
        result = docker(cmd, **call)
        if cmd[1] == command:
            raise PowerLoss
        return result
    with pytest.raises(PowerLoss):
        execute(tmp_path, docker=cut)
    docker.running = False
    docker.calls.clear()
    return docker


def test_interrupted_start_is_finished(tmp_path):
    """2026-12-29: the restart came seconds after the new version was started."""
    docker = interrupted(tmp_path, 'compose')
    pending = json.loads((tmp_path / 'state.json').read_text())['pending']
    assert pending['phase'] == 'starting' and pending['commit'] == NEW
    result, _, state = execute(tmp_path, docker=docker)
    assert result['state'] == 'DEPLOYED' and docker.image == NEW_IMAGE and docker.running
    assert state['deployedImage'] == NEW_IMAGE and state['previousImage'] == OLD_IMAGE
    assert 'pending' not in state and docker.restored == 0


def test_interrupted_start_that_is_already_healthy_is_not_restarted(tmp_path):
    docker = interrupted(tmp_path, 'compose')
    docker.running = True
    result, _, _ = execute(tmp_path, docker=docker)
    assert result['state'] == 'DEPLOYED'
    assert not any(call[0] == 'compose' for call in docker.calls)


def test_interrupted_unhealthy_start_rolls_back(tmp_path):
    docker = interrupted(tmp_path, 'compose', candidate_healthy=False)
    result, _, state = execute(tmp_path, docker=docker)
    assert result['state'] == 'ROLLED_BACK' and docker.image == OLD_IMAGE and docker.restored == 1
    assert state['failedCommit'] == NEW and 'pending' not in state


@pytest.mark.parametrize('command', ['stop', 'cp'])
def test_interrupted_before_the_new_version_starts_the_old_one(tmp_path, command):
    docker = interrupted(tmp_path, command)
    result, _, state = execute(tmp_path, docker=docker)
    assert result['state'] == 'INTERRUPTED_UPDATE_REVERTED' and docker.image == OLD_IMAGE and docker.running
    assert 'pending' not in state and 'failedCommit' not in state
    assert execute(tmp_path, docker=docker)[0]['state'] == 'DEPLOYED'


def test_interrupted_restore_is_repeated(tmp_path):
    docker = interrupted(tmp_path, 'compose', candidate_healthy=False)
    state = json.loads((tmp_path / 'state.json').read_text())
    state['pending']['phase'] = 'restoring'  # cut off with half the data back
    (tmp_path / 'state.json').write_text(json.dumps(state))
    result, _, state = execute(tmp_path, docker=docker)
    assert result['state'] == 'ROLLED_BACK' and docker.restored == 1 and docker.image == OLD_IMAGE
    assert 'pending' not in state


def test_docker_gone_during_shutdown_is_not_a_failed_version(tmp_path):
    docker = FakeDocker()
    gone = []

    def shutdown(cmd, **kwargs):
        if cmd[1] == 'compose':
            gone.append(True)
        if gone:
            return docker.result(code=1)
        return docker(cmd, **kwargs)
    result, _, state = execute(tmp_path, docker=shutdown)
    assert result['state'] == 'DOCKER_UNAVAILABLE'
    assert state['pending']['phase'] == 'starting'
    assert 'recoveryRequired' not in state and 'failedCommit' not in state
    docker.running = False
    assert execute(tmp_path, docker=docker)[0]['state'] == 'DEPLOYED'


def test_boot_info_and_docker_times():
    identity, booted = auto.boot_info()
    assert identity and booted > 0
    assert auto.epoch('0001-01-01T00:00:00Z') == 0 and auto.epoch('') == 0
    assert auto.epoch(stamp(BOOT)) == BOOT
