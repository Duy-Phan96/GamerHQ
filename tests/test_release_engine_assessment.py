"""Integrated assessment uses disposable streams and artificial databases only."""

from contextlib import closing
import hashlib
import io
import sqlite3

import pytest

from database import db
from tools import backup_database
from tools.release_engine import assessment
from tools.release_engine.artifact import ArtifactIdentity, ByteOutcome
from tools.release_engine.contract import ApiRevision, ClientRequirements


def identity(data):
    return ArtifactIdentity(len(data), "sha256:" + hashlib.sha256(data).hexdigest())


def requirements(*capabilities, revision=ApiRevision(1, 0)):
    return ClientRequirements(frozenset({revision}), frozenset(capabilities))


CLIENT = requirements("artifact.bytes", "sqlite.snapshot")
CANDIDATE = b"offline candidate fixture"


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    monkeypatch.setattr(db, "DB_PATH", source)
    db.init_db()
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("INSERT INTO settings VALUES ('r5_fixture', 'preserve')")
        conn.commit()
    saved = backup_database.backup_database(tmp_path / "saved.db", source=source)
    return saved


def assess(candidate, snapshot, *, client=CLIENT, candidate_expected=None,
           snapshot_expected=None):
    return assessment.assess_offline(
        client,
        candidate=io.BytesIO(candidate),
        candidate_identity=identity(candidate) if candidate_expected is None else candidate_expected,
        snapshot=io.BytesIO(snapshot),
        snapshot_identity=identity(snapshot) if snapshot_expected is None else snapshot_expected,
    )


def test_actual_backup_and_candidate_pass_without_changing_original(snapshot, monkeypatch):
    before = snapshot.read_bytes()
    checked = []
    verify = backup_database.verify

    def observe_copy(path):
        checked.append(path)
        assert path != snapshot
        assert path.read_bytes() == before
        verify(path)

    monkeypatch.setattr(backup_database, "verify", observe_copy)
    with snapshot.open("rb") as stream:
        candidate_stream = io.BytesIO(CANDIDATE)
        result = assessment.assess_offline(
            CLIENT,
            candidate=candidate_stream,
            candidate_identity=identity(CANDIDATE),
            snapshot=stream,
            snapshot_identity=identity(before),
        )
        assert not stream.closed
        assert not candidate_stream.closed
        assert stream.tell() == len(before)
    assert result.outcome is assessment.AssessmentOutcome.OFFLINE_CHECKS_PASSED
    assert result.interface.revision == ApiRevision(1, 0)
    assert result.candidate.outcome is ByteOutcome.MATCH
    assert result.snapshot.outcome is ByteOutcome.MATCH
    assert len(checked) == 1
    assert not checked[0].parent.exists()
    assert snapshot.read_bytes() == before


@pytest.mark.parametrize("client", [
    requirements("artifact.bytes", revision=ApiRevision(2, 0)),
    requirements("unavailable.capability"),
])
def test_unsupported_interface_reads_nothing(client):
    candidate = io.BytesIO(CANDIDATE)
    snapshot = io.BytesIO(b"snapshot")
    result = assessment.assess_offline(
        client, candidate=candidate, candidate_identity=identity(CANDIDATE),
        snapshot=snapshot, snapshot_identity=identity(b"snapshot"),
    )
    assert result.outcome is assessment.AssessmentOutcome.INTERFACE_UNSUPPORTED
    assert candidate.tell() == snapshot.tell() == 0
    assert result.candidate is result.snapshot is None


def test_snapshot_size_limit_is_checked_before_reading_any_stream():
    candidate = io.BytesIO(CANDIDATE)
    snapshot = io.BytesIO(b"")
    expected = ArtifactIdentity(assessment.MAX_SNAPSHOT_BYTES + 1, identity(b"").sha256)
    result = assessment.assess_offline(
        CLIENT, candidate=candidate, candidate_identity=identity(CANDIDATE),
        snapshot=snapshot, snapshot_identity=expected,
    )
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_LIMIT_EXCEEDED
    assert candidate.tell() == snapshot.tell() == 0


