"""Versioned interface negotiation for the future R5 engine and its clients.

This is an ordinary software API contract, not evidence that an installed
engine is trusted or that an application, environment or release is safe.
It has no adapters, I/O, authorization or executable deployment operations.
"""

from dataclasses import dataclass
from enum import StrEnum
import re


_CAPABILITY = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*", re.ASCII)


@dataclass(frozen=True, order=True, slots=True)
class ApiRevision:
    major: int
    minor: int

    def __post_init__(self):
        if (type(self.major) is not int or type(self.minor) is not int
                or self.major < 1 or self.minor < 0):
            raise ValueError("INVALID_API_REVISION")


def _check_capabilities(value):
    if (type(value) is not frozenset
            or any(type(item) is not str or len(item) > 80
                   or _CAPABILITY.fullmatch(item) is None for item in value)):
        raise ValueError("INVALID_CAPABILITIES")


@dataclass(frozen=True, slots=True)
class Interface:
    revision: ApiRevision
    capabilities: frozenset[str]

    def __post_init__(self):
        if type(self.revision) is not ApiRevision:
            raise ValueError("INVALID_API_REVISION")
        _check_capabilities(self.capabilities)


@dataclass(frozen=True, slots=True)
class EngineInterfaces:
    interfaces: tuple[Interface, ...]

    def __post_init__(self):
        if (type(self.interfaces) is not tuple or not self.interfaces
                or any(type(item) is not Interface for item in self.interfaces)):
            raise ValueError("INVALID_INTERFACES")
        if len({item.revision for item in self.interfaces}) != len(self.interfaces):
            raise ValueError("DUPLICATE_API_REVISION")


@dataclass(frozen=True, slots=True)
class ClientRequirements:
    revisions: frozenset[ApiRevision]
    capabilities: frozenset[str]

    def __post_init__(self):
        if (type(self.revisions) is not frozenset or not self.revisions
                or any(type(item) is not ApiRevision for item in self.revisions)):
            raise ValueError("INVALID_CLIENT_REVISIONS")
        _check_capabilities(self.capabilities)


class Outcome(StrEnum):
    SHARED_INTERFACE = "shared_interface"
    NO_SHARED_REVISION = "no_shared_revision"
    MISSING_CAPABILITIES = "missing_capabilities"


@dataclass(frozen=True, slots=True)
class Negotiation:
    outcome: Outcome
    revision: ApiRevision | None = None
    missing: tuple[str, ...] = ()


def negotiate(engine: EngineInterfaces, client: ClientRequirements) -> Negotiation:
    """Choose the highest explicitly shared revision satisfying the client.

    Never infer backwards compatibility from version numbering. Capabilities
    belong to a particular revision; they cannot be combined across revisions.
    A positive result describes interface agreement only, not operational
    compatibility or release authorization.
    """
    if type(engine) is not EngineInterfaces or type(client) is not ClientRequirements:
        raise ValueError("INVALID_NEGOTIATION_INPUT")
    common = sorted(
        (item for item in engine.interfaces if item.revision in client.revisions),
        key=lambda item: item.revision,
        reverse=True,
    )
    if not common:
        return Negotiation(Outcome.NO_SHARED_REVISION)
    for item in common:
        if client.capabilities <= item.capabilities:
            return Negotiation(Outcome.SHARED_INTERFACE, item.revision)
    # Diagnostic for the highest shared revision, not a selected interface.
    return Negotiation(
        Outcome.MISSING_CAPABILITIES,
        missing=tuple(sorted(client.capabilities - common[0].capabilities)),
    )
