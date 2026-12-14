"""R4a composition tests using synthetic R2 and R3 fixtures only."""
import copy
from datetime import timedelta

import pytest

from tools import release_evidence_collector as collector
from tools import release_evidence_planner as planner
from tools import release_evidence_reconciliation as r4
from tools import release_seal_manifest as seal
from test_release_evidence_collector import NOW, fixture, read_from
from test_release_seal_manifest import manifest, expected_packages


def inputs():
    spec, db = fixture()
    spec["skills"] = []
    m = manifest()
    m["profile"] = seal.HOST_ONLY_PROFILE
    m["overlay"]["event"]["fallback_version"] = m["overlay"]["event"]["version"]
    m["fallback_packages"] = expected_packages(m)
    m["candidate"] = dict(spec["candidate"])
    m["candidate"]["commit"] = m["candidate"].pop("sha")
    m["fallback"] = dict(spec["predecessor"])
    m["fallback"]["commit"] = m["fallback"].pop("sha")
    m["production"] = copy.deepcopy(m["fallback"])
    m["host_runs"] = copy.deepcopy(spec["run_ids"])
    m["export"]["public_image"] = spec["export"]["image"]
    m["export"]["artifacts"] = copy.deepcopy(spec["export"]["artifacts"])
    snapshot = collector.collect(spec, read=read_from(db), now=NOW)
    return spec, snapshot, m


def pins(spec, snapshot, m):
    return dict(expected_spec_sha256=r4.hash_value(spec),
                expected_snapshot_sha256=snapshot["snapshot_sha256"],
                expected_manifest_sha256=seal.sha256(seal.canonical(m)),
                expected_implementation_sha256=seal.file_digest())


def check(spec, snapshot, m, *, now=NOW, **overrides):
    options = pins(spec, snapshot, m)
    options.update(overrides)
    result = r4.reconcile(spec, snapshot, m, now=now, **options)
    assert result["authorization"] is False
    assert result["deploymentReady"] is False
    assert result["operational_gates"] == {g: "NOT_RUN" for g in seal.GATES}
    assert result["host_only_checks"] == {g: "NOT_RUN" for g in seal.HOST_ONLY_CHECKS}
    assert result["controller_compatibility"] == "NOT_RUN"
    assert result["skill_publication_reconciliation"] == "NOT_RUN"
    return result


def repin_snapshot(snapshot):
    snapshot["snapshot_sha256"] = r4.hash_value({
        k: v for k, v in snapshot.items() if k != "snapshot_sha256"
    })


def test_consistent_metadata_remains_non_authorizing_and_immutable():
    spec, snapshot, m = inputs()
    before = copy.deepcopy((spec, snapshot, m))
    result = check(spec, snapshot, m)
    assert result["state"] == "METADATA_RECONCILED / NOT AUTHORIZATION"
    assert result == check(spec, snapshot, m)
    assert (spec, snapshot, m) == before


@pytest.mark.parametrize("pin", [
    "expected_spec_sha256", "expected_snapshot_sha256",
    "expected_manifest_sha256", "expected_implementation_sha256",
])
def test_review_pin_mismatch(pin):
    spec, snapshot, m = inputs()
    wrong = "0" * 64
    if pin in ("expected_manifest_sha256", "expected_implementation_sha256"):
        wrong = "sha256:" + wrong
    assert check(spec, snapshot, m, **{pin: wrong})["state"] == "EVIDENCE_MISMATCH"


@pytest.mark.parametrize("field,value", [
    ("authorization", True), ("schema", True), ("state", "APPROVED"),
    ("scope", 1), ("extra", "PRIVATE_MARKER"),
])
def test_invalid_envelope_rejected_even_with_new_pin(field, value):
    spec, snapshot, m = inputs()
    snapshot[field] = value
    repin_snapshot(snapshot)
    result = check(spec, snapshot, m)
    assert result["state"] == "EVIDENCE_MISMATCH"
    assert "PRIVATE_MARKER" not in str(result)


def test_tampered_snapshot_without_new_pin():
    spec, snapshot, m = inputs()
    snapshot["packet"]["candidate"]["sha"] = "e" * 40
    assert check(spec, snapshot, m)["reason"] == "SNAPSHOT_PIN_MISMATCH"


@pytest.mark.parametrize("field,value,reason", [
    ("commit", "e" * 40, "CANDIDATE_MISMATCH"),
    ("ref", "release/other", "CANDIDATE_MISMATCH"),
])
def test_independently_valid_but_different_manifest(field, value, reason):
    spec, snapshot, m = inputs()
    m["candidate"][field] = value
    assert check(spec, snapshot, m)["reason"] == reason


def test_run_identity_mismatch():
    spec, snapshot, m = inputs()
    m["host_runs"]["full"] = 900
    assert check(spec, snapshot, m)["reason"] == "RUN_ID_MISMATCH"


def test_artifact_identity_mismatch():
    spec, snapshot, m = inputs()
    m["export"]["artifacts"]["shallow-host-proof"]["id"] = 900
    assert check(spec, snapshot, m)["reason"] == "ARTIFACT_METADATA_MISMATCH"


def test_wrong_report_rejected_even_if_repinned():
    spec, snapshot, m = inputs()
    snapshot["planner"]["missing"] = []
    repin_snapshot(snapshot)
    assert check(spec, snapshot, m)["reason"] == "SNAPSHOT_REPORT_MISMATCH"


def test_invalid_attempt_rejected():
    spec, snapshot, m = inputs()
    snapshot["attempts"]["host"]["export"] = 2
    repin_snapshot(snapshot)
    assert check(spec, snapshot, m)["reason"] == "INVALID_RUN_ATTEMPTS"


@pytest.mark.parametrize("delta", [timedelta(days=2), -timedelta(seconds=1)])
def test_outside_review_window(delta):
    spec, snapshot, m = inputs()
    result = check(spec, snapshot, m, now=NOW + delta)
    assert result["state"] == "EVIDENCE_INCOMPLETE"
    assert result["reason"] == "OBSERVATION_OUTSIDE_REVIEW_WINDOW"


def test_unsupported_profile_not_admitted():
    spec, snapshot, m = inputs()
    m["profile"] = seal.PROFILE
    m.pop("fallback_packages")
    m["overlay"]["event"]["fallback_version"] = "0.1.9"
    assert check(spec, snapshot, m)["reason"] == "UNSUPPORTED_RECONCILIATION_PROFILE"


def test_missing_snapshot():
    spec, snapshot, m = inputs()
    result = r4.reconcile(spec, None, m, now=NOW, **pins(spec, snapshot, m))
    assert result["state"] == "EVIDENCE_INCOMPLETE"
    assert result["authorization"] is False
    assert result["deploymentReady"] is False


def test_expired_artifact_never_reconciles():
    spec, snapshot, m = inputs()
    result = check(spec, snapshot, m, now=NOW + timedelta(days=1))
    assert result["state"] != "METADATA_RECONCILED / NOT AUTHORIZATION"
