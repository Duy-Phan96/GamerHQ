"""Synthetic composition coverage for existing backup and offline assessment (#528).

No deployment, candidate execution, real environment binding or live data.
"""

from contextlib import closing
import hashlib
import io
import sqlite3

import pytest

from database import db, tenants
from tools import staging_tenant_rehearsal as rehearsal
from tools.release_engine import assessment
from tools.release_engine.artifact import ArtifactIdentity, ByteOutcome
from tools.release_engine.contract import ApiRevision, ClientRequirements


CLIENT = ClientRequirements(
    frozenset({ApiRevision(1, 0)}),
    frozenset({"artifact.bytes", "sqlite.snapshot"}),
)
CANDIDATE = b"synthetic release fixture"
CANDIDATE_ID = ArtifactIdentity(
    len(CANDIDATE), "sha256:" + hashlib.sha256(CANDIDATE).hexdigest(),
)
BINDING = {"applicationId": "90", "guildIds": ["1", "2"]}
BASELINE = {
    "baselineHostCommit": "a" * 40,
    "baselineImage": "sha256:" + "b" * 64,
    "startupOverrideSha256": "c" * 64,
}


def _marker(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        return conn.execute(
            "SELECT value FROM settings WHERE key='r5_tenant_fixture'"
        ).fetchone()


@pytest.fixture
def cohort(tmp_path, monkeypatch):
    primary = tmp_path / "primary.sqlite"
    monkeypatch.setattr(db, "DB_PATH", primary)
    db.init_db()
    store = tenants.GuildTenantStore(
        primary_guild=1, primary_database=primary,
        tenant_directory=tmp_path / "tenants", additional_guilds=(2,),
    )
    store.provision(2)
    sources = {}
    for guild in (1, 2):
        with store.scope(guild) as tenant:
            sources[guild] = tenant.database
            with closing(sqlite3.connect(tenant.database)) as conn:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?)",
                    ("r5_tenant_fixture", str(guild)),
                )
                conn.commit()
    root = tmp_path / "backups"
    root.mkdir()
    return store, sources, root, tmp_path


def _seal(cohort):
    store, _, root, scratch = cohort
    result = rehearsal.retain(store, root, scratch, binding=BASELINE)
    proof = rehearsal.verify_activation_checkpoint(
        root, {**result, **BASELINE}, BINDING, BASELINE,
        verified_at=900, now=1000,
    )
    folder = root / result["backupBatch"]
    rows = {int(row["guildId"]): row for row in proof["tenants"]}
    assert set(rows) == {1, 2}
    assert all(row["restore"] == "PASS" for row in rows.values())
    return folder, rows


def _assessment(path, expected_path, row):
    expected = ArtifactIdentity(
        expected_path.stat().st_size, "sha256:" + row["backupSha256"],
    )
    with path.open("rb") as stream:
        return assessment.assess_offline(
            CLIENT, candidate=io.BytesIO(CANDIDATE),
            candidate_identity=CANDIDATE_ID,
            snapshot=stream, snapshot_identity=expected,
        )


def test_sealed_tenant_snapshots_compose_with_offline_assessment(cohort):
    _, sources, _, _ = cohort
    folder, rows = _seal(cohort)
    saved = {path: path.read_bytes() for path in folder.iterdir()}
    for guild in (1, 2):
        snapshot = folder / f"{guild}.sqlite"
        assert _marker(snapshot) == (str(guild),)
        result = _assessment(snapshot, snapshot, rows[guild])
        assert result.outcome is assessment.AssessmentOutcome.OFFLINE_CHECKS_PASSED
        assert result.snapshot.outcome is ByteOutcome.MATCH
    # Change only a synthetic source after capture. Both retained copies
    # and the receipt must remain unchanged, not follow the source.
    with closing(sqlite3.connect(sources[2])) as conn:
        conn.execute(
            "UPDATE settings SET value='later' WHERE key='r5_tenant_fixture'"
        )
        conn.commit()
    assert _marker(sources[1]) == ("1",)
    assert _marker(sources[2]) == ("later",)
    assert _marker(folder / "2.sqlite") == ("2",)
    assert {path: path.read_bytes() for path in folder.iterdir()} == saved


@pytest.mark.parametrize("guild", [1, 2])
def test_valid_other_tenant_snapshot_cannot_satisfy_expected_bytes(cohort, guild):
    folder, rows = _seal(cohort)
    expected = folder / f"{guild}.sqlite"
    other_guild = 3 - guild
    other = folder / f"{other_guild}.sqlite"
    assert _assessment(other, other, rows[other_guild]).outcome is (
        assessment.AssessmentOutcome.OFFLINE_CHECKS_PASSED
    )
    result = _assessment(other, expected, rows[guild])
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_BYTES_REJECTED
    assert result.snapshot.outcome is not ByteOutcome.MATCH


def test_interrupted_unsealed_batch_counts_toward_retention(cohort, monkeypatch):
    store, sources, root, scratch = cohort

    def interrupt_before_seal():
        raise RuntimeError("synthetic interruption")

    monkeypatch.setattr(rehearsal, "_RETAINED_BATCH_LIMIT", 1)
    with pytest.raises(RuntimeError, match="synthetic interruption"):
        rehearsal.retain(
            store, root, scratch, binding=BASELINE,
            before_seal=interrupt_before_seal,
        )
    batches = list(root.iterdir())
    assert len(batches) == 1
    assert {p.name for p in batches[0].iterdir()} == {"1.sqlite", "2.sqlite"}
    saved = {path: path.read_bytes() for path in batches[0].iterdir()}
    with pytest.raises(PermissionError, match="retention limit reached"):
        rehearsal.retain(store, root, scratch, binding=BASELINE)
    assert list(root.iterdir()) == batches
    assert {path: path.read_bytes() for path in batches[0].iterdir()} == saved
    assert [_marker(sources[guild]) for guild in (1, 2)] == [("1",), ("2",)]
