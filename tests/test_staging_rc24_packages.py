"""RC24 same-version protected package gate regressions, synthetic Docker only."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock
import json

import pytest

from tools.staging_automation import rc24_packages as rc
from tools.staging_automation.policy import Denied
from tools.staging_automation.rc21_inventory import _expected


def backend():
    return SimpleNamespace(profile={"environment": "staging"}, run=MagicMock())


def test_exact_pins():
    assert rc.BASELINE_IMAGE == rc.retained_rc23.CANDIDATE_IMAGE
    assert rc.CANDIDATE_COMMIT == "f5390dd15784a204049ec6a25b9f60001fc23a08"
    assert rc.CANDIDATE_IMAGE == "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
    assert rc.FALLBACK_SDK_VERSION == rc.SDK_VERSION == "0.3.3"
    assert rc.FALLBACK_VERSION == rc.SKILL_VERSION == "0.1.7"
    assert rc.PROGRESSION_VERSION == "0.2.0"


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("change", ["extra", "missing", "xp", "sdk", "event", "entry", "root"])
def test_inventory_rejects_all_deltas(side, change):
    expected = _expected("0.3.3", "0.1.7")
    values = [deepcopy(expected), deepcopy(expected)]
    rc.require_inventory_delta(*values)
    value = values[side]
    if change == "extra":
        value["packages"]["unreviewed"] = "1"
    elif change == "missing":
        del value["entries"]["progression"]
    elif change == "xp":
        value["packages"]["gamerhq-skill-xp-progression"] = "0.3.0"
    elif change == "sdk":
        value["packages"]["gamerhq-skill-sdk"] = "0.3.2"
    elif change == "event":
        value["entries"]["event-manager"][1] = "0.1.8"
    elif change == "entry":
        value["entries"]["progression"][2] = "other:create_skill"
    else:
        value["unknown"] = True
    with pytest.raises(Denied):
        rc.require_inventory_delta(*values)
    with pytest.raises(Denied):
        rc.require_inventory_delta(value, value)


def payload():
    return {name: "a" * 64 for name in (
        "gamerhq_skill_xp_progression/__init__.py",
        "gamerhq_skill_xp_progression/progression.py",
        "gamerhq_skill_xp_progression-0.2.0.dist-info/METADATA",
        "gamerhq_skill_xp_progression-0.2.0.dist-info/entry_points.txt")}


def test_payload_probe_is_offline_and_fail_closed():
    b = backend()
    b.run.return_value = json.dumps(payload())
    assert rc.progression_payload(b, rc.CANDIDATE_IMAGE) == payload()
    argv = b.run.call_args.args[0]
    for flag in ("--pull", "--network", "--read-only", "--no-healthcheck", "--cap-drop"):
        assert flag in argv
    assert "--volume" not in argv and "--env-file" not in argv
    with pytest.raises(Denied):
        rc.progression_payload(b, "unreviewed")
    for invalid in ("not json", "{}", json.dumps({**payload(), "extra": "a" * 64}),
                    json.dumps({key: "x" for key in payload()})):
        b.run.return_value = invalid
        with pytest.raises(Denied):
            rc.progression_payload(b, rc.PUBLIC_IMAGE)


def test_candidate_rejects_layer_and_payload_changes(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc, "inspect_image", MagicMock(side_effect=[["base"] * 18, ["wrong"] * 21]))
    probe = MagicMock()
    monkeypatch.setattr(rc, "verify_candidate_sdk", probe)
    with pytest.raises(Denied):
        rc.verify_candidate_image(b)
    probe.assert_not_called()
    monkeypatch.setattr(rc, "inspect_image", MagicMock(side_effect=[["base"] * 18, ["base"] * 18 + ["new"] * 3]))
    b.run.return_value = json.dumps({"healthy": True, "gatewayStarted": False,
        "artifactSha256": rc.SKILL_SHA256, "runtimeApi": "1", "capabilities": list(rc.CAPABILITIES)})
    altered = payload()
    altered["gamerhq_skill_xp_progression/progression.py"] = "b" * 64
    monkeypatch.setattr(rc, "progression_payload", MagicMock(side_effect=[payload(), altered]))
    with pytest.raises(Denied):
        rc.verify_candidate_image(b)


def test_pair_and_prepared_exact_receipt(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc.retained_rc23, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    monkeypatch.setattr(rc, "inventory", MagicMock(return_value=_expected("0.3.3", "0.1.7")))
    monkeypatch.setattr(rc, "progression_payload", MagicMock(return_value=payload()))
    proof = rc.verify_pair(b)
    assert proof["state"] == "RC24_PAIR_VERIFIED"
    assert proof["progressionPayloadUnchanged"] is True
    prepared = {"candidateImage": rc.CANDIDATE_IMAGE, "packageQualification": proof}
    rc.verify_prepared_packages(prepared)
    for key in proof:
        bad = deepcopy(prepared)
        bad["packageQualification"][key] = "wrong"
        with pytest.raises(Denied):
            rc.verify_prepared_packages(bad)
    b.profile["environment"] = "production"
    with pytest.raises(Denied):
        rc.verify_pair(b)


def test_restore_and_prestart_rollback(monkeypatch):
    b = backend()
    rehearsal = MagicMock()
    monkeypatch.setattr(rc, "_rehearse_restored_tenants", rehearsal)
    rc.rehearse_restored_tenants(b, rc.CANDIDATE_IMAGE, rc.BASELINE_IMAGE, {})
    rehearsal.assert_called_once_with(b, rc.CANDIDATE_IMAGE, rc.BASELINE_IMAGE, {},
        expected_fallback=rc.BASELINE_IMAGE, fallback_version="0.1.7", candidate_version="0.1.7", run=None)
    stopped = {"Image": rc.BASELINE_IMAGE, "State": {"Running": False}}
    rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": False}, stopped)
    for marker in (True, None):
        with pytest.raises(Denied):
            rc.require_prestart_rollback({"phase": "CHECKPOINTED", "candidateMayHaveStarted": marker}, stopped)


def test_pair_rejects_changed_fallback_progression_payload(monkeypatch):
    b = backend()
    monkeypatch.setattr(rc.retained_rc23, "verify_candidate_image", MagicMock())
    monkeypatch.setattr(rc, "verify_candidate_image", MagicMock(return_value=["layer"] * 21))
    altered = payload()
    altered["gamerhq_skill_xp_progression/progression.py"] = "b" * 64
    monkeypatch.setattr(rc, "progression_payload", MagicMock(side_effect=[altered, payload()]))
    with pytest.raises(Denied):
        rc.verify_pair(b)
