"""Offline byte-integrity verification of caller-supplied binary streams.

The caller supplies a fresh stream positioned at its beginning, and an
expected identity obtained independently. A match does not authenticate
the expectation, identify a live object or grant release authorization.
This module opens no files, connects to no services and changes no state
other than consuming the supplied stream.
"""

from dataclasses import dataclass
from enum import StrEnum
import hashlib
import hmac
import re
from typing import BinaryIO


_CHUNK_SIZE = 1024 * 1024
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)


@dataclass(frozen=True, slots=True)
class ArtifactIdentity:
    size: int
    sha256: str

    def __post_init__(self):
        if type(self.size) is not int or self.size < 0:
            raise ValueError("INVALID_ARTIFACT_SIZE")
        if type(self.sha256) is not str or _SHA256.fullmatch(self.sha256) is None:
            raise ValueError("INVALID_ARTIFACT_DIGEST")


class ByteOutcome(StrEnum):
    MATCH = "match"
    SIZE_MISMATCH = "size_mismatch"
    DIGEST_MISMATCH = "digest_mismatch"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class ByteVerification:
    outcome: ByteOutcome
    bytes_read: int


def verify_stream(stream: BinaryIO, expected: ArtifactIdentity) -> ByteVerification:
    """Compare actual bytes, reading at most expected.size + 1 on a valid stream.

    Require EOF at exactly the expected size, and compare the SHA-256 of
    the complete contents. Do not retain bytes or expose read exceptions.
    Oversize results count only the prefix consumed, not the total size.
    The caller owns stream lifetime, positioning, source trust and any
    timeout or immutability guarantees. This does not seek or close it.
    """
    if type(expected) is not ArtifactIdentity:
        raise ValueError("INVALID_EXPECTED_IDENTITY")
    digest = hashlib.sha256()
    count = 0
    while True:
        requested = min(_CHUNK_SIZE, expected.size - count + 1)
        try:
            chunk = stream.read(requested)
        except (OSError, ValueError, TypeError, AttributeError):
            return ByteVerification(ByteOutcome.UNREADABLE, count)
        if type(chunk) is not bytes or len(chunk) > requested:
            return ByteVerification(ByteOutcome.UNREADABLE, count)
        if not chunk:
            if count != expected.size:
                return ByteVerification(ByteOutcome.SIZE_MISMATCH, count)
            actual = "sha256:" + digest.hexdigest()
            outcome = (
                ByteOutcome.MATCH
                if hmac.compare_digest(actual, expected.sha256)
                else ByteOutcome.DIGEST_MISMATCH
            )
            return ByteVerification(outcome, count)
        count += len(chunk)
        if count > expected.size:
            return ByteVerification(ByteOutcome.SIZE_MISMATCH, count)
        digest.update(chunk)
