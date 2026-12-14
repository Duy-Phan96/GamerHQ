"""Pure operator-status model for a future, independently qualified engine.

Observations describe events already established by a trusted lifecycle
implementation. This module neither establishes that trust nor grants
authorization. It performs no I/O, persists no state and executes no actions.
An ambiguous operation remains review-required; this model cannot clear it.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID


class Phase(StrEnum):
    REQUESTED = "requested"
    CHECKING = "checking"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    REVIEW_REQUIRED = "review_required"


class ObservationKind(StrEnum):
    CHECKS_STARTED = "checks_started"
    CHECKS_PASSED = "checks_passed"
    CHECKS_REJECTED = "checks_rejected"
    CANCELLED = "cancelled"
    EXECUTION_OBSERVED = "execution_observed"
    VERIFICATION_STARTED = "verification_started"
    VERIFICATION_PASSED = "verification_passed"
    UNCERTAINTY_OBSERVED = "uncertainty_observed"


_TRANSITIONS = MappingProxyType({
    (Phase.REQUESTED, ObservationKind.CHECKS_STARTED): Phase.CHECKING,
    (Phase.REQUESTED, ObservationKind.CANCELLED): Phase.CANCELLED,
    (Phase.CHECKING, ObservationKind.CHECKS_PASSED): Phase.AWAITING_APPROVAL,
    (Phase.CHECKING, ObservationKind.CHECKS_REJECTED): Phase.REJECTED,
    (Phase.CHECKING, ObservationKind.CANCELLED): Phase.CANCELLED,
    (Phase.AWAITING_APPROVAL, ObservationKind.CANCELLED): Phase.CANCELLED,
    (Phase.AWAITING_APPROVAL, ObservationKind.EXECUTION_OBSERVED): Phase.EXECUTING,
    (Phase.EXECUTING, ObservationKind.VERIFICATION_STARTED): Phase.VERIFYING,
    (Phase.VERIFYING, ObservationKind.VERIFICATION_PASSED): Phase.COMPLETED,
    (Phase.REQUESTED, ObservationKind.UNCERTAINTY_OBSERVED): Phase.REVIEW_REQUIRED,
    (Phase.CHECKING, ObservationKind.UNCERTAINTY_OBSERVED): Phase.REVIEW_REQUIRED,
    (Phase.AWAITING_APPROVAL, ObservationKind.UNCERTAINTY_OBSERVED): Phase.REVIEW_REQUIRED,
    (Phase.EXECUTING, ObservationKind.UNCERTAINTY_OBSERVED): Phase.REVIEW_REQUIRED,
    (Phase.VERIFYING, ObservationKind.UNCERTAINTY_OBSERVED): Phase.REVIEW_REQUIRED,
})


@dataclass(frozen=True, slots=True)
class Status:
    operation_id: UUID
    phase: Phase = Phase.REQUESTED
    sequence: int = 0

    def __post_init__(self):
        if not isinstance(self.operation_id, UUID):
            raise ValueError("INVALID_OPERATION_ID")
        if not isinstance(self.phase, Phase):
            raise ValueError("INVALID_PHASE")
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("INVALID_SEQUENCE")
        if (self.phase is Phase.REQUESTED) != (self.sequence == 0):
            raise ValueError("INVALID_INITIAL_STATUS")


@dataclass(frozen=True, slots=True)
class Observation:
    operation_id: UUID
    sequence: int
    kind: ObservationKind

    def __post_init__(self):
        if not isinstance(self.operation_id, UUID):
            raise ValueError("INVALID_OPERATION_ID")
        if type(self.sequence) is not int or self.sequence <= 0:
            raise ValueError("INVALID_SEQUENCE")
        if not isinstance(self.kind, ObservationKind):
            raise ValueError("INVALID_OBSERVATION_KIND")


def observe(status: Status, observation: Observation) -> Status:
    """Return a new descriptive status; never authorize or execute an action.

    Reject foreign, repeated, skipped and out-of-order observations. Terminal
    statuses cannot be advanced by this interface. Establishing durable,
    authenticated observations is the responsibility of a future reviewed
    implementation, not a property of these in-memory values.
    """
    if not isinstance(status, Status) or not isinstance(observation, Observation):
        raise ValueError("INVALID_STATUS_OR_OBSERVATION")
    if status.operation_id != observation.operation_id:
        raise ValueError("OPERATION_MISMATCH")
    if observation.sequence != status.sequence + 1:
        raise ValueError("NONCONTIGUOUS_SEQUENCE")
    phase = _TRANSITIONS.get((status.phase, observation.kind))
    if phase is None:
        raise ValueError("INVALID_TRANSITION")
    return replace(status, phase=phase, sequence=observation.sequence)
