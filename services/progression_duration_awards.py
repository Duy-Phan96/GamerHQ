"""Uncalled internal duration-XP planning foundation for #511.

No registration, policy activation, delivery, acknowledgement or persistence.
Do not pass Appreciation seconds here: automatic XP eligibility needs its
own reviewed policy over the common verified observation evidence.
"""
from dataclasses import dataclass
import re

QUALIFIED_SECONDS = 3600
MAX_MEMBERS = 500
MAX_TIMESTAMP = 4_102_444_800


def _identity(value):
    return type(value) is int and 0 < value < 2**64


def _timestamp(value):
    return type(value) is int and 0 < value <= MAX_TIMESTAMP


@dataclass(frozen=True)
class QualifiedDuration:
    member_id: int
    eligible_seconds: int
    hosted_seconds: int


@dataclass(frozen=True)
class FinalDurationEvidence:
    """Internal reviewed producer projection, not a wire contract."""
    guild_id: int
    event_id: str
    start_at: int
    scheduled_end_at: int
    completed_at: int
    native: bool
    status: str
    official: bool
    epoch: int
    members: tuple[QualifiedDuration, ...]


def award_mode(start_at, *, epoch, legacy_receipt_exists):
    """Select by occurrence start, never completion time.

    An existing old receipt at/after the new epoch is an unresolved conflict,
    not authority to discard it or re-award. An unset epoch leaves old mode.
    Future caller must verify the old receipt in authoritative tenant storage.
    """
    if not _timestamp(start_at) or type(legacy_receipt_exists) is not bool:
        raise ValueError("Invalid occurrence award mode evidence.")
    if epoch is None:
        return "legacy"
    if not _timestamp(epoch):
        raise ValueError("Invalid duration award epoch.")
    if start_at < epoch:
        return "legacy"
    if legacy_receipt_exists:
        return "conflict"
    return "duration"


def plan_duration_awards(evidence, *, guild_id, epoch, now, legacy_receipt_exists):
    """Return canonical activity payloads only; does not execute them.

    Fail closed on ambiguous historical host policy, incomplete/short/cancelled
    sessions, or incompatible activation. No roster or current-owner shortcut.
    The authoritative producer must establish continuous policy-qualified
    presence, host intersection and immutable completion before constructing
    this internal evidence. Multiple qualifying hosts require product review.
    """
    if not isinstance(evidence, FinalDurationEvidence):
        raise ValueError("Use trusted finalized duration evidence.")
    if not _identity(guild_id) or not _identity(evidence.guild_id) or evidence.guild_id != guild_id:
        raise PermissionError("Duration evidence belongs to another guild.")
    if (not _timestamp(now) or not _timestamp(epoch) or epoch > now
            or type(evidence.epoch) is not int or evidence.epoch != epoch
            or not isinstance(evidence.event_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", evidence.event_id)
            or not all(_timestamp(value) for value in (evidence.start_at,
                    evidence.scheduled_end_at, evidence.completed_at))
            or not epoch <= evidence.start_at < evidence.scheduled_end_at <= evidence.completed_at <= now
            or not QUALIFIED_SECONDS <= evidence.scheduled_end_at - evidence.start_at <= 86400
            or evidence.native is not True or evidence.status != "completed"
            or type(evidence.official) is not bool
            or type(evidence.members) is not tuple or len(evidence.members) > MAX_MEMBERS):
        raise ValueError("No eligible native completed duration evidence.")
    if award_mode(evidence.start_at, epoch=epoch, legacy_receipt_exists=legacy_receipt_exists) != "duration":
        raise ValueError("Duration award conflicts with legacy completion.")
    duration = evidence.scheduled_end_at - evidence.start_at
    members = {}
    for member in evidence.members:
        if (not isinstance(member, QualifiedDuration) or not _identity(member.member_id)
                or member.member_id in members or type(member.eligible_seconds) is not int
                or type(member.hosted_seconds) is not int
                or not 0 <= member.hosted_seconds <= member.eligible_seconds <= duration):
            raise ValueError("Invalid qualified duration.")
        members[member.member_id] = member
    if sum(member.hosted_seconds for member in members.values()) > duration:
        raise ValueError("Historical hosting intervals overlap or exceed duration.")
    if sum(member.hosted_seconds >= QUALIFIED_SECONDS for member in members.values()) > 1:
        raise ValueError("Multiple qualified historical hosts require review.")

    payloads = []
    for member_id, member in sorted(members.items()):
        if member.eligible_seconds < QUALIFIED_SECONDS:
            continue
        sources = [("participant", "communityEvent" if evidence.official else "lfgParticipation")]
        if member.hosted_seconds >= QUALIFIED_SECONDS:
            sources.append(("host", "eventHost"))
        for kind, source in sources:
            # Must be byte-identical to the existing manual completion identity.
            payloads.append({"memberId": member_id, "source": source, "units": 1,
                "occurredAt": evidence.completed_at,
                "dedupeKey": f"event:{evidence.event_id}:{evidence.start_at}:{kind}:{member_id}"})
    return tuple(payloads)
