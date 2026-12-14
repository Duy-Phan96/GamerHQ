"""Integrated offline assessment of supplied artifact and snapshot bytes.

No release authorization, live environment binding, candidate execution or
deployment operations. Expected identities and stream provenance remain
caller responsibilities. The SQLite copy is private and disposable.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
import sqlite3
import tempfile
from typing import BinaryIO

from tools import backup_database
from tools.release_engine.artifact import (
    ArtifactIdentity,
    ByteOutcome,
    ByteVerification,
    verify_stream,
)
from tools.release_engine.contract import (
    ApiRevision,
    ClientRequirements,
    EngineInterfaces,
    Interface,
    Negotiation,
    Outcome,
    negotiate,
)


OFFLINE_INTERFACES = EngineInterfaces((
    Interface(ApiRevision(1, 0), frozenset({"artifact.bytes", "sqlite.snapshot"})),
))
# Bound disposable storage for this offline interface; not a live backup limit.
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024


class AssessmentOutcome(StrEnum):
    INTERFACE_UNSUPPORTED = "interface_unsupported"
    SNAPSHOT_LIMIT_EXCEEDED = "snapshot_limit_exceeded"
    CANDIDATE_BYTES_REJECTED = "candidate_bytes_rejected"
    SNAPSHOT_BYTES_REJECTED = "snapshot_bytes_rejected"
    SNAPSHOT_INVALID = "snapshot_invalid"
    CHECK_UNAVAILABLE = "check_unavailable"
    OFFLINE_CHECKS_PASSED = "offline_checks_passed"


@dataclass(frozen=True, slots=True)
class Assessment:
    outcome: AssessmentOutcome
    interface: Negotiation
    candidate: ByteVerification | None = None
    snapshot: ByteVerification | None = None


class _CopyReader:
    """Copy only valid bounded reads into the privately owned file."""

    def __init__(self, source: BinaryIO, destination: BinaryIO):
        self._source = source
        self._destination = destination

    def read(self, size: int) -> bytes:
        data = self._source.read(size)
        if type(data) is bytes and 0 < len(data) <= size:
            if self._destination.write(data) != len(data):
                raise OSError("INCOMPLETE_COPY")
        return data


def assess_offline(
    requirements: ClientRequirements,
    *,
    candidate: BinaryIO,
    candidate_identity: ArtifactIdentity,
    snapshot: BinaryIO,
    snapshot_identity: ArtifactIdentity,
) -> Assessment:
    """Verify supplied streams and the structure of a private SQLite copy.

    Streams must start at byte zero. The snapshot must be a complete
    standalone SQLite backup, not a live DB file or a partial WAL capture.
    Caller-owned streams are consumed but never closed or rewound.
    No candidate contents are executed, extracted or copied to a live path.
    A successful result describes only the checks actually performed.
    """
    if (type(candidate_identity) is not ArtifactIdentity
            or type(snapshot_identity) is not ArtifactIdentity):
        raise ValueError("INVALID_EXPECTED_IDENTITY")
    interface = negotiate(OFFLINE_INTERFACES, requirements)
    if interface.outcome is not Outcome.SHARED_INTERFACE:
        return Assessment(AssessmentOutcome.INTERFACE_UNSUPPORTED, interface)
    if snapshot_identity.size > MAX_SNAPSHOT_BYTES:
        return Assessment(AssessmentOutcome.SNAPSHOT_LIMIT_EXCEEDED, interface)

    candidate_result = verify_stream(candidate, candidate_identity)
    if candidate_result.outcome is not ByteOutcome.MATCH:
        return Assessment(
            AssessmentOutcome.CANDIDATE_BYTES_REJECTED, interface, candidate_result,
        )

    snapshot_result = None
    try:
        with tempfile.TemporaryDirectory(prefix="gamerhq-offline-assessment-") as directory:
            copy = Path(directory) / "snapshot.db"
            with copy.open("xb") as destination:
                snapshot_result = verify_stream(
                    _CopyReader(snapshot, destination), snapshot_identity,
                )
            if snapshot_result.outcome is not ByteOutcome.MATCH:
                return Assessment(
                    AssessmentOutcome.SNAPSHOT_BYTES_REJECTED,
                    interface, candidate_result, snapshot_result,
                )
            try:
                backup_database.verify(copy)
            except (sqlite3.Error, ValueError):
                return Assessment(
                    AssessmentOutcome.SNAPSHOT_INVALID,
                    interface, candidate_result, snapshot_result,
                )
    except OSError:
        return Assessment(
            AssessmentOutcome.CHECK_UNAVAILABLE,
            interface, candidate_result, snapshot_result,
        )
    return Assessment(
        AssessmentOutcome.OFFLINE_CHECKS_PASSED,
        interface, candidate_result, snapshot_result,
    )
