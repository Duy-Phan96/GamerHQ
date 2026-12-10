"""RC20 admission permits only the exact reviewed Skill upgrade."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import rc20_packages as rc20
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


def test_only_exact_version_delta():
    before, after = inventory("0.1.5"), inventory("0.1.6")
    rc20.require_inventory_delta(before, after)
    assert before == inventory("0.1.5") and after == inventory("0.1.6")
    with pytest.raises(Denied):
        rc20.require_inventory_delta(before, before)
    with pytest.raises(Denied):
        rc20.require_inventory_delta(after, before)
    with pytest.raises(Denied):
        rc20.require_inventory_delta(inventory("0.1.4"), after)
    with pytest.raises(Denied):
        rc20.require_inventory_delta(before, inventory("0.1.4"))
    with pytest.raises(Denied):
        rc20.require_inventory_delta({}, {})


@pytest.mark.parametrize("change", ["sdk", "other", "entrypoint", "extra", "removed"])
def test_reject_other_inventory_changes(change):
    before, after = inventory("0.1.5"), inventory("0.1.6")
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
        rc20.require_inventory_delta(before, after)


def test_no_probe_outside_staging():
    backend = SimpleNamespace(profile={"environment": "production"}, run=MagicMock())
    with pytest.raises(Denied):
        rc20.verify_pair(backend)
    backend.run.assert_not_called()


def test_restore_pins_upgrade_versions(monkeypatch):
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc20, "_rehearse_restored_tenants", probe)
    backend = SimpleNamespace(profile={"environment": "staging"})
    preview = {}
    rc20.rehearse_restored_tenants(backend, rc20.CANDIDATE_IMAGE, rc20.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, rc20.CANDIDATE_IMAGE, rc20.BASELINE_IMAGE, preview,
        expected_fallback=rc20.BASELINE_IMAGE, fallback_version="0.1.5",
        candidate_version="0.1.6", run=None)
    with pytest.raises(Denied):
        rc20.rehearse_restored_tenants(backend, rc20.BASELINE_IMAGE, rc20.CANDIDATE_IMAGE, preview)


def test_restore_receipt_cannot_substitute_old_version():
    proof = {"candidateImage": rc20.CANDIDATE_IMAGE, "preview": {"backupReceiptSha256": "b" * 64},
        "restoreStartupRehearsal": {"state": "DUAL_TENANT_SKILL_RESTORE_PASS",
            "candidateImage": rc20.CANDIDATE_IMAGE, "fallbackImage": rc20.BASELINE_IMAGE,
            "backupReceiptSha256": "b" * 64, "tenantCount": 2, "candidateVersion": "0.1.6",
            "fallbackVersion": "0.1.5", "gatewayStarted": False, "schedulerStarted": False}}
    rc20.verify_restore_rehearsal(proof)
    for field, value in (("candidateVersion", "0.1.4"), ("fallbackVersion", "0.1.4"),
                         ("fallbackImage", rc20.PUBLIC_IMAGE), ("gatewayStarted", True)):
        wrong = deepcopy(proof)
        wrong["restoreStartupRehearsal"][field] = value
        with pytest.raises(Denied):
            rc20.verify_restore_rehearsal(wrong)


def test_runtime_version_matches_image_and_keeps_lifecycle(monkeypatch):
    candidate = MagicMock()
    fallback = MagicMock()
    lifecycle = MagicMock()
    monkeypatch.setattr(rc20, "verify_candidate_image", candidate)
    monkeypatch.setattr(rc20, "inspect_image", MagicMock())
    monkeypatch.setattr(rc20.retained_rc19, "verify_candidate_image", fallback)
    monkeypatch.setattr(rc20, "require_runtime_lifecycle", lifecycle)
    backend = SimpleNamespace(profile={"environment": "staging"})
    retained = {}
    rc20.require_runtime_package(backend, rc20.CANDIDATE_IMAGE, retained, {"version": "0.1.6"})
    rc20.require_runtime_package(backend, rc20.BASELINE_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2
    with pytest.raises(Denied):
        rc20.require_runtime_package(backend, rc20.CANDIDATE_IMAGE, retained, {"version": "0.1.5"})
    with pytest.raises(Denied):
        rc20.require_runtime_package(backend, rc20.BASELINE_IMAGE, retained, {"version": "0.1.6"})
    with pytest.raises(Denied):
        rc20.require_runtime_package(backend, rc20.BASELINE_IMAGE, retained, {"version": "0.1.4"})
    with pytest.raises(Denied):
        rc20.require_runtime_package(backend, rc20.PUBLIC_IMAGE, retained, {"version": "0.1.5"})
    assert lifecycle.call_count == 2


def test_reject_non_descendant_candidate_before_package_probe(monkeypatch):
    public = ["sha256:" + "1" * 64] * 18
    wrong = ["sha256:" + "2" * 64] * 19
    monkeypatch.setattr(rc20, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc20, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc20.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()


def test_public_pin_and_exact_layer_ancestry(monkeypatch):
    from unittest.mock import call
    # Owner readback of the imported, verified public archive and sealed image.
    public_image = "sha256:bd5faab78564280f1793afb957d700223e6f92d0971755ba30504a07ac8f8ad6"
    candidate_image = "sha256:ce44137209db3d4789f1b4d57c4f0efc03bf2a74d4e29fab6440da95e7a9ae7a"
    source = "94525b417fe0701ff24aa39d13fa75886b47c93b"
    assert rc20.PUBLIC_IMAGE == public_image
    assert rc20.CANDIDATE_IMAGE == candidate_image
    public = ["sha256:" + f"{i:064x}" for i in range(18)]
    sealed = public + ["sha256:" + f"{i:064x}" for i in range(18, 21)]
    inspect = MagicMock(side_effect=[public, sealed])
    sdk = MagicMock()
    monkeypatch.setattr(rc20, "inspect_image", inspect)
    monkeypatch.setattr(rc20, "verify_candidate_sdk", sdk)
    import json
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock(
        return_value=json.dumps({"healthy": True, "gatewayStarted": False,
            "artifactSha256": rc20.SKILL_SHA256, "runtimeApi": "1",
            "capabilities": list(rc20.CAPABILITIES)})))
    assert rc20.verify_candidate_image(backend) == sealed
    assert inspect.call_args_list == [call(backend, public_image, source),
                                      call(backend, candidate_image, source, final=True)]
    sdk.assert_called_once_with(backend, candidate_image)
    assert "--network" in backend.run.call_args.args[0]
    assert candidate_image in backend.run.call_args.args[0]


def test_pair_pins_exact_predecessor_and_version_delta(monkeypatch):
    from tools.staging_automation import rc19_packages as retained
    assert rc20.BASELINE_IMAGE == retained.CANDIDATE_IMAGE
    assert rc20.BASELINE_COMMIT == retained.CANDIDATE_COMMIT
    fallback = MagicMock()
    monkeypatch.setattr(rc20.retained_rc19, "verify_candidate_image", fallback)
    monkeypatch.setattr(rc20, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    inv = MagicMock(side_effect=[inventory("0.1.5"), inventory("0.1.6")])
    monkeypatch.setattr(rc20, "inventory", inv)
    backend = SimpleNamespace(profile={"environment": "staging"})
    proof = rc20.verify_pair(backend)
    fallback.assert_called_once_with(backend)
    assert proof["state"] == "RC20_PAIR_VERIFIED"
    assert proof["candidateLayers"] == 21
    assert proof["fallbackImage"] == retained.CANDIDATE_IMAGE
    assert proof["activationAuthorized"] is False
    assert proof["candidateVersion"] == "0.1.6" and proof["fallbackVersion"] == "0.1.5"
    assert proof["skillSha256"] == "d4691fb25764a276d9fda98e125baab32ffbacc530485d93890a638bb7b02049"
    assert proof["fallbackSkillSha256"] == retained.SKILL_SHA256
    prepared = {"candidateImage": rc20.CANDIDATE_IMAGE, "packageQualification": proof}
    rc20.verify_prepared_packages(prepared)
    for field, value in (("candidateLayers", 19), ("candidateImage", rc20.PUBLIC_IMAGE),
                         ("fallbackImage", rc20.PUBLIC_IMAGE), ("activationAuthorized", True),
                         ("candidateVersion", "0.1.5"), ("fallbackSkillSha256", rc20.SKILL_SHA256)):
        wrong = deepcopy(prepared)
        wrong["packageQualification"][field] = value
        with pytest.raises(Denied):
            rc20.verify_prepared_packages(wrong)


@pytest.mark.parametrize("layer_count", [18, 19, 20, 22, 23])
def test_exact_sealed_layer_count_before_package_probe(monkeypatch, layer_count):
    public = ["sha256:" + f"{i:064x}" for i in range(18)]
    wrong = public + ["sha256:" + f"{i:064x}" for i in range(18, layer_count)]
    monkeypatch.setattr(rc20, "inspect_image", MagicMock(side_effect=[public, wrong]))
    probe = MagicMock()
    monkeypatch.setattr(rc20, "verify_candidate_sdk", probe)
    backend = SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())
    with pytest.raises(Denied):
        rc20.verify_candidate_image(backend)
    probe.assert_not_called()
    backend.run.assert_not_called()


@pytest.mark.parametrize("record,current", [
    ({"phase": "STARTING", "candidateMayHaveStarted": True}, {"Image": rc20.BASELINE_IMAGE, "State": {"Running": False}}),
    ({"phase": "ROLLING_BACK", "candidateMayHaveStarted": True, "rollbackCompatibility": {"state": "DUAL_LOGICAL_CONTENT_UNCHANGED"}}, {"Image": rc20.BASELINE_IMAGE, "State": {"Running": False}}),
    ({"phase": "ROLLING_BACK"}, {"Image": rc20.BASELINE_IMAGE, "State": {"Running": False}}),
    ({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, {"Image": rc20.CANDIDATE_IMAGE, "State": {"Running": False}}),
    ({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, {"Image": rc20.BASELINE_IMAGE, "State": {"Running": True}}),
    ({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, None),
])
def test_no_automatic_downgrade_after_uncertain_start(record, current):
    with pytest.raises(Denied):
        rc20.require_prestart_rollback(record, current)


def test_prestart_rollback_guard_accepts_only_stopped_baseline():
    rc20.require_prestart_rollback(
        {"phase": "CHECKPOINTED", "candidateMayHaveStarted": False},
        {"Image": rc20.BASELINE_IMAGE, "State": {"Running": False}})
