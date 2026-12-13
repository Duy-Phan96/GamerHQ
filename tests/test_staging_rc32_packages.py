"""RC32 package qualification regressions; no live Docker or controller."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import json
import pytest

from tools.staging_automation import rc32_packages as rc
from tools.staging_automation.policy import Denied
from tools.staging_automation.rc21_inventory import _expected


def backend():
    return SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())


def test_exact_pins():
    assert rc.BASELINE_IMAGE == rc.retained_rc31.CANDIDATE_IMAGE
    assert rc.CANDIDATE_COMMIT == "160c112c66f92a86803da0819d8d2bc590bb8ea4"
    assert rc.PUBLIC_IMAGE == "sha256:f704fe0e5ad293d1e86bad54c95b0c2c83654c4f39adce2afcbeee5d8c0775cf"
    assert rc.CANDIDATE_IMAGE == "sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7"
    assert (rc.FALLBACK_VERSION, rc.SKILL_VERSION) == ("0.1.10", "0.1.11")
    assert (rc.FALLBACK_PROGRESSION_VERSION, rc.PROGRESSION_VERSION) == ("0.3.0", "0.3.0")


def test_public_image_metadata_matches_rc32_seal(monkeypatch):
    from tools.staging_automation import shallow_packages as shallow
    # Independent immutable identities from RC31/RC32 public export and RC32 seal.
    public = "sha256:f704fe0e5ad293d1e86bad54c95b0c2c83654c4f39adce2afcbeee5d8c0775cf"
    stale = "sha256:074e91866fb6ff1b66d8927d51f4af1619cc7053c20dec593f831a078a83a6bf"
    final = "sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7"
    commit = "160c112c66f92a86803da0819d8d2bc590bb8ea4"
    old_commit = "24cd87a970870076402d337a421e723ca6cf80b6"
    layers = ["sha256:" + f"{i:064x}" for i in range(1, 22)]
    def metadata(image, revision, sealed):
        return {"Id": image, "Os": "linux", "Architecture": "amd64",
                "RootFS": {"Layers": layers if sealed else layers[:18]},
                "Config": {"User": "10001:10001" if sealed else "gamerhq",
                           "WorkingDir": "/app", "Cmd": ["python", "bot.py"],
                           "Labels": {"org.opencontainers.image.revision": revision},
                           "Healthcheck": {"Test": ["CMD", "python", "-m", "tools.container_health"]}}}
    records = {public: metadata(public, commit, False),
               stale: metadata(stale, old_commit, False),
               final: metadata(final, commit, True)}
    b = backend()
    def run(argv, **kwargs):
        assert argv[:3] == ["docker", "image", "inspect"]
        return json.dumps([records[argv[3]]])
    b.run.side_effect = run
    monkeypatch.setattr(shallow, "source_commit",
                        lambda _, image: records[image]["Config"]["Labels"]["org.opencontainers.image.revision"])
    sdk = MagicMock()
    monkeypatch.setattr(rc, "verify_candidate_sdk", sdk)
    monkeypatch.setattr(rc, "verify_skill_wheel", MagicMock())
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    assert rc.verify_candidate_image(b) == layers
    assert b.run.call_args_list[0].args[0][-1] == public
    sdk.assert_called_once_with(b, final)
    sdk.reset_mock()
    monkeypatch.setattr(rc, "PUBLIC_IMAGE", stale)
    with pytest.raises(Denied, match="OFFLINE_PROBE_FAILED"):
        rc.verify_candidate_image(b)
    sdk.assert_not_called()


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("change", ["extra", "missing", "xp", "sdk", "event", "entry", "root"])
def test_inventory_delta(side, change):
    values = [rc.retained_rc31.expected_inventory(), rc.expected_inventory()]
    rc.require_inventory_delta(*values)
    value = values[side]
    if change == "extra":
        value["packages"]["unreviewed"] = "1"
    elif change == "missing":
        del value["entries"]["progression"]
    elif change == "xp":
        value["packages"]["gamerhq-skill-xp-progression"] = "0.0.0"
    elif change == "sdk":
        value["packages"]["gamerhq-skill-sdk"] = "0.3.2"
    elif change == "event":
        value["entries"]["event-manager"][1] = "0.0.0"
    elif change == "entry":
        value["entries"]["progression"][2] = "other:create_skill"
    else:
        value["unknown"] = True
    with pytest.raises(Denied):
        rc.require_inventory_delta(*values)


def payload():
    names = {"gamerhq_skill_xp_progression/__init__.py", "gamerhq_skill_xp_progression/progression.py"}
    names |= {"gamerhq_skill_xp_progression-0.3.0.dist-info/" + name
              for name in ("METADATA", "entry_points.txt", "WHEEL", "direct_url.json")}
    return dict.fromkeys(names, "a" * 64)


def test_progression_payload_offline_and_exact():
    b = backend()
    b.run.return_value = json.dumps(payload())
    assert rc.progression_payload(b, rc.PUBLIC_IMAGE) == payload()
    argv = b.run.call_args.args[0]
    assert argv[-2:] == [rc.PROGRESSION_URL, rc.PROGRESSION_SHA256]
    assert "--network" in argv and "--read-only" in argv and "--volume" not in argv
    for invalid in ("not json", "{}", json.dumps({**payload(), "extra": "a" * 64}),
                    json.dumps({key: "x" for key in payload()})):
        b.run.return_value = invalid
        with pytest.raises(Denied):
            rc.progression_payload(b, rc.CANDIDATE_IMAGE)
    b.run.return_value = json.dumps(payload())
    assert rc.progression_payload(b, rc.BASELINE_IMAGE) == payload()
    with pytest.raises(Denied):
        rc.progression_payload(b, "sha256:" + "f" * 64)


def test_wheel_probe_rejects_bad_capability_or_identity():
    b = backend()
    args = ("progression", "gamerhq-skill-xp-progression", rc.PROGRESSION_VERSION,
            rc.PROGRESSION_SHA256, "gamerhq_skill_xp_progression-0.3.0-py3-none-any.whl",
            rc.PROGRESSION_CAPABILITIES)
    proof = {"healthy": True, "gatewayStarted": False, "artifactSha256": rc.PROGRESSION_SHA256,
             "runtimeApi": "1", "capabilities": sorted(rc.PROGRESSION_CAPABILITIES)}
    b.run.return_value = json.dumps(proof)
    rc.verify_skill_wheel(b, *args)
    assert b.run.call_args.args[0][-1].endswith(".whl")
    for patch in ({"capabilities": []}, {"capabilities": proof["capabilities"] + ["storage.atomic"]},
                  {"artifactSha256": "wrong"}, {"healthy": 1}, {"gatewayStarted": True},
                  {"runtimeApi": "2"}, {"extra": True}):
        b.run.return_value = json.dumps({**proof, **patch})
        with pytest.raises(Denied):
            rc.verify_skill_wheel(b, *args)


def test_candidate_rejects_wrong_layer_or_payload(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc, "inspect_image", MagicMock(side_effect=[["base"] * 18, ["wrong"] * 21]))
    sdk = MagicMock()
    monkeypatch.setattr(rc, "verify_candidate_sdk", sdk)
    with pytest.raises(Denied):
        rc.verify_candidate_image(b)
    sdk.assert_not_called()
    monkeypatch.setattr(rc, "inspect_image", MagicMock(side_effect=[["base"] * 18, ["base"] * 18 + ["new"] * 3]))
    wheels = MagicMock()
    monkeypatch.setattr(rc, "verify_skill_wheel", wheels)
    altered = {**payload(), "gamerhq_skill_xp_progression/progression.py": "b" * 64}
    monkeypatch.setattr(rc, "progression_payload", MagicMock(side_effect=[payload(), altered]))
    with pytest.raises(Denied):
        rc.verify_candidate_image(b)
    assert [call.args[1] for call in wheels.call_args_list] == ["event-manager", "progression"]


def test_pair_receipt_and_fallback(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc.retained_rc31, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(side_effect=[
        rc.retained_rc31.expected_inventory(), rc.expected_inventory()]))
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    monkeypatch.setattr(rc, "unrelated_payload", MagicMock(return_value=unrelated()))
    proof = rc.verify_pair(b)
    assert proof == rc.pair_receipt()
    assert proof["activationAuthorized"] is False
    prepared = {"candidateImage": rc.CANDIDATE_IMAGE, "packageQualification": proof}
    rc.verify_prepared_packages(prepared)
    for key in proof:
        bad = deepcopy(prepared)
        bad["packageQualification"][key] = "wrong"
        with pytest.raises(Denied):
            rc.verify_prepared_packages(bad)
    bad = deepcopy(prepared)
    bad["packageQualification"]["gatewayStarted"] = 0
    with pytest.raises(Denied):
        rc.verify_prepared_packages(bad)
    b.profile["environment"] = "production"
    with pytest.raises(Denied):
        rc.verify_pair(b)


def test_no_automatic_downgrade_after_possible_start():
    stopped = {"Image": rc.BASELINE_IMAGE, "State": {"Running": False}}
    rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, stopped)
    for marker in (True, None):
        with pytest.raises(Denied):
            rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": marker}, stopped)


def test_fallback_progression_must_match_candidate(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc.retained_rc31, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    different = {**payload(), "gamerhq_skill_xp_progression/progression.py": "b" * 64}
    monkeypatch.setattr(rc, "progression_payload", MagicMock(side_effect=[payload(), different]))
    inventory = MagicMock()
    monkeypatch.setattr(rc, "inventory", inventory)
    with pytest.raises(Denied):
        rc.verify_pair(b)
    inventory.assert_not_called()


def unrelated():
    return {name: {name.replace("-", "_") + "/__init__.py": "a" * 64}
            for name in ("gamerhq-skill-recurring-posts", "gamerhq-skill-awin-affiliate")}


def test_unrelated_payload_proof_is_bounded_and_exact():
    b = backend()
    b.run.return_value = json.dumps(unrelated())
    for image in (rc.BASELINE_IMAGE, rc.PUBLIC_IMAGE, rc.CANDIDATE_IMAGE):
        assert rc.unrelated_payload(b, image) == unrelated()
    argv = b.run.call_args.args[0]
    assert argv[argv.index("--network") + 1] == "none"
    assert "--read-only" in argv and "--volume" not in argv
    for invalid in ({}, {"unreviewed": {}}, {**unrelated(), "gamerhq-skill-awin-affiliate": {}},
                    {**unrelated(), "gamerhq-skill-awin-affiliate": {"bad/file": "a" * 64}}):
        b.run.return_value = json.dumps(invalid)
        with pytest.raises(Denied):
            rc.unrelated_payload(b, rc.CANDIDATE_IMAGE)


def test_pair_rejects_unrelated_package_change(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc.retained_rc31, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    different = unrelated()
    different["gamerhq-skill-awin-affiliate"]["gamerhq_skill_awin_affiliate/__init__.py"] = "b" * 64
    monkeypatch.setattr(rc, "unrelated_payload", MagicMock(side_effect=[unrelated(), unrelated(), different]))
    inventory = MagicMock()
    monkeypatch.setattr(rc, "inventory", inventory)
    with pytest.raises(Denied):
        rc.verify_pair(b)
    inventory.assert_not_called()


def test_retained_descriptor_and_actual_rc31_runtime_are_both_required():
    from tools.staging_automation import shallow_packages as historical
    release = {"version": historical.SKILL_VERSION, "reviewedCommit": historical.SKILL_COMMIT,
               "sha256": historical.SKILL_SHA256}
    rc.require_retained_release(release, "0.1.10")
    for version in ("0.1.4", "0.1.7", "0.1.9", "0.1.11", None):
        with pytest.raises(Denied):
            rc.require_retained_release(release, version)
    for field in release:
        with pytest.raises(Denied):
            rc.require_retained_release({**release, field: "wrong"}, "0.1.10")


def test_exact_rc31_fallback_and_reviewed_inventory_delta(monkeypatch):
    b = backend()
    predecessor = MagicMock()
    monkeypatch.setattr(rc.retained_rc31, "verify_candidate_image", predecessor)
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(side_effect=[rc.retained_rc31.expected_inventory(), rc.expected_inventory()]))
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    monkeypatch.setattr(rc, "unrelated_payload", MagicMock(return_value=unrelated()))
    proof = rc.verify_pair(b)
    predecessor.assert_called_once_with(b)
    assert proof["fallbackImage"] == rc.retained_rc31.CANDIDATE_IMAGE
    assert (proof["candidateVersion"], proof["fallbackVersion"]) == ("0.1.11", "0.1.10")
    assert proof["expectedSkillInventoryDeltaVerified"] is True
    assert proof["state"] == "RC32_PAIR_VERIFIED"
    bad = {"candidateImage": rc.CANDIDATE_IMAGE, "packageQualification": rc.retained_rc31.pair_receipt()}
    with pytest.raises(Denied):
        rc.verify_prepared_packages(bad)


def test_event_upgrade_pin_and_exact_inventory():
    assert rc.SKILL_COMMIT == "38f5dc00953dcdbb4a0c302118d4bba8e987cfb1"
    assert rc.SKILL_SHA256 == "66a11b0d338c9d9f15b3484ac13018ff8848993a27f8de05aa17ed76958641e3"
    assert rc.FALLBACK_SKILL_SHA256 == "2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293"
    before, after = rc.retained_rc31.expected_inventory(), rc.expected_inventory()
    rc.require_inventory_delta(before, after)
    with pytest.raises(Denied):
        rc.require_inventory_delta(before, before)
    with pytest.raises(Denied):
        rc.require_inventory_delta(after, after)
    before["entries"]["event-manager"][1] = "0.1.11"
    before["packages"]["gamerhq-skill-event-manager"] = "0.1.11"
    assert before == after


@pytest.mark.parametrize("record,current", [
    ({"phase": "CHECKPOINTED"}, {"Image": rc.BASELINE_IMAGE, "State": {"Running": False}}),
    ({"phase": "PILOT_ACTIVE", "candidateMayHaveStarted": False}, {"Image": rc.BASELINE_IMAGE, "State": {"Running": False}}),
    ({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, {"Image": rc.CANDIDATE_IMAGE, "State": {"Running": False}}),
    ({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, {"Image": rc.BASELINE_IMAGE, "State": {"Running": True}}),
])
def test_prestart_rollback_denies_unknown_or_wrong_checkpoint(record, current):
    with pytest.raises(Denied, match="RECOVERY_REQUIRES_OWNER"):
        rc.require_prestart_rollback(record, current)
