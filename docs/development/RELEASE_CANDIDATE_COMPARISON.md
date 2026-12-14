# R4b — synthetic candidate comparison (#528)

This optional offline library exercises composition of two distinct synthetic
candidate examples. It is not a compatibility validator, operational reuse
decision, controller, release plan, or deployment authority. It does not
modify R4a or the existing release infrastructure.

Each example contains spec, snapshot, manifest and independently supplied
R4a pins plus a synthetic handoff_id and controller_fingerprint and
skill_fingerprint. The handoff label must be a SHA-256-shaped string; the
two fingerprints may be such strings or null. These labels are illustrative,
not authenticated or independently verified controller/Skill identities.
They are not covered by the R4a pins and must never be treated as evidence
of actual installed state. Use parsed duplicate-rejecting JSON data as
specified by R4a, not arbitrary Python objects.

`compare_examples(first, second, now=...)` requires both R4a metadata
reviews to reconcile, then checks candidate commit/version/ref distinction,
handoff and snapshot distinction, distinct manifest pins, disjoint Host CI
run IDs and export artifact IDs/digests, and distinct expected public image
identities. It compares the supplied synthetic fingerprints descriptively:
EQUAL, CHANGED or UNKNOWN. This checks only distinctness, not sequential
release ancestry, actual qualification, or concurrent workflow admission.
The fixtures intentionally use fabricated evidence; no real release or
controller is assessed.

Every outcome has authorization=false, deploymentReady=false,
controller_compatibility=NOT_RUN, and all existing operational gates and
Host-only checks NOT_RUN. The result cannot permit enrollment reduction,
operational reuse, approval, release, or deployment. No CLI, network,
file mutation, workflow dispatch or live operation is included.

Tests:

    python -m pytest -q tests/test_release_candidate_comparison.py tests/test_release_evidence_reconciliation.py

The second synthetic fixture uses modified synthetic R4a projections and
test-computed pins. It does not collect another actual GitHub snapshot.
Cases cover distinct candidates, matching/changed/missing illustrative
fingerprints, duplicate/conflicting candidates, handoffs, runs and artifacts,
substituted snapshots/manifests/pins, malformed input and stale evidence.
All cases retain the non-authorizing result boundary.

Actual installed stable-controller qualification, authenticated provenance,
two real sequential compatible application candidates and all protected
release, backup/restore, isolation and owner acceptance gates remain
separate. No changes to frozen RC33 or active infrastructure; this is not
a way to retry or replace the blocked RC33 operation.
