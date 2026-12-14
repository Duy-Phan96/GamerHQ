"""Synthetic unit tests for the future R5 descriptive state model."""

from dataclasses import FrozenInstanceError
from uuid import UUID

import pytest

from tools.release_engine.status import Observation, ObservationKind as Kind, Phase, Status, observe


OPERATION = UUID(int=1)
OTHER_OPERATION = UUID(int=2)
NORMAL = (
    (Kind.CHECKS_STARTED, Phase.CHECKING),
    (Kind.CHECKS_PASSED, Phase.AWAITING_APPROVAL),
    (Kind.EXECUTION_OBSERVED, Phase.EXECUTING),
    (Kind.VERIFICATION_STARTED, Phase.VERIFYING),
    (Kind.VERIFICATION_PASSED, Phase.COMPLETED),
)


def report(*kinds):
    result = Status(OPERATION)
    for index, kind in enumerate(kinds, 1):
        result = observe(result, Observation(OPERATION, index, kind))
    return result


def test_normal_observed_lifecycle():
    result = Status(OPERATION)
    for index, (kind, phase) in enumerate(NORMAL, 1):
        previous = result
        result = observe(previous, Observation(OPERATION, index, kind))
        assert result == Status(OPERATION, phase, index)
        assert previous.sequence == index - 1


@pytest.mark.parametrize("prefix", [(), (Kind.CHECKS_STARTED,),
                                     (Kind.CHECKS_STARTED, Kind.CHECKS_PASSED)])
def test_cancellation_reported_before_execution(prefix):
    result = report(*prefix, Kind.CANCELLED)
    assert result.phase is Phase.CANCELLED


def test_rejected_check_is_not_completion():
    assert report(Kind.CHECKS_STARTED, Kind.CHECKS_REJECTED).phase is Phase.REJECTED


@pytest.mark.parametrize("steps", range(5))
def test_uncertain_observation_is_reported_as_review_required(steps):
    result = report(*(kind for kind, _ in NORMAL[:steps]), Kind.UNCERTAINTY_OBSERVED)
    assert result.phase is Phase.REVIEW_REQUIRED


@pytest.mark.parametrize("phase", [Phase.COMPLETED, Phase.CANCELLED, Phase.REJECTED,
                                   Phase.REVIEW_REQUIRED])
@pytest.mark.parametrize("kind", list(Kind))
def test_terminal_status_cannot_be_advanced(phase, kind):
    result = Status(OPERATION, phase, 6)
    with pytest.raises(ValueError, match="INVALID_TRANSITION"):
        observe(result, Observation(OPERATION, 7, kind))


@pytest.mark.parametrize("kind", [Kind.CHECKS_PASSED, Kind.EXECUTION_OBSERVED,
                                  Kind.VERIFICATION_STARTED, Kind.VERIFICATION_PASSED])
def test_requested_status_does_not_skip_checks(kind):
    with pytest.raises(ValueError, match="INVALID_TRANSITION"):
        observe(Status(OPERATION), Observation(OPERATION, 1, kind))


def test_execution_cannot_be_relabelled_as_cancelled():
    result = report(Kind.CHECKS_STARTED, Kind.CHECKS_PASSED, Kind.EXECUTION_OBSERVED)
    with pytest.raises(ValueError, match="INVALID_TRANSITION"):
        observe(result, Observation(OPERATION, 4, Kind.CANCELLED))


def test_unrelated_operation_is_rejected():
    with pytest.raises(ValueError, match="OPERATION_MISMATCH"):
        observe(Status(OPERATION), Observation(OTHER_OPERATION, 1, Kind.CHECKS_STARTED))


@pytest.mark.parametrize("sequence", [1, 3, 10])
def test_noncontiguous_sequence_is_rejected(sequence):
    result = report(Kind.CHECKS_STARTED)
    with pytest.raises(ValueError, match="NONCONTIGUOUS_SEQUENCE"):
        observe(result, Observation(OPERATION, sequence, Kind.CHECKS_PASSED))


@pytest.mark.parametrize("sequence", [-1, True, 1.0, "1"])
def test_invalid_sequence_type_or_value(sequence):
    with pytest.raises(ValueError, match="INVALID_SEQUENCE"):
        Status(OPERATION, sequence=sequence)
    with pytest.raises(ValueError, match="INVALID_SEQUENCE"):
        Observation(OPERATION, sequence, Kind.CHECKS_STARTED)


def test_invalid_initial_status():
    with pytest.raises(ValueError, match="INVALID_INITIAL_STATUS"):
        Status(OPERATION, Phase.CHECKING, 0)
    with pytest.raises(ValueError, match="INVALID_INITIAL_STATUS"):
        Status(OPERATION, Phase.REQUESTED, 1)


def test_status_is_immutable():
    result = Status(OPERATION)
    with pytest.raises(FrozenInstanceError):
        result.phase = Phase.COMPLETED


def test_untyped_input_is_not_interpreted_as_observation():
    with pytest.raises(ValueError, match="INVALID_STATUS_OR_OBSERVATION"):
        observe(Status(OPERATION), {"kind": "verification_passed"})
    with pytest.raises(ValueError, match="INVALID_OBSERVATION_KIND"):
        Observation(OPERATION, 1, "checks_started")
    with pytest.raises(ValueError, match="INVALID_PHASE"):
        Status(OPERATION, "requested")
    with pytest.raises(ValueError, match="INVALID_OPERATION_ID"):
        Status("operation")
