"""R4b synthetic two-candidate comparison, never operational compatibility."""
from __future__ import annotations

from tools import release_evidence_planner as planner
from tools import release_evidence_reconciliation as r4a
from tools import release_seal_manifest as seal

FIELDS = {"spec", "snapshot", "manifest", "pins", "handoff_id",
          "controller_fingerprint", "skill_fingerprint"}
PINS = {"expected_spec_sha256", "expected_snapshot_sha256",
        "expected_manifest_sha256", "expected_implementation_sha256"}
DIGEST = r"sha256:[0-9a-f]{64}"
RECONCILED = "METADATA_RECONCILED / NOT AUTHORIZATION"


def report(state, reason, controller="NOT_COMPARED", skills="NOT_COMPARED"):
    return dict(state=state, reason=reason, scope="SYNTHETIC_EXAMPLES_ONLY",
                authorization=False, deploymentReady=False,
                controller_compatibility="NOT_RUN",
                controller_fingerprint_comparison=controller,
                skill_fingerprint_comparison=skills,
                operational_gates={gate: "NOT_RUN" for gate in seal.GATES},
                host_only_checks={check: "NOT_RUN" for check in seal.HOST_ONLY_CHECKS})


def compare_fingerprints(left, right):
    if left is None or right is None:
        return "UNKNOWN"
    return "EQUAL" if left == right else "CHANGED"


def valid_example(example):
    return (type(example) is dict and set(example) == FIELDS
            and type(example["pins"]) is dict and set(example["pins"]) == PINS
            and planner.matches(example["handoff_id"], DIGEST)
            and all(example[k] is None or planner.matches(example[k], DIGEST)
                    for k in ("controller_fingerprint", "skill_fingerprint")))


def distinct_examples(left, right):
    """Check distinct synthetic identity sets after individual R4a review."""
    a, b = left["spec"], right["spec"]
    for field in ("sha", "version", "ref"):
        if a["candidate"][field] == b["candidate"][field]:
            return False
    if left["handoff_id"] == right["handoff_id"]:
        return False
    if (left["snapshot"]["snapshot_sha256"] == right["snapshot"]["snapshot_sha256"]
            or left["pins"]["expected_manifest_sha256"] == right["pins"]["expected_manifest_sha256"]):
        return False
    if set(a["run_ids"].values()) & set(b["run_ids"].values()):
        return False
    if a["export"]["image"] == b["export"]["image"]:
        return False
    for field in ("id", "digest"):
        if ({v[field] for v in a["export"]["artifacts"].values()}
                & {v[field] for v in b["export"]["artifacts"].values()}):
            return False
    return True


def compare_examples(first, second, *, now):
    """Compare two supplied synthetic examples; no claim about real candidates.

    Fingerprints and handoff IDs are caller-supplied synthetic labels, not
    authenticated identities. Equality is descriptive, not compatibility.
    """
    try:
        if first is None or second is None:
            return report("EXAMPLES_INCOMPLETE", "EXAMPLE_MISSING")
        if not valid_example(first) or not valid_example(second):
            return report("EXAMPLES_MISMATCH", "INVALID_EXAMPLE")
        for example in (first, second):
            review = r4a.reconcile(example["spec"], example["snapshot"],
                                   example["manifest"], now=now, **example["pins"])
            if review["state"] != RECONCILED:
                state = ("EXAMPLES_INCOMPLETE" if review["state"] == "EVIDENCE_INCOMPLETE"
                         else "EXAMPLES_MISMATCH")
                return report(state, "INDIVIDUAL_METADATA_NOT_RECONCILED")
        if not distinct_examples(first, second):
            return report("EXAMPLES_MISMATCH", "DUPLICATE_OR_CONFLICTING_EXAMPLE")
        return report(
            "EXAMPLES_COMPARED / NOT AUTHORIZATION", "SYNTHETIC_COMPARISON_ONLY",
            compare_fingerprints(first["controller_fingerprint"], second["controller_fingerprint"]),
            compare_fingerprints(first["skill_fingerprint"], second["skill_fingerprint"]))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, RecursionError):
        return report("EXAMPLES_MISMATCH", "INVALID_OR_UNAVAILABLE_INPUT")
