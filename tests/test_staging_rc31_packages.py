"""RC31 package qualification regressions; no live Docker or controller."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import json
import pytest

from tools.staging_automation import rc31_packages as rc
from tools.staging_automation.policy import Denied
from tools.staging_automation.rc21_inventory import _expected


def backend():
    return SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())


def test_exact_pins():
    assert rc.BASELINE_IMAGE == rc.retained_rc29.CANDIDATE_IMAGE
    assert rc.CANDIDATE_COMMIT == "24cd87a970870076402d337a421e723ca6cf80b6"
    assert rc.PUBLIC_IMAGE == "sha256:074e91866fb6ff1b66d8927d51f4af1619cc7053c20dec593f831a078a83a6bf"
    assert rc.CANDIDATE_IMAGE == "sha256:1d2d5710579f85e51c14db1765731e1d6e0bc383862506331ec5507558a02d05"
    assert (rc.FALLBACK_VERSION, rc.SKILL_VERSION) == ("0.1.10", "0.1.10")
    assert (rc.FALLBACK_PROGRESSION_VERSION, rc.PROGRESSION_VERSION) == ("0.3.0", "0.3.0")


def test_public_image_metadata_matches_rc31_seal(monkeypatch):
    from tools.staging_automation import shallow_packages as shallow
    # Independent immutable identities from RC30/RC31 public export and RC31 seal.
    public = "sha256:074e91866fb6ff1b66d8927d51f4af1619cc7053c20dec593f831a078a83a6bf"
    stale = "sha256:32c9b9fde6dc64c438ac98c501f6856c19ef74c86e2f2eec973de5a3b074f18f"
    final = "sha256:1d2d5710579f85e51c14db1765731e1d6e0bc383862506331ec5507558a02d05"
    commit = "24cd87a970870076402d337a421e723ca6cf80b6"
    old_commit = "b089a0f381f95a17f23f8536da5543f449a1e3fe"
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
def test_inventory_unchanged(side, change):
    values = [rc.retained_rc29.expected_inventory(), rc.expected_inventory()]
    rc.require_inventory_unchanged(*values)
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
        rc.require_inventory_unchanged(*values)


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
    monkeypatch.setattr(rc.retained_rc29, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(side_effect=[
        rc.retained_rc29.expected_inventory(), rc.expected_inventory()]))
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
    monkeypatch.setattr(rc.retained_rc29, "verify_candidate_image", MagicMock())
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
    monkeypatch.setattr(rc.retained_rc29, "verify_candidate_image", MagicMock())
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


def test_retained_descriptor_and_actual_rc29_runtime_are_both_required():
    from tools.staging_automation import shallow_packages as historical
    release = {"version": historical.SKILL_VERSION, "reviewedCommit": historical.SKILL_COMMIT,
               "sha256": historical.SKILL_SHA256}
    rc.require_retained_release(release, "0.1.10")
    for version in ("0.1.4", "0.1.7", "0.1.9", None):
        with pytest.raises(Denied):
            rc.require_retained_release(release, version)
    for field in release:
        with pytest.raises(Denied):
            rc.require_retained_release({**release, field: "wrong"}, "0.1.10")


def test_exact_rc29_fallback_and_unchanged_inventory(monkeypatch):
    b = backend()
    predecessor = MagicMock()
    monkeypatch.setattr(rc.retained_rc29, "verify_candidate_image", predecessor)
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(return_value=rc.expected_inventory()))
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    monkeypatch.setattr(rc, "unrelated_payload", MagicMock(return_value=unrelated()))
    proof = rc.verify_pair(b)
    predecessor.assert_called_once_with(b)
    assert proof["fallbackImage"] == rc.retained_rc29.CANDIDATE_IMAGE
    assert proof["candidateVersion"] == proof["fallbackVersion"] == "0.1.10"
    assert proof["expectedSkillInventoryUnchanged"] is True
    assert proof["state"] == "RC31_PAIR_VERIFIED"
    bad = {"candidateImage": rc.CANDIDATE_IMAGE, "packageQualification": rc.retained_rc29.pair_receipt()}
    with pytest.raises(Denied):
        rc.verify_prepared_packages(bad)
