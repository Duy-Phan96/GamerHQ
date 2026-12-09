"""RC15 admission permits only the exact Host-only upgrade."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc15_packages as rc15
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


def test_only_exact_unchanged_inventory():
    before, after = inventory("0.1.5"), inventory("0.1.5")
    rc15.require_inventory_unchanged(before, after)
    assert before == after == inventory("0.1.5")
    with pytest.raises(Denied):
        rc15.require_inventory_unchanged(inventory("0.1.4"), after)
    with pytest.raises(Denied):
        rc15.require_inventory_unchanged(before, inventory("0.1.4"))
    with pytest.raises(Denied):
        rc15.require_inventory_unchanged({}, {})


@pytest.mark.parametrize("change", ["sdk", "other", "entrypoint", "extra", "removed"])
def test_reject_other_inventory_changes(change):
    before, after = inventory("0.1.5"), inventory("0.1.5")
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
        rc15.require_inventory_unchanged(before, after)


def test_no_probe_outside_staging():
    backend = SimpleNamespace(profile={"environment": "production"}, run=MagicMock())
    with pytest.raises(Denied):
        rc15.verify_pair(backend)
    backend.run.assert_not_called()


def test_restore_pins_unchanged_versions(monkeypatch):
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc15, "_rehearse_restored_tenants", probe)
    backend = SimpleNamespace(profile={"environment": "staging"})
    preview = {}
    rc15.rehearse_restored_tenants(backend, rc15.CANDIDATE_IMAGE, rc15.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, rc15.CANDIDATE_IMAGE, rc15.BASELINE_IMAGE, preview,
        expected_fallback=rc15.BASELINE_IMAGE, fallback_version="0.1.5",
        candidate_version="0.1.5", run=None)
    with pytest.raises(Denied):
        rc15.rehearse_restored_tenants(backend, rc15.BASELINE_IMAGE, rc15.CANDIDATE_IMAGE, preview)


def test_restore_receipt_cannot_substitute_old_version():
    proof = {"candidateImage": rc15.CANDIDATE_IMAGE, "preview": {"backupReceiptSha256": "b" * 64},
        "restoreStartupRehearsal": {"state": "DUAL_TENANT_SKILL_RESTORE_PASS",
            "candidateImage": rc15.CANDIDATE_IMAGE, "fallbackImage": rc15.BASELINE_IMAGE,
            "backupReceiptSha256": "b" * 64, "tenantCount": 2, "candidateVersion": "0.1.5",
            "fallbackVersion": "0.1.5", "gatewayStarted": False, "schedulerStarted": False}}
    rc15.verify_restore_rehearsal(proof)
    for field, value in (("candidateVersion", "0.1.4"), ("fallbackVersion", "0.1.4"),
                         ("fallbackImage", rc15.PUBLIC_IMAGE), ("gatewayStarted", True)):
        wrong = deepcopy(proof)
        wrong["restoreStartupRehearsal"][field] = value
        with pytest.raises(Denied):
            rc15.verify_restore_rehearsal(wrong)


def test_runtime_version_matches_image_and_keeps_lifecycle(monkeypatch):
    candidate = MagicMock()
    fallback = MagicMock()
    lifecycle = MagicMock()
    monkeypatch.setattr(rc15, "verify_candidate_image", candidate)
    monkeypatch.setattr(rc15, "inspect_image", MagicMock())
    monkeypatch.setattr(rc15.retained_rc14, "verify_candidate_image", fallback)
    monkeypatch.setattr(rc15, "require_runtime_lifecycle", lifecycle)
    backend = SimpleNamespace(profile={"environment": "staging"})
    retained = {}
    rc15.require_runtime_package(backend, rc15.CANDIDATE_IMAGE, retained, {"version": "0.1.5"})
    rc15.require_runtime_package(backend, rc15.BASELINE_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2
    with pytest.raises(Denied):
        rc15.require_runtime_package(backend, rc15.CANDIDATE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc15.require_runtime_package(backend, rc15.BASELINE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc15.require_runtime_package(backend, rc15.PUBLIC_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2


def test_reject_non_descendant_candidate_before_package_probe(monkeypatch):
    public = ["sha256:" + "1" * 64] * 18
    wrong = ["sha256:" + "2" * 64] * 19
    monkeypatch.setattr(rc15, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc15, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc15.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()


def test_public_pin_and_exact_layer_ancestry(monkeypatch):
    from unittest.mock import call
    # Owner readback of the imported, verified public archive and sealed image.
    public_image = "sha256:bfbdc909a2602a676134d58754d79d1ae18e9a40ee40749fed951f131a45390a"
    candidate_image = "sha256:1a2357f66a655672b136ce818d40a936c6bc23f83a879b99253fc9f21f952d3c"
    source = "bd11d95d031541d7faea4203170c6db411ad2843"
    assert rc15.PUBLIC_IMAGE == public_image
    assert rc15.CANDIDATE_IMAGE == candidate_image
    public = ["sha256:" + f"{i:064x}" for i in range(18)]
    sealed = public + ["sha256:" + "f" * 64]
    inspect = MagicMock(side_effect=[public, sealed])
    sdk = MagicMock()
    monkeypatch.setattr(rc15, "inspect_image", inspect)
    monkeypatch.setattr(rc15, "verify_candidate_sdk", sdk)
    import json
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock(
        return_value=json.dumps({"healthy": True, "gatewayStarted": False,
            "artifactSha256": rc15.SKILL_SHA256, "runtimeApi": "1",
            "capabilities": list(rc15.CAPABILITIES)})))
    assert rc15.verify_candidate_image(backend) == sealed
    assert inspect.call_args_list == [call(backend, public_image, source),
                                      call(backend, candidate_image, source, final=True)]
    sdk.assert_called_once_with(backend, candidate_image)
    assert "--network" in backend.run.call_args.args[0]
    assert candidate_image in backend.run.call_args.args[0]
