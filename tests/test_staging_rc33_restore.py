"""RC33 paired restore and XP retention regressions using synthetic data only."""
import hashlib
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from tools.staging_automation import rc33_restore as rc
from tools.staging_automation import rc33_packages as packages
from tools.staging_automation.pilot_generation import COHORT
from tools.staging_automation.policy import Denied


@pytest.fixture
def sealed(tmp_path):
    folder = tmp_path / 'tenant-pilot-abcd1234'
    folder.mkdir()
    rows = []
    original = {}
    for guild in COHORT['guildIds']:
        body = ('synthetic fixture for ' + guild).encode()
        (folder / (guild + '.sqlite')).write_bytes(body)
        original[guild] = body
        rows.append({'guildId': int(guild), 'restore': 'PASS',
                     'backupSha256': hashlib.sha256(body).hexdigest()})
    manifest = folder / 'verified.json'
    manifest.write_text(json.dumps({'schemaVersion': 1, 'tenants': rows,
                                    'rollbackRehearsal': 'ACTIVE_PILOT_PASS'}))
    preview = {'backupBatch': folder.name, 'tenantRestores': rows,
               'backupReceiptSha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}
    backend = SimpleNamespace(policy={'tenantPilot': COHORT},
                              profile={'environment': 'staging', 'backupRoot': str(tmp_path),
                                       'stagingGuildId': COHORT['guildIds'][0]})
    return backend, folder, original, preview


def probe_result(argv):
    _, _, event, xp = argv[-4:]
    return {'state': 'PASS', 'version': event, 'progressionVersion': xp,
            'eventStatePreserved': True, 'progressionStatePreserved': True, 'gatewayStarted': False, 'schedulerStarted': False}


@pytest.mark.parametrize('representation', [tuple, list])
def test_exact_four_offline_probes_and_bound_receipt(sealed, representation):
    backend, folder, original, preview = sealed
    preview['tenantRestores'] = representation(preview['tenantRestores'])
    calls = []

    def run(argv, **kwargs):
        guild, primary, version, xp = argv[-4:]
        assert primary == COHORT['guildIds'][0]
        assert kwargs['stdin'].read() == original[guild]
        probe = argv[argv.index('-c') + 1]
        compile(probe, '<rc33-paired-restore>', 'exec')
        assert 'def progression_state(path):' in probe
        assert 'progression_state(path) == xp_before' in probe
        assert 'event_records(path) == event_before' in probe
        assert "load_external_skill_packages(runtime, ('event-manager', 'progression'))" in probe
        assert 'await skill.health_check(ctx)' in probe
        assert 'enable_skill(' not in probe and 'start_scheduler(' not in probe and 'bot.run(' not in probe
        assert argv[argv.index('--network') + 1] == 'none'
        assert '--read-only' in argv and '--no-healthcheck' in argv
        assert not set(argv) & {'--volume', '--mount', '--env', '-v', '-e'}
        image = argv[argv.index('--entrypoint') + 2]
        assert image in (packages.CANDIDATE_IMAGE, packages.BASELINE_IMAGE)
        assert (version, xp) == (('0.1.12' if image == packages.CANDIDATE_IMAGE else '0.1.11'), '0.3.0')
        calls.append((guild, image))
        return SimpleNamespace(stdout=json.dumps(probe_result(argv)).encode())

    proof = rc.rehearse_restored_tenants(backend, packages.CANDIDATE_IMAGE,
                                        packages.BASELINE_IMAGE, preview, run=run)
    assert set(calls) == {(guild, image) for guild in COHORT['guildIds']
                          for image in (packages.CANDIDATE_IMAGE, packages.BASELINE_IMAGE)}
    assert len(calls) == 4
    prepared = {'candidateImage': packages.CANDIDATE_IMAGE, 'preview': preview,
                'restoreStartupRehearsal': proof}
    rc.verify_restore_rehearsal(prepared)
    assert proof == rc.restore_receipt(preview['backupReceiptSha256'])
    assert proof['state'] == 'DUAL_TENANT_RC33_RESTORE_PASS'
    for key in proof:
        with pytest.raises(Denied):
            rc.verify_restore_rehearsal({**prepared, 'restoreStartupRehearsal': {**proof, key: 'wrong'}})
    for key, value in (('gatewayStarted', 0), ('schedulerStarted', 0), ('progressionStatePreserved', 1)):
        with pytest.raises(Denied):
            rc.verify_restore_rehearsal({**prepared, 'restoreStartupRehearsal': {**proof, key: value}})
    assert all((folder / (guild + '.sqlite')).read_bytes() == body for guild, body in original.items())


@pytest.mark.parametrize('patch', [
    {'version':'0.1.11'}, {'eventStatePreserved':False}, {'eventStatePreserved':1}, {'progressionVersion':'0.2.0'}, {'progressionStatePreserved':False},
    {'progressionStatePreserved':1}, {'gatewayStarted':True}, {'schedulerStarted':True},
    {'state':'FAIL'},
])
def test_probe_rejects_bad_candidate_proof(sealed, patch):
    backend, _, _, preview = sealed
    def run(argv, **kwargs):
        return SimpleNamespace(stdout=json.dumps({**probe_result(argv), **patch}).encode())
    with pytest.raises(Denied, match='OFFLINE_PROBE_FAILED'):
        rc.rehearse_restored_tenants(backend, packages.CANDIDATE_IMAGE,
                                    packages.BASELINE_IMAGE, preview, run=run)


def test_wrong_image_manifest_and_tampered_snapshot_rejected_before_probe(sealed):
    backend, folder, _, preview = sealed
    def run(*args, **kwargs):
        pytest.fail('must not launch probe')
    for candidate, fallback, data in (
        (packages.BASELINE_IMAGE, packages.BASELINE_IMAGE, preview),
        (packages.CANDIDATE_IMAGE, packages.PUBLIC_IMAGE, preview),
        (packages.CANDIDATE_IMAGE, packages.BASELINE_IMAGE, {**preview,'backupReceiptSha256':'0'*64}),
        (packages.CANDIDATE_IMAGE, packages.BASELINE_IMAGE, {**preview,'tenantRestores':list(reversed(preview['tenantRestores']))}),
    ):
        with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
            rc.rehearse_restored_tenants(backend, candidate, fallback, data, run=run)
    (folder / (COHORT['guildIds'][0] + '.sqlite')).write_bytes(b'tampered')
    with pytest.raises(Denied, match='PILOT_CHECKPOINT_REJECTED'):
        rc.rehearse_restored_tenants(backend, packages.CANDIDATE_IMAGE,
                                    packages.BASELINE_IMAGE, preview, run=run)


def test_snapshot_tracks_all_xp_rows_lifecycle_and_cutover(tmp_path):
    path = tmp_path / 'copy.sqlite'
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
        CREATE TABLE skill_guild_state(guild_id INTEGER, skill_id TEXT, installed INTEGER, configured INTEGER,
                                       enabled INTEGER, version TEXT, updated_at INTEGER);
        CREATE TABLE skill_storage(guild_id INTEGER, skill_id TEXT, storage_key TEXT, value_json TEXT, updated_at INTEGER);
        CREATE TABLE settings(key TEXT, value TEXT);
        INSERT INTO skill_guild_state VALUES(1,'progression',1,1,1,'0.2.0',10);
        INSERT INTO skill_storage VALUES(1,'progression','config','{}',10);
        INSERT INTO skill_storage VALUES(1,'progression','member:42','{"xp":25}',10);
        INSERT INTO skill_storage VALUES(2,'progression','member:43','{"xp":50}',10);
        INSERT INTO skill_storage VALUES(1,'event-manager','event:1','{}',10);
        INSERT INTO settings VALUES('progression_event_completion_not_before:1','1700000000');
        """)
        before = rc.progression_state(path)
        assert before['lifecycle'][0][2:5] == (1,1,1)
        assert len(before['storage']) == 3 and len(before['settings']) == 1
        conn.execute("UPDATE skill_storage SET value_json='{}' WHERE skill_id='event-manager'")
        conn.commit()
        assert rc.progression_state(path) == before
        for sql in (
            "UPDATE skill_storage SET value_json='{}' WHERE guild_id=2",
            "UPDATE skill_guild_state SET enabled=0 WHERE guild_id=1",
            "DELETE FROM settings WHERE key LIKE 'progression%'",
        ):
            conn.execute(sql)
            conn.commit()
            after = rc.progression_state(path)
            assert after != before
            before = after


def test_event_records_detect_changes(tmp_path):
    path = tmp_path / 'event.sqlite'
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
        CREATE TABLE skill_guild_state(guild_id INTEGER, skill_id TEXT, enabled INTEGER);
        CREATE TABLE skill_storage(guild_id INTEGER, skill_id TEXT, storage_key TEXT, value_json TEXT);
        CREATE TABLE skill_managed_resources(guild_id INTEGER, skill_id TEXT, resource_key TEXT, state_json TEXT);
        CREATE TABLE skill_domain_authority(guild_id INTEGER, domain TEXT, owner TEXT);
        INSERT INTO skill_storage VALUES(1,'event-manager','invite-notification.v1:1:2:3','{}');
        INSERT INTO skill_storage VALUES(2,'event-manager','reminder.v2:1:2:3','{}');
        INSERT INTO skill_storage VALUES(1,'event-manager','completion.v1:1','{}');
        INSERT INTO skill_managed_resources VALUES(1,'event-manager','voice:1','{}');
        """)
        before = rc.event_records(path)
        for sql in ("UPDATE skill_storage SET value_json='null' WHERE storage_key LIKE 'invite%'", "DELETE FROM skill_storage WHERE guild_id=2", "DELETE FROM skill_storage WHERE storage_key LIKE 'completion%'", "UPDATE skill_managed_resources SET state_json='null'"):
            conn.execute(sql)
            conn.commit()
            after = rc.event_records(path)
            assert after != before
            before = after
