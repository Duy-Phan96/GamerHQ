"""R4a offline Host-only metadata reconciliation. No operational authority."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from tools import release_evidence_collector as collector
from tools import release_evidence_planner as planner
from tools import release_seal_manifest as seal

MAX_AGE = timedelta(hours=24)
ENVELOPE_KEYS = (
    "schema", "state", "observed_at", "expected_sha256", "attempts",
    "packet", "planner", "authorization", "scope", "snapshot_sha256",
)
COLLECTED = "METADATA_COLLECTED / NOT AUTHORIZATION"
INCOMPLETE = "EVIDENCE_INCOMPLETE"
MISSING_SEAL = ["local seal receipt not supplied"]


class ReconciliationError(ValueError):
    """Fixed diagnostic identifier, never raw input."""


def need(condition, reason):
    if not condition:
        raise ReconciliationError(reason)


def canonical(value):
    # Reject non-JSON values and cap canonical input size.
    import json
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True, allow_nan=False).encode("ascii")
    need(len(raw) <= planner.MAX_BYTES, "INPUT_TOO_LARGE")
    return raw


def hash_value(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def same(left, right):
    return canonical(left) == canonical(right)


def result(state, reason):
    return dict(state=state, reason=reason, authorization=False,
                deploymentReady=False,
                operational_gates={gate: "NOT_RUN" for gate in seal.GATES},
                host_only_checks={check: "NOT_RUN" for check in seal.HOST_ONLY_CHECKS},
                controller_compatibility="NOT_RUN",
                skill_publication_reconciliation="NOT_RUN")


def reconcile(spec, snapshot, manifest, *, expected_spec_sha256,
              expected_snapshot_sha256, expected_manifest_sha256,
              expected_implementation_sha256, now):
    """Compare separately reviewed inputs; no authenticity or byte proof."""
    try:
        if snapshot is None:
            return result(INCOMPLETE, "SNAPSHOT_MISSING")
        need(isinstance(now, datetime) and now.tzinfo is not None
             and now.utcoffset() is not None, "INVALID_REVIEW_TIME")
        need(planner.matches(expected_spec_sha256, r"[0-9a-f]{64}")
             and planner.matches(expected_snapshot_sha256, r"[0-9a-f]{64}"),
             "INVALID_REVIEW_PIN")
        need(hash_value(spec) == expected_spec_sha256, "SPEC_PIN_MISMATCH")
        collector.validate_spec(spec)
        manifest_report = seal.validate(
            canonical(manifest), expected_manifest_sha256=expected_manifest_sha256,
            expected_implementation_sha256=expected_implementation_sha256)
        need(manifest_report["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION",
             "MANIFEST_REVIEW_FAILED")
        if manifest["profile"] != seal.HOST_ONLY_PROFILE or spec["skills"] != []:
            return result(INCOMPLETE, "UNSUPPORTED_RECONCILIATION_PROFILE")

        need(type(snapshot) is dict and set(snapshot) == set(ENVELOPE_KEYS),
             "INVALID_SNAPSHOT_FIELDS")
        need(type(snapshot["schema"]) is int and snapshot["schema"] == 1
             and snapshot["state"] == COLLECTED and snapshot["authorization"] is False
             and type(snapshot["scope"]) is str, "INVALID_SNAPSHOT_ENVELOPE")
        payload = {key: value for key, value in snapshot.items() if key != "snapshot_sha256"}
        need(snapshot["snapshot_sha256"] == expected_snapshot_sha256
             and hash_value(payload) == expected_snapshot_sha256,
             "SNAPSHOT_PIN_MISMATCH")
        need(snapshot["expected_sha256"] == expected_spec_sha256, "SNAPSHOT_SPEC_MISMATCH")
        observed = datetime.fromisoformat(snapshot["observed_at"])
        need(observed.tzinfo is not None and observed.utcoffset() == timedelta(0),
             "INVALID_OBSERVATION_TIME")
        age = now.astimezone(timezone.utc) - observed
        if age < timedelta(0) or age > MAX_AGE:
            return result(INCOMPLETE, "OBSERVATION_OUTSIDE_REVIEW_WINDOW")

        packet = snapshot["packet"]
        previous = planner.review(packet, now=observed)
        current = planner.review(packet, now=now)
        need(same(previous, snapshot["planner"]), "SNAPSHOT_REPORT_MISMATCH")
        if current["mismatches"]:
            return result("EVIDENCE_MISMATCH", "PLANNER_REVIEW_FAILED")
        if current["state"] != INCOMPLETE or current["missing"] != MISSING_SEAL:
            return result(INCOMPLETE, "REQUIRED_METADATA_INCOMPLETE")
        need(packet["seal"] is None and packet["skill_plan"] == []
             and packet["skill_evidence"] == {}, "UNEXPECTED_EVIDENCE")
        attempts = snapshot["attempts"]
        need(type(attempts) is dict and set(attempts) == {"host", "skills"}
             and attempts["skills"] == {} and type(attempts["host"]) is dict
             and set(attempts["host"]) == set(planner.HOST_RUNS)
             and all(planner.positive(v) for v in attempts["host"].values())
             and attempts["host"]["export"] == 1, "INVALID_RUN_ATTEMPTS")

        candidate = dict(manifest["candidate"])
        candidate["sha"] = candidate.pop("commit")
        predecessor = dict(manifest["fallback"])
        predecessor["sha"] = predecessor.pop("commit")
        need(same(candidate, spec["candidate"]) and same(candidate, packet["candidate"]),
             "CANDIDATE_MISMATCH")
        need(same(predecessor, spec["predecessor"])
             and same(predecessor, packet["predecessor"]), "FALLBACK_MISMATCH")
        need(same(manifest["host_runs"], spec["run_ids"])
             and same(spec["run_ids"], {k: v["id"] for k, v in packet["runs"].items()}),
             "RUN_ID_MISMATCH")
        export = manifest["export"]
        need(export["public_image"] == spec["export"]["image"] == packet["export"]["image"]
             and packet["export"]["base"] == candidate["base"], "EXPORT_MISMATCH")
        observed_artifacts = {k: {field: v[field] for field in ("id", "digest", "size")}
                              for k, v in packet["export"]["artifacts"].items()}
        need(same(export["artifacts"], spec["export"]["artifacts"])
             and same(export["artifacts"], observed_artifacts), "ARTIFACT_METADATA_MISMATCH")
        return result("METADATA_RECONCILED / NOT AUTHORIZATION", "HOST_METADATA_ONLY")
    except ReconciliationError as exc:
        return result("EVIDENCE_MISMATCH", str(exc))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, RecursionError):
        return result("EVIDENCE_MISMATCH", "INVALID_OR_UNAVAILABLE_INPUT")
