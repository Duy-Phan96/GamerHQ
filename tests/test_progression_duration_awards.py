"""Offline planning tests; no Runtime call or configured epoch."""
from dataclasses import replace

import pytest

from services.progression_duration_awards import (
    FinalDurationEvidence, QualifiedDuration, award_mode, plan_duration_awards,
)

START = 1790000000
END = START + 7200


def fixture(**changes):
    evidence = FinalDurationEvidence(guild_id=1, event_id="duration-fixture",
        start_at=START, scheduled_end_at=END, completed_at=END+30,
        native=True, status="completed", official=True, epoch=START,
        members=(QualifiedDuration(12, 3599, 0), QualifiedDuration(11, 3600, 3600),
                 QualifiedDuration(13, 3600, 3599)))
    return replace(evidence, **changes)


def plan(evidence=None, **changes):
    return plan_duration_awards(evidence or fixture(), **{
        "guild_id": 1, "epoch": START, "now": END+60, "legacy_receipt_exists": False,
        **changes})


def test_exact_threshold_and_historical_host_intersection():
    payloads = plan()
    assert [(p["memberId"], p["source"]) for p in payloads] == [
        (11, "communityEvent"), (11, "eventHost"), (13, "communityEvent")]
    assert [p["dedupeKey"] for p in payloads] == [
        f"event:duration-fixture:{START}:participant:11",
        f"event:duration-fixture:{START}:host:11",
        f"event:duration-fixture:{START}:participant:13"]
    assert all(p["units"] == 1 and p["occurredAt"] == END+30 for p in payloads)


def test_lfg_reclassification_and_recurring_occurrence_identity():
    official, *rest = plan()
    lfg, *rest = plan(fixture(official=False))
    assert official["dedupeKey"] == lfg["dedupeKey"]
    assert lfg["source"] == "lfgParticipation"
    later = plan(fixture(start_at=START+86400, scheduled_end_at=END+86400,
        completed_at=END+86430), now=END+86460)
    assert later[0]["dedupeKey"] != official["dedupeKey"]


def test_cutover_modes_use_start_not_completion_and_conflict_is_not_ack():
    assert award_mode(START, epoch=None, legacy_receipt_exists=True) == "legacy"
    assert award_mode(START-1, epoch=START, legacy_receipt_exists=False) == "legacy"
    assert award_mode(START, epoch=START, legacy_receipt_exists=False) == "duration"
    assert award_mode(START, epoch=START, legacy_receipt_exists=True) == "conflict"
    with pytest.raises(ValueError):
        plan(legacy_receipt_exists=True)
    with pytest.raises(ValueError):
        plan(epoch=None)
    with pytest.raises(ValueError):
        plan(fixture(start_at=START-1))
    with pytest.raises(ValueError):
        award_mode(START, epoch=True, legacy_receipt_exists=False)
    with pytest.raises(ValueError):
        award_mode(START, epoch=START, legacy_receipt_exists=None)


@pytest.mark.parametrize("changes", [
    {"native": False}, {"status": "cancelled"}, {"status": "active"},
    {"scheduled_end_at": START+3599}, {"completed_at": END-1},
    {"completed_at": END+61}, {"official": "true"}, {"event_id": "bad:identity"},
    {"epoch": START-1}, {"members": []},
    {"members": (QualifiedDuration(11, 7201, 0),)},
    {"members": (QualifiedDuration(11, 3600, 3601),)},
    {"members": (QualifiedDuration(11, 3600, -1),)},
    {"members": (QualifiedDuration(11, True, 0),)},
    {"members": (QualifiedDuration(True, 3600, 0),)},
    {"members": (QualifiedDuration(11, 3600, 0), QualifiedDuration(11, 3600, 0))},
    {"members": (QualifiedDuration(11, 5000, 5000), QualifiedDuration(13, 3500, 3500))},
    {"members": (QualifiedDuration(11, 3600, 3600), QualifiedDuration(13, 3600, 3600))},
])
def test_invalid_or_unreviewed_evidence_fails_closed(changes):
    with pytest.raises(ValueError):
        plan(fixture(**changes))


def test_tenant_mismatch_and_untyped_user_payload():
    with pytest.raises(PermissionError):
        plan(fixture(guild_id=2))
    with pytest.raises(ValueError):
        plan({"event_id": "duration-fixture"})
    with pytest.raises(ValueError):
        plan(fixture(), legacy_receipt_exists=0)


def test_no_qualified_members_yields_no_award_not_a_roster_fallback():
    assert plan(fixture(members=(QualifiedDuration(11, 3599, 0),))) == ()
    assert plan(fixture(members=())) == ()
