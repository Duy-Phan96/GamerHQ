"""Synthetic examples only: independently reviewed R4a metadata projections."""
import copy
from datetime import timedelta

import pytest

from tools import release_candidate_comparison as r4b
from tools import release_evidence_planner as planner
from tools import release_evidence_reconciliation as r4a
from tools import release_seal_manifest as seal
from test_release_evidence_reconciliation import NOW, inputs, pins, repin_snapshot


def digest(ch):
    return "sha256:" + ch * 64


def example():
    spec, snapshot, manifest = inputs()
    return dict(spec=spec, snapshot=snapshot, manifest=manifest,
                pins=pins(spec, snapshot, manifest), handoff_id=digest("1"),
                controller_fingerprint=digest("2"), skill_fingerprint=digest("3"))


def refresh(item):
    """Repin synthetic fixture values only; never derive trust in real data."""
    spec, snapshot, m = item["spec"], item["snapshot"], item["manifest"]
    packet = snapshot["packet"]
    packet["candidate"] = copy.deepcopy(spec["candidate"])
    m["candidate"] = copy.deepcopy(spec["candidate"])
    m["candidate"]["commit"] = m["candidate"].pop("sha")
    m["host_runs"] = copy.deepcopy(spec["run_ids"])
    m["export"]["public_image"] = spec["export"]["image"]
    m["export"]["artifacts"] = copy.deepcopy(spec["export"]["artifacts"])
    for role, run in packet["runs"].items():
        run.update(id=spec["run_ids"][role], sha=spec["candidate"]["sha"],
                   ref=spec["candidate"]["ref"])
    packet["export"]["image"] = spec["export"]["image"]
    for name, art in packet["export"]["artifacts"].items():
        art.update(spec["export"]["artifacts"][name],
                   run_id=spec["run_ids"]["export"], sha=spec["candidate"]["sha"])
    snapshot["expected_sha256"] = r4a.hash_value(spec)
    snapshot["planner"] = planner.review(packet, now=NOW)
    repin_snapshot(snapshot)
    item["pins"] = pins(spec, snapshot, m)
    return item


def examples():
    first = example()
    second = copy.deepcopy(first)
    second["handoff_id"] = digest("4")
    spec = second["spec"]
    spec["candidate"].update(sha="9" * 40, ref="release/qualification-second",
                             version="1.0.0-beta.2-rc29")
    spec["run_ids"] = {k: v + 1000 for k, v in spec["run_ids"].items()}
    spec["export"]["image"] = digest("a")
    for idx, art in enumerate(spec["export"]["artifacts"].values()):
        art.update(id=art["id"] + 1000, digest=digest(str(7 + idx)))
    return first, refresh(second)


def compare(first, second, *, now=NOW):
    result = r4b.compare_examples(first, second, now=now)
    assert result["authorization"] is False
    assert result["deploymentReady"] is False
    assert result["scope"] == "SYNTHETIC_EXAMPLES_ONLY"
    assert result["controller_compatibility"] == "NOT_RUN"
    assert result["operational_gates"] == {g: "NOT_RUN" for g in seal.GATES}
    assert result["host_only_checks"] == {g: "NOT_RUN" for g in seal.HOST_ONLY_CHECKS}
    return result


def test_two_distinct_examples_are_only_descriptively_equal():
    first, second = examples()
    before = copy.deepcopy((first, second))
    for item in (first, second):
        assert r4a.reconcile(item["spec"], item["snapshot"], item["manifest"],
                             now=NOW, **item["pins"])["state"] == r4b.RECONCILED
    result = compare(first, second)
    assert result["state"] == "EXAMPLES_COMPARED / NOT AUTHORIZATION"
    assert result["controller_fingerprint_comparison"] == "EQUAL"
    assert result["skill_fingerprint_comparison"] == "EQUAL"
    assert result == compare(second, first)
    assert (first, second) == before


@pytest.mark.parametrize("field,output", [
    ("controller_fingerprint", "controller_fingerprint_comparison"),
    ("skill_fingerprint", "skill_fingerprint_comparison"),
])
@pytest.mark.parametrize("value,expected", [(digest("f"), "CHANGED"), (None, "UNKNOWN")])
def test_supplied_identity_difference_is_not_compatibility(field, output, value, expected):
    first, second = examples()
    second[field] = value
    result = compare(first, second)
    assert result["state"] == "EXAMPLES_COMPARED / NOT AUTHORIZATION"
    assert result[output] == expected


def test_duplicate_example():
    first, _ = examples()
    assert compare(first, copy.deepcopy(first))["reason"] == "DUPLICATE_OR_CONFLICTING_EXAMPLE"


def test_duplicate_handoff():
    first, second = examples()
    second["handoff_id"] = first["handoff_id"]
    assert compare(first, second)["reason"] == "DUPLICATE_OR_CONFLICTING_EXAMPLE"


@pytest.mark.parametrize("field", ["sha", "version", "ref"])
def test_candidate_identity_collision(field):
    first, second = examples()
    second["spec"]["candidate"][field] = first["spec"]["candidate"][field]
    assert compare(first, refresh(second))["reason"] == "DUPLICATE_OR_CONFLICTING_EXAMPLE"


@pytest.mark.parametrize("field", ["id", "digest"])
def test_artifact_collision(field):
    first, second = examples()
    name = planner.ARTIFACTS[0]
    second["spec"]["export"]["artifacts"][name][field] = first["spec"]["export"]["artifacts"][name][field]
    assert compare(first, refresh(second))["reason"] == "DUPLICATE_OR_CONFLICTING_EXAMPLE"


def test_ci_run_collision():
    first, second = examples()
    second["spec"]["run_ids"]["full"] = first["spec"]["run_ids"]["full"]
    assert compare(first, refresh(second))["reason"] == "DUPLICATE_OR_CONFLICTING_EXAMPLE"


@pytest.mark.parametrize("field", ["snapshot", "manifest", "pins"])
def test_cross_example_substitution(field):
    first, second = examples()
    second[field] = copy.deepcopy(first[field])
    assert compare(first, second)["state"] == "EXAMPLES_MISMATCH"


@pytest.mark.parametrize("field,value", [
    ("handoff_id", None), ("controller_fingerprint", "latest"),
    ("skill_fingerprint", True), ("extra", "PRIVATE_MARKER"),
    ("pins", {"authorization": True}),
])
def test_invalid_example(field, value):
    first, second = examples()
    second[field] = value
    result = compare(first, second)
    assert result["reason"] == "INVALID_EXAMPLE"
    assert "PRIVATE_MARKER" not in str(result)


def test_missing_example_and_stale_evidence():
    first, second = examples()
    assert compare(first, None)["state"] == "EXAMPLES_INCOMPLETE"
    assert compare(first, second, now=NOW + timedelta(days=2))["state"] == "EXAMPLES_INCOMPLETE"