@pytest.mark.parametrize("changed", [b"x" * len(CANDIDATE), CANDIDATE[:-1], CANDIDATE + b"x"])
def test_candidate_failure_does_not_consume_snapshot(changed):
    snapshot = io.BytesIO(b"snapshot")
    result = assessment.assess_offline(
        CLIENT, candidate=io.BytesIO(changed), candidate_identity=identity(CANDIDATE),
        snapshot=snapshot, snapshot_identity=identity(b"snapshot"),
    )
    assert result.outcome is assessment.AssessmentOutcome.CANDIDATE_BYTES_REJECTED
    assert result.candidate.outcome is not ByteOutcome.MATCH
    assert result.snapshot is None
    assert snapshot.tell() == 0


@pytest.mark.parametrize("data", [b"x" * 7, b"fixture-extra", b"fix"])
def test_snapshot_mismatch_never_reaches_sqlite_check(data, monkeypatch):
    def unexpected(_):
        pytest.fail("unverified snapshot reached SQLite checker")

    monkeypatch.setattr(backup_database, "verify", unexpected)
    result = assess(CANDIDATE, data, snapshot_expected=identity(b"fixture"))
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_BYTES_REJECTED
    assert result.candidate.outcome is ByteOutcome.MATCH
    assert result.snapshot.outcome is not ByteOutcome.MATCH


def test_matching_digest_is_not_proof_of_database_validity():
    result = assess(CANDIDATE, b"not a database")
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_INVALID
    assert result.snapshot.outcome is ByteOutcome.MATCH


def test_valid_sqlite_without_application_schema_is_rejected(tmp_path):
    path = tmp_path / "unrelated.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
        conn.commit()
    result = assess(CANDIDATE, path.read_bytes())
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_INVALID


def test_unreadable_snapshot_rejected_without_exposing_diagnostics():
    class Reader:
        def read(self, size):
            raise OSError("private diagnostic detail")

    result = assessment.assess_offline(
        CLIENT, candidate=io.BytesIO(CANDIDATE), candidate_identity=identity(CANDIDATE),
        snapshot=Reader(), snapshot_identity=identity(b"fixture"),
    )
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_BYTES_REJECTED
    assert result.snapshot.outcome is ByteOutcome.UNREADABLE
    assert "private diagnostic detail" not in repr(result)


def test_temporary_storage_failure_is_not_a_pass(monkeypatch):
    def unavailable(**kwargs):
        raise OSError("private diagnostic detail")

    monkeypatch.setattr(assessment.tempfile, "TemporaryDirectory", unavailable)
    result = assess(CANDIDATE, b"fixture")
    assert result.outcome is assessment.AssessmentOutcome.CHECK_UNAVAILABLE
    assert result.snapshot is None
    assert "private diagnostic detail" not in repr(result)


def test_sqlite_failure_cleans_private_copy(monkeypatch):
    paths = []

    def invalid(path):
        paths.append(path)
        raise sqlite3.DatabaseError("private diagnostic detail")

    monkeypatch.setattr(backup_database, "verify", invalid)
    result = assess(CANDIDATE, b"fixture")
    assert result.outcome is assessment.AssessmentOutcome.SNAPSHOT_INVALID
    assert len(paths) == 1
    assert not paths[0].parent.exists()
    assert "private diagnostic detail" not in repr(result)


def test_invalid_expected_identity_rejected_before_stream_access():
    stream = io.BytesIO(CANDIDATE)
    with pytest.raises(ValueError, match="INVALID_EXPECTED_IDENTITY"):
        assessment.assess_offline(
            CLIENT, candidate=stream, candidate_identity={},
            snapshot=io.BytesIO(b""), snapshot_identity=identity(b""),
        )
    assert stream.tell() == 0
