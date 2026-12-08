"""RC14 admission permits only the explicitly reviewed paired upgrade."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc14_packages as rc14
from tools.staging_automation.policy import Denied


def inventory(version):
    entries = {
        "awin-affiliate": ["gamerhq-skill-awin-affiliate", "0.9.3", "gamerhq_skill_awin_affiliate:create_skill"],
        "event-manager": ["gamerhq-skill-event-manager", version, "gamerhq_skill_event_manager:create_skill"],
        "progression": ["gamerhq-skill-xp-progression", "0.2.0", "gamerhq_skill_xp_progression:create_skill"],
        "recurring-posts": ["gamerhq-skill-recurring-posts", "1.2.3", "gamerhq_skill_recurring_posts:create_skill"],
    }
    return {"entries": entries, "packages": {**{v[0]: v[1] for v in entries.values()},
            "gamerhq-skill-sdk": "0.3.2"}}


def test_only_exact_version_transition():
    before, after = inventory("0.1.4"), inventory("0.1.5")
    rc14.require_inventory_upgrade(before, after)
    assert before == inventory("0.1.4")
    assert after == inventory("0.1.5")
    with pytest.raises(Denied):
        rc14.require_inventory_upgrade(after, before)
    with pytest.raises(Denied):
        rc14.require_inventory_upgrade(before, before)


@pytest.mark.parametrize("change", ["sdk", "other", "entrypoint", "extra", "removed"])
def test_reject_other_inventory_changes(change):
    before, after = inventory("0.1.4"), inventory("0.1.5")
    if change == "sdk":
        after["packages"]["gamerhq-skill-sdk"] = "0.3.3"
    elif change == "other":
        after["packages"]["gamerhq-skill-awin-affiliate"] = "0.9.4"
    elif change == "entrypoint":
        after["entries"]["event-manager"][2] = "unexpected:create_skill"
    elif change == "extra":
        after["packages"]["unexpected"] = "1.0"
    else:
        del after["entries"]["progression"]
    with pytest.raises(Denied):
        rc14.require_inventory_upgrade(before, after)


def test_no_probe_outside_staging():
    backend = SimpleNamespace(profile={"environment": "production"}, run=MagicMock())
    with pytest.raises(Denied):
        rc14.verify_pair(backend)
    backend.run.assert_not_called()


def test_restore_pins_both_distinct_versions(monkeypatch):
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc14, "_rehearse_restored_tenants", probe)
    backend = SimpleNamespace(profile={"environment": "staging"})
    preview = {}
    rc14.rehearse_restored_tenants(backend, rc14.CANDIDATE_IMAGE, rc14.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, rc14.CANDIDATE_IMAGE, rc14.BASELINE_IMAGE, preview,
        expected_fallback=rc14.BASELINE_IMAGE, fallback_version="0.1.4",
        candidate_version="0.1.5", run=None)
    with pytest.raises(Denied):
        rc14.rehearse_restored_tenants(backend, rc14.BASELINE_IMAGE, rc14.CANDIDATE_IMAGE, preview)


def test_restore_receipt_cannot_substitute_old_version():
    proof = {"candidateImage": rc14.CANDIDATE_IMAGE, "preview": {"backupReceiptSha256": "b" * 64},
        "restoreStartupRehearsal": {"state": "DUAL_TENANT_SKILL_RESTORE_PASS",
            "candidateImage": rc14.CANDIDATE_IMAGE, "fallbackImage": rc14.BASELINE_IMAGE,
            "backupReceiptSha256": "b" * 64, "tenantCount": 2, "candidateVersion": "0.1.5",
            "fallbackVersion": "0.1.4", "gatewayStarted": False, "schedulerStarted": False}}
    rc14.verify_restore_rehearsal(proof)
    for field, value in (("candidateVersion", "0.1.4"), ("fallbackVersion", "0.1.5"),
                         ("fallbackImage", rc14.PUBLIC_IMAGE), ("gatewayStarted", True)):
        wrong = deepcopy(proof)
        wrong["restoreStartupRehearsal"][field] = value
        with pytest.raises(Denied):
            rc14.verify_restore_rehearsal(wrong)


def test_runtime_version_matches_image_and_keeps_lifecycle(monkeypatch):
    candidate = MagicMock()
    fallback = MagicMock()
    lifecycle = MagicMock()
    monkeypatch.setattr(rc14, "verify_candidate_image", candidate)
    monkeypatch.setattr(rc14, "inspect_image", MagicMock())
    monkeypatch.setattr(rc14, "verify_rc13_skill", fallback)
    monkeypatch.setattr(rc14, "require_runtime_lifecycle", lifecycle)
    backend = SimpleNamespace(profile={"environment": "staging"})
    retained = {}
    rc14.require_runtime_package(backend, rc14.CANDIDATE_IMAGE, retained, {"version": "0.1.5"})
    rc14.require_runtime_package(backend, rc14.BASELINE_IMAGE, retained, {"version": "0.1.4"})
    assert lifecycle.call_count == 2
    with pytest.raises(Denied):
        rc14.require_runtime_package(backend, rc14.CANDIDATE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc14.require_runtime_package(backend, rc14.BASELINE_IMAGE, retained, {"version": "0.1.5"})
    with pytest.raises(Denied):
        rc14.require_runtime_package(backend, rc14.PUBLIC_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2


def test_reject_non_descendant_candidate_before_package_probe(monkeypatch):
    public = ["sha256:" + "1" * 64] * 18
    wrong = ["sha256:" + "2" * 64] * 19
    monkeypatch.setattr(rc14, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc14, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc14.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()
