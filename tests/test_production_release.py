"""Offline contract of the approved Production release over the restricted SSH account."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from tools import production_release as release

ROOT = Path(__file__).resolve().parents[1]
COMMIT = 'a' * 40


@pytest.mark.parametrize('text, expected', [
    ('status 12-1', {'operation': 'status', 'id': '12-1'}),
    ('rollback 12-2', {'operation': 'rollback', 'id': '12-2'}),
    ('deploy 12-1 ' + COMMIT, {'operation': 'deploy', 'id': '12-1', 'commit': COMMIT}),
])
def test_accepted_requests(text, expected):
    assert release.parse_request(text) == expected


@pytest.mark.parametrize('text', [
    '', None, 'id', 'bash', 'status', 'status 1-1; id', 'status  1-1', 'status 1-1\n', 'status ../x', 'work 1-1',
    'deploy 1-1', 'deploy 1-1 main', 'deploy 1-1 ' + COMMIT + ' x', 'rollback 1-1 ' + COMMIT, 'deploy 1-1 ' + 'A' * 40])
def test_everything_else_is_rejected(text):
    with pytest.raises(release.Stop, match='REQUEST_REJECTED'):
        release.parse_request(text)


def upgrade():
    return {'upgrades': {'gamerhq-skill-demo': ['1.0', '1.1']}, 'wheels': [{
        'file': 'gamerhq_skill_demo-1.1-py3-none-any.whl', 'repository': 'o/r', 'tag': 'v1.1',
        'sha256': hashlib.sha256(b'wheel').hexdigest()}]}


def test_only_missing_reviewed_skill_upgrades_are_installed():
    assert len(release.upgrades_needed(upgrade(), {'gamerhq-skill-demo': '1.0'})) == 1
    assert release.upgrades_needed(upgrade(), {'gamerhq-skill-demo': '1.1'}) == []
    assert release.upgrades_needed({}, {'gamerhq-skill-demo': '1.0'}) == []
    with pytest.raises(release.Stop, match='SKILL_VERSION_UNEXPECTED'):
        release.upgrades_needed(upgrade(), {'gamerhq-skill-demo': '0.9'})
    unlisted = {**upgrade(), 'wheels': []}
    with pytest.raises(release.Stop, match='SKILL_WHEEL_NOT_LISTED'):
        release.upgrades_needed(unlisted, {'gamerhq-skill-demo': '1.0'})


def test_wheel_is_checksum_bound_and_token_only_used_for_the_api(tmp_path):
    entry = upgrade()['wheels'][0]
    (tmp_path / entry['file']).write_bytes(b'tampered')
    calls = []

    def fetch(url, token=None, accept=None):
        calls.append((url, token))
        if '/releases/tags/' in url:
            return json.dumps({'assets': [{'name': entry['file'], 'url': 'https://api.github.com/asset'}]}).encode()
        return b'wheel' if url == 'https://api.github.com/asset' else None

    with pytest.raises(release.Stop, match='SKILL_WHEEL_MISSING'):
        release.find_wheel(entry, directories=[tmp_path], fetch=fetch)
    assert [token for _, token in calls] == [None]
    assert release.find_wheel(entry, directories=[tmp_path], token='dummy', fetch=fetch) == b'wheel'
    (tmp_path / entry['file']).write_bytes(b'wheel')
    calls.clear()
    assert release.find_wheel(entry, directories=[tmp_path], fetch=fetch) == b'wheel' and not calls


def test_same_request_never_runs_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(release, 'STATE', tmp_path)
    started, lines = [], []

    def start(identifier):
        started.append(identifier)
        folder = tmp_path / 'runs' / identifier
        (folder / 'public.log').write_text('Building\n')
        release.write_json(folder / 'result.json', {'state': 'ACTIVE'})

    def ask(text, active=lambda: False):
        return release.serve(text, out=lines.append, sleep=lambda _: None, start=start, active=active)

    assert ask('deploy 7-1 ' + COMMIT) == {'state': 'ACTIVE'}
    assert ask('deploy 7-1 ' + COMMIT) == {'state': 'ACTIVE'}
    assert started == ['7-1'] and lines == ['Building', 'Building']
    with pytest.raises(release.Stop, match='REQUEST_ID_REUSED'):
        ask('deploy 7-1 ' + 'b' * 40)
    with pytest.raises(release.Stop, match='RELEASE_ALREADY_RUNNING'):
        ask('rollback 8-1', active=lambda: True)
    assert started == ['7-1']


def make_job(tmp_path):
    return release.Job({'operation': 'deploy', 'id': '1-1', 'commit': COMMIT}, tmp_path)


@pytest.mark.parametrize('exit_code, healthy_image, restart, state', [
    (0, 'new', None, 'ACTIVE'),
    (1, 'old', None, 'FAILED_OLD_VERSION_KEPT'),
    (1, None, True, 'FAILED_ROLLED_BACK'),
    (1, 'new', True, 'FAILED_ROLLED_BACK'),
    (1, None, False, 'RECOVERY_REQUIRED')])
def test_failed_switch_returns_to_the_previous_image(tmp_path, monkeypatch, exit_code, healthy_image, restart, state):
    if shutil.which('bash') is None:
        pytest.skip('Bash unavailable')
    monkeypatch.setattr(release, 'ROOT', tmp_path)
    monkeypatch.setattr(release, 'APP', tmp_path)
    job, starts = make_job(tmp_path), []
    script = ('echo member-name; echo "REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.Ab12Cd"; exit %d'
              % exit_code)
    monkeypatch.setattr(job, 'git', lambda *a, **k: script)
    monkeypatch.setattr(job, 'healthy_on', lambda image: image == healthy_image)
    monkeypatch.setattr(job, 'keep_bot_log', lambda: None)
    monkeypatch.setattr(job, 'start', lambda image: starts.append(image) or restart)
    try:
        result, details = job.activate(COMMIT, '1.0.0-rc1', 'old', 'new')
    except release.Stop as stop:
        result, details = stop.state, stop.details
    assert result == state
    assert details['recovery'] == '/opt/gamerhq/reviewed-update.Ab12Cd'
    assert starts == ([] if restart is None else ['old'])
    # The SSH output lands in a public Actions log.
    assert 'member-name' not in (tmp_path / 'public.log').read_text()
    assert 'member-name' in (tmp_path / 'full.log').read_text()


def test_installer_pins_the_exact_program():
    script = (ROOT / 'deploy/production/install-release-access.sh').read_text()
    pinned = next(line.split('=', 1)[1] for line in script.splitlines() if line.startswith('PROGRAM_SHA256='))
    assert pinned == hashlib.sha256((ROOT / 'tools/production_release.py').read_bytes()).hexdigest()
    assert 'restrict,command=' in script and 'NOPASSWD: %s request *' in script


def test_scripts_parse_and_client_rejects_other_commands():
    bash = shutil.which('bash')
    if bash is None:
        pytest.skip('Bash unavailable')
    client = ROOT / 'scripts/production-release-client.sh'
    for path in (client, ROOT / 'deploy/production/install-release-access.sh'):
        subprocess.run([bash, '-n', str(path)], check=True)
    for request in ('', 'id', 'status 1-1; id'):
        assert subprocess.run([bash, str(client), request], capture_output=True).returncode == 2


def test_server_access_needs_the_protected_environment_and_an_owner_approval():
    workflow = (ROOT / '.github/workflows/production-release.yml').read_text()
    plan, production = workflow.split('\n  production:\n')
    assert '\n    environment: production\n' in production and 'environment:' not in plan
    assert "github.ref == 'refs/heads/main'" in plan and "workflow_run.event == 'push'" in plan
    # The approval check comes first; the secret reaches only the last step.
    steps = production.split('\n      - ')
    assert steps[1].startswith('name: Confirm the owner approval')
    assert 'secrets.' in steps[-1] and workflow.count('secrets.') == 1
