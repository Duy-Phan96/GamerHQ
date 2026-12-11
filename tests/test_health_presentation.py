"""Owner-facing priority must not hide critical or unknown diagnostic findings."""
from types import SimpleNamespace

from services.health_presentation import Priority, classify, project


def finding(name, state, detail="synthetic technical detail"):
    return SimpleNamespace(name=name, state=state, detail=detail)


def database():
    return finding("Database", "PASS")


def test_no_storage_evidence_is_blocked():
    assert project([]).verdict == "BLOCKED"
    assert project([finding("Runtime database", "PASS")]).verdict == "BLOCKED"
    assert project([finding("Database", "CRITICAL")]).verdict == "BLOCKED"


def test_optional_membership_does_not_make_server_unready():
    status = project([database(), finding("Music bot membership", "WARN"),
                      finding("Instant Gaming integration", "INFO")])
    assert status.verdict == "READY"
    assert status.count(Priority.OPTIONAL) == 2
    assert status.top_actions == ()


def test_historical_and_layout_recommendations():
    status = project([database(), finding("Legacy game resources", "MANUAL_REVIEW"),
                      finding("EVENTS order", "REPAIRABLE")])
    assert status.verdict == "READY WITH RECOMMENDATIONS"
    assert status.count(Priority.RECOMMENDATION) == 2
    assert {row.rule.check_id for row in status.top_actions} == {"legacy_games", "event_order"}
    assert classify(finding("EVENTS order", "MANUAL_REVIEW")).priority == Priority.ACTION


def test_privacy_and_unknown_states_are_never_suppressed():
    for name in ("Music Bots privacy", "Staff suggestions privacy", "Affiliate Stats",
                 "unmapped check", "Music bot membership"):
        row = classify(finding(name, "MANUAL_REVIEW"))
        assert row.priority == Priority.ACTION
        assert row.rule.area != "Other"
    assert classify(finding("Unknown condition", "NEW_STATE")).priority == Priority.ACTION
    assert project([database(), finding("Music bot membership", "CRITICAL")]).verdict == "BLOCKED"
    assert project([database(), finding("Staff suggestions privacy", "MANUAL_REVIEW")]).verdict == "ACTION REQUIRED"


def test_three_actions_prioritize_critical_and_core_then_deduplicate():
    raw = [database(), finding("Server Log", "REPAIRABLE"),
           finding("Game selection readiness", "MANUAL_REVIEW"),
           finding("Game selection readiness", "MANUAL_REVIEW"),
           finding("Staff suggestions privacy", "MANUAL_REVIEW"),
           finding("Database", "CRITICAL"), finding("Affiliate Stats", "REPAIRABLE")]
    status = project(raw)
    assert status.verdict == "BLOCKED"
    assert len(status.findings) == len(raw)
    assert [row.rule.check_id for row in status.top_actions] == [
        "database", "game_selection", "suggestion_privacy"]
    assert status.count(Priority.ACTION) == 4


def test_unknown_check_preserves_raw_detail_only_for_technical_rendering():
    row = classify(finding("Synthetic 123456789", "WARN", "internal technical detail"))
    assert row.priority == Priority.ACTION
    assert row.rule.destination == "technical"
    assert row.rule.title == "Additional diagnostic finding"
    assert "123456789" not in row.rule.title + row.rule.impact + row.rule.next_action
    assert row.technical_name == "Synthetic 123456789"
    assert row.technical_detail == "internal technical detail"
