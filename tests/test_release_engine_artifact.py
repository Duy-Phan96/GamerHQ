"""Actual-byte tests for the offline artifact integrity component."""

from dataclasses import FrozenInstanceError
import hashlib
import io

import pytest

from tools.release_engine.artifact import (
    ArtifactIdentity,
    ByteOutcome,
    ByteVerification,
    verify_stream,
)


def identity(data):
    return ArtifactIdentity(len(data), "sha256:" + hashlib.sha256(data).hexdigest())


@pytest.mark.parametrize("data", [b"", b"fixture", b"fixture" * 400000])
def test_actual_file_matches_without_closing(tmp_path, data):
    path = tmp_path / "fixture.bin"
    path.write_bytes(data)
    with path.open("rb") as stream:
        assert verify_stream(stream, identity(data)) == ByteVerification(
            ByteOutcome.MATCH, len(data)
        )
        assert not stream.closed
        assert stream.tell() == len(data)
    assert path.read_bytes() == data


def test_equal_length_changed_bytes_are_detected():
    assert verify_stream(io.BytesIO(b"changed"), identity(b"fixture")) == ByteVerification(
        ByteOutcome.DIGEST_MISMATCH, 7
    )


@pytest.mark.parametrize("data", [b"", b"fix", b"fixtur"])
def test_truncated_stream(data):
    assert verify_stream(io.BytesIO(data), identity(b"fixture")) == ByteVerification(
        ByteOutcome.SIZE_MISMATCH, len(data)
    )


def test_trailing_bytes_are_detected_without_reading_remainder():
    stream = io.BytesIO(b"fixture" + b"x" * 100000)
    assert verify_stream(stream, identity(b"fixture")) == ByteVerification(
        ByteOutcome.SIZE_MISMATCH, 8
    )
    assert stream.tell() == 8


def test_empty_expected_content_with_extra_byte():
    assert verify_stream(io.BytesIO(b"x"), identity(b"")) == ByteVerification(
        ByteOutcome.SIZE_MISMATCH, 1
    )


def test_digest_match_cannot_override_wrong_size():
    expected = ArtifactIdentity(20, identity(b"fixture").sha256)
    assert verify_stream(io.BytesIO(b"fixture"), expected).outcome is ByteOutcome.SIZE_MISMATCH


class ShortReads(io.BytesIO):
    def read(self, size=-1):
        assert 0 < size <= 1024 * 1024
        return super().read(min(size, 3))


def test_short_nonempty_reads_are_not_treated_as_eof():
    assert verify_stream(ShortReads(b"fixture"), identity(b"fixture")) == ByteVerification(
        ByteOutcome.MATCH, 7
    )


class ReadError:
    def __init__(self):
        self.calls = 0

    def read(self, size):
        self.calls += 1
        if self.calls == 1:
            return b"fix"
        raise OSError("private diagnostic detail")


def test_read_failure_after_partial_content():
    result = verify_stream(ReadError(), identity(b"fixture"))
    assert result == ByteVerification(ByteOutcome.UNREADABLE, 3)
    assert "private diagnostic detail" not in repr(result)


def test_closed_stream_is_unreadable():
    stream = io.BytesIO(b"fixture")
    stream.close()
    assert verify_stream(stream, identity(b"fixture")) == ByteVerification(
        ByteOutcome.UNREADABLE, 0
    )


@pytest.mark.parametrize("value", [None, "text", bytearray(b"f"), b"x" * 100])
def test_invalid_read_contract(value):
    class InvalidReader:
        def read(self, size):
            return value

    assert verify_stream(InvalidReader(), identity(b"fixture")) == ByteVerification(
        ByteOutcome.UNREADABLE, 0
    )


@pytest.mark.parametrize("size", [-1, True, 1.0, "7"])
def test_invalid_expected_size(size):
    with pytest.raises(ValueError, match="INVALID_ARTIFACT_SIZE"):
        ArtifactIdentity(size, identity(b"fixture").sha256)


@pytest.mark.parametrize("digest", ["", "sha256:abc", "sha256:" + "G" * 64,
                                    "SHA256:" + "a" * 64, 123])
def test_invalid_expected_digest(digest):
    with pytest.raises(ValueError, match="INVALID_ARTIFACT_DIGEST"):
        ArtifactIdentity(7, digest)


def test_invalid_expected_identity():
    with pytest.raises(ValueError, match="INVALID_EXPECTED_IDENTITY"):
        verify_stream(io.BytesIO(b"fixture"), {})


def test_identity_is_immutable():
    expected = identity(b"fixture")
    with pytest.raises(FrozenInstanceError):
        expected.size = 0
