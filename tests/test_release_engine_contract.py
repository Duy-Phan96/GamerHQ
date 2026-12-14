"""Offline tests of the future R5 engine/client interface contract."""

from dataclasses import FrozenInstanceError
import pytest

from tools.release_engine.contract import (
    ApiRevision, ClientRequirements, EngineInterfaces, Interface,
    Negotiation, Outcome, negotiate,
)


V10 = ApiRevision(1, 0)
V11 = ApiRevision(1, 1)
V20 = ApiRevision(2, 0)
STATUS = frozenset({"status"})
HISTORY = frozenset({"history"})
BOTH = STATUS | HISTORY


def engine(*interfaces):
    return EngineInterfaces(interfaces)


def client(*versions, capabilities=STATUS):
    return ClientRequirements(frozenset(versions), capabilities)


def test_two_clients_use_same_engine():
    available = engine(Interface(V10, STATUS), Interface(V11, BOTH))
    assert negotiate(available, client(V10)) == Negotiation(Outcome.SHARED_INTERFACE, V10)
    assert negotiate(available, client(V10, V11, capabilities=BOTH)) == Negotiation(
        Outcome.SHARED_INTERFACE, V11
    )


def test_highest_explicit_shared_revision_is_selected_independent_of_order():
    for offered in [(V10, V11), (V11, V10)]:
        available = engine(*(Interface(version, STATUS) for version in offered))
        assert negotiate(available, client(V10, V11)).revision == V11


def test_newer_revision_does_not_imply_older_revision_support():
    assert negotiate(engine(Interface(V11, BOTH)), client(V10)) == Negotiation(
        Outcome.NO_SHARED_REVISION
    )


def test_different_major_is_not_implicitly_compatible():
    assert negotiate(engine(Interface(V20, BOTH)), client(V11)) == Negotiation(
        Outcome.NO_SHARED_REVISION
    )


def test_explicit_older_interface_can_satisfy_capabilities():
    available = engine(Interface(V10, BOTH), Interface(V11, STATUS))
    assert negotiate(available, client(V10, V11, capabilities=BOTH)) == Negotiation(
        Outcome.SHARED_INTERFACE, V10
    )


def test_capabilities_cannot_be_combined_across_revisions():
    available = engine(Interface(V10, STATUS), Interface(V11, HISTORY))
    assert negotiate(available, client(V10, V11, capabilities=BOTH)) == Negotiation(
        Outcome.MISSING_CAPABILITIES, missing=("status",)
    )


def test_missing_capabilities_are_deterministic():
    available = engine(Interface(V10, frozenset()))
    assert negotiate(available, client(V10, capabilities=BOTH)) == Negotiation(
        Outcome.MISSING_CAPABILITIES, missing=("history", "status")
    )


def test_empty_capability_requirements_are_supported():
    available = engine(Interface(V10, frozenset()))
    assert negotiate(available, client(V10, capabilities=frozenset())).revision == V10


@pytest.mark.parametrize("major,minor", [(0, 0), (1, -1), (True, 0), (1, False), (1.0, 0), ("1", 0)])
def test_invalid_revision(major, minor):
    with pytest.raises(ValueError, match="INVALID_API_REVISION"):
        ApiRevision(major, minor)


@pytest.mark.parametrize("capabilities", [
    {"status"}, frozenset({1}), frozenset({""}), frozenset({"STATUS"}),
    frozenset({"status;other"}), frozenset({"status\n"}), frozenset({"a" * 81}),
])
def test_invalid_capability_contract(capabilities):
    with pytest.raises(ValueError, match="INVALID_CAPABILITIES"):
        Interface(V10, capabilities)
    with pytest.raises(ValueError, match="INVALID_CAPABILITIES"):
        client(V10, capabilities=capabilities)


def test_duplicate_revision_rejected_even_when_capabilities_match():
    with pytest.raises(ValueError, match="DUPLICATE_API_REVISION"):
        engine(Interface(V10, STATUS), Interface(V10, STATUS))


@pytest.mark.parametrize("interfaces", [(), [], ("1.0",)])
def test_invalid_engine_interfaces(interfaces):
    with pytest.raises(ValueError, match="INVALID_INTERFACES"):
        EngineInterfaces(interfaces)


@pytest.mark.parametrize("revisions", [frozenset(), {V10}, frozenset({"1.0"})])
def test_invalid_client_revisions(revisions):
    with pytest.raises(ValueError, match="INVALID_CLIENT_REVISIONS"):
        ClientRequirements(revisions, STATUS)


def test_untyped_input_is_not_negotiated():
    with pytest.raises(ValueError, match="INVALID_NEGOTIATION_INPUT"):
        negotiate({}, client(V10))
    with pytest.raises(ValueError, match="INVALID_NEGOTIATION_INPUT"):
        negotiate(engine(Interface(V10, STATUS)), {})


def test_interfaces_are_immutable():
    offered = Interface(V10, STATUS)
    with pytest.raises(FrozenInstanceError):
        offered.capabilities = BOTH
