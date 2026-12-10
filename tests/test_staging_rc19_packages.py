"""RC19 admission permits only the exact Host-only upgrade."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc19_packages as rc19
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
    rc19.require_inventory_unchanged(before, after)
    assert before == after == inventory("0.1.5")
    with pytest.raises(Denied):
        rc19.require_inventory_unchanged(inventory("0.1.4"), after)
    with pytest.raises(Denied):
        rc19.require_inventory_unchanged(before, inventory("0.1.4"))
    with pytest.raises(Denied):
        rc19.require_inventory_unchanged({}, {})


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
        rc19.require_inventory_unchanged(before, after)


def test_no_probe_outside_staging():
    backend = SimpleNamespace(profile={"environment": "production"}, run=MagicMock())
    with pytest.raises(Denied):
        rc19.verify_pair(backend)
    backend.run.assert_not_called()


def test_restore_pins_unchanged_versions(monkeypatch):
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc19, "_rehearse_restored_tenants", probe)
    backend = SimpleNamespace(profile={"environment": "staging"})
    preview = {}
    rc19.rehearse_restored_tenants(backend, rc19.CANDIDATE_IMAGE, rc19.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, rc19.CANDIDATE_IMAGE, rc19.BASELINE_IMAGE, preview,
        expected_fallback=rc19.BASELINE_IMAGE, fallback_version="0.1.5",
        candidate_version="0.1.5", run=None)
    with pytest.raises(Denied):
        rc19.rehearse_restored_tenants(backend, rc19.BASELINE_IMAGE, rc19.CANDIDATE_IMAGE, preview)


def test_restore_receipt_cannot_substitute_old_version():
    proof = {"candidateImage": rc19.CANDIDATE_IMAGE, "preview": {"backupReceiptSha256": "b" * 64},
        "restoreStartupRehearsal": {"state": "DUAL_TENANT_SKILL_RESTORE_PASS",
            "candidateImage": rc19.CANDIDATE_IMAGE, "fallbackImage": rc19.BASELINE_IMAGE,
            "backupReceiptSha256": "b" * 64, "tenantCount": 2, "candidateVersion": "0.1.5",
            "fallbackVersion": "0.1.5", "gatewayStarted": False, "schedulerStarted": False}}
    rc19.verify_restore_rehearsal(proof)
    for field, value in (("candidateVersion", "0.1.4"), ("fallbackVersion", "0.1.4"),
                         ("fallbackImage", rc19.PUBLIC_IMAGE), ("gatewayStarted", True)):
        wrong = deepcopy(proof)
        wrong["restoreStartupRehearsal"][field] = value
        with pytest.raises(Denied):
            rc19.verify_restore_rehearsal(wrong)


def test_runtime_version_matches_image_and_keeps_lifecycle(monkeypatch):
    candidate = MagicMock()
    fallback = MagicMock()
    lifecycle = MagicMock()
    monkeypatch.setattr(rc19, "verify_candidate_image", candidate)
    monkeypatch.setattr(rc19, "inspect_image", MagicMock())
    monkeypatch.setattr(rc19.retained_rc18, "verify_candidate_image", fallback)
    monkeypatch.setattr(rc19, "require_runtime_lifecycle", lifecycle)
    backend = SimpleNamespace(profile={"environment": "staging"})
    retained = {}
    rc19.require_runtime_package(backend, rc19.CANDIDATE_IMAGE, retained, {"version": "0.1.5"})
    rc19.require_runtime_package(backend, rc19.BASELINE_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2
    with pytest.raises(Denied):
        rc19.require_runtime_package(backend, rc19.CANDIDATE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc19.require_runtime_package(backend, rc19.BASELINE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc19.require_runtime_package(backend, rc19.PUBLIC_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2


def test_reject_non_descendant_candidate_before_package_probe(monkeypatch):
    public = ["sha256:" + "1" * 64] * 18
    wrong = ["sha256:" + "2" * 64] * 19
    monkeypatch.setattr(rc19, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc19, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc19.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()


def test_public_pin_and_exact_layer_ancestry(monkeypatch):
    from unittest.mock import call
    # Owner readback of the imported, verified public archive and sealed image.
    public_image = "sha256:fe2172fdc402c0001eacbfdb9971b299c805f65e809a1aaca68471a8c6fbd7a1"
    candidate_image = "sha256:e58feb1e3b89f58eb2b18a7a8d5cd2d9ca5c7b250bc5d90c458b5b55cf17b52f"
    source = "3816966f9d51c6aeff8d5da39ca39e654af9fcae"
    assert rc19.PUBLIC_IMAGE == public_image
    assert rc19.CANDIDATE_IMAGE == candidate_image
    public = ["sha256:" + f"{i:064x}" for i in range(18)]
    sealed = public + ["sha256:" + f"{i:064x}" for i in range(18, 21)]
    inspect = MagicMock(side_effect=[public, sealed])
    sdk = MagicMock()
    monkeypatch.setattr(rc19, "inspect_image", inspect)
    monkeypatch.setattr(rc19, "verify_candidate_sdk", sdk)
    import json
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock(
        return_value=json.dumps({"healthy": True, "gatewayStarted": False,
            "artifactSha256": rc19.SKILL_SHA256, "runtimeApi": "1",
            "capabilities": list(rc19.CAPABILITIES)})))
    assert rc19.verify_candidate_image(backend) == sealed
    assert inspect.call_args_list == [call(backend, public_image, source),
                                      call(backend, candidate_image, source, final=True)]
    sdk.assert_called_once_with(backend, candidate_image)
    assert "--network" in backend.run.call_args.args[0]
    assert candidate_image in backend.run.call_args.args[0]


def test_pair_pins_exact_predecessor_and_unchanged_inventory(monkeypatch):
    from tools.staging_automation import rc18_packages as retained
    assert rc19.BASELINE_IMAGE == retained.CANDIDATE_IMAGE
    assert rc19.BASELINE_COMMIT == retained.CANDIDATE_COMMIT
    fallback = MagicMock()
    monkeypatch.setattr(rc19.retained_rc18, "verify_candidate_image", fallback)
    monkeypatch.setattr(rc19, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    inv = MagicMock(return_value=inventory("0.1.5"))
    monkeypatch.setattr(rc19, "inventory", inv)
    backend = SimpleNamespace(profile={"environment": "staging"})
    proof = rc19.verify_pair(backend)
    fallback.assert_called_once_with(backend)
    assert proof["state"] == "RC19_PAIR_VERIFIED"
    assert proof["candidateLayers"] == 21
    assert proof["fallbackImage"] == retained.CANDIDATE_IMAGE
    assert proof["activationAuthorized"] is False
    prepared = {"candidateImage": rc19.CANDIDATE_IMAGE, "packageQualification": proof}
    rc19.verify_prepared_packages(prepared)
    for field, value in (("candidateLayers", 19), ("candidateImage", rc19.PUBLIC_IMAGE),
                         ("fallbackImage", rc19.PUBLIC_IMAGE), ("activationAuthorized", True)):
        wrong = deepcopy(prepared)
        wrong["packageQualification"][field] = value
        with pytest.raises(Denied):
            rc19.verify_prepared_packages(wrong)


@pytest.mark.parametrize("layer_count", [18, 19, 20, 22, 23])
def test_exact_sealed_layer_count_before_package_probe(monkeypatch, layer_count):
    public = ["sha256:" + f"{i:064x}" for i in range(18)]
    wrong = public + ["sha256:" + f"{i:064x}" for i in range(18, layer_count)]
    monkeypatch.setattr(rc19, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc19, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc19.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()
