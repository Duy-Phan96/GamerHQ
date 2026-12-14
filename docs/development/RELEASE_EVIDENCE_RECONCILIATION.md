# R4a — offline Host metadata reconciliation (#528)

R4a composes existing R1, R2 and R3.1 contracts without changing them.
It is an optional development library, not a workflow, controller, sealer,
operational compatibility decision or release authority. It is not part of
the frozen RC33 candidate or a replacement for any blocked operation.

## Input and result

The pure `reconcile` function takes three parsed JSON objects: R2 reviewed
specification, R2 snapshot and R3.1 expected manifest. The caller must supply
separately reviewed exact spec and snapshot SHA-256 pins (64 lowercase hex
characters), the R3 manifest and implementation pins (sha256: prefix), and
a timezone-aware review time. Do not derive trusted pins from untrusted
observations; hashes alone establish neither provenance nor authorization.
Inputs are bounded to 256 KiB canonical JSON per spec/snapshot payload and
the existing 64 KiB manifest bound. Callers must use duplicate-rejecting JSON
parsers before handing parsed objects to this library. There is no CLI,
network request, file write, artifact download, workflow invocation or
runtime state mutation.

The first slice supports only the existing Host-only manifest profile and
an explicitly empty R2 Skill-publication collection. It cross-checks the
candidate, fallback, Host CI run IDs, public-image expectation and two
artifact metadata records, revalidates the R1 packet at collection and
review time, checks the exact snapshot envelope and run-attempt shape,
and rejects stale/future observations. The fixed 24-hour review window
is a conservative offline freshness check, not an operational validity
period; artifact expiry may be earlier. The R2 base, public-image and
fallback values remain caller expectations, not observed image bytes.

States:
- METADATA_RECONCILED / NOT AUTHORIZATION — supported overlapping metadata
  agrees. No seal receipt, installed inventory or actual bytes verified.
- EVIDENCE_INCOMPLETE — missing snapshot, unsupported profile or insufficient
  or out-of-window metadata.
- EVIDENCE_MISMATCH — incompatible or malformed inputs, pins or reports.

Every output always has authorization=false, deploymentReady=false,
all eleven operational gates and three Host-only checks NOT_RUN,
controller compatibility NOT_RUN and Skill publication reconciliation
NOT_RUN. No output is a protected gate decision. R2's metadata projection
does not retain all original GitHub evidence (including original repo IDs,
asset identity and complete response provenance); R4a does not reconstruct
or attest missing data. Production identity and actual package inventory
remain outside the cross-check. Source/review authenticity, current CI
and artifact byte verification, capacity, backup/restore, tenant isolation
and all owner approvals stay with the existing authorized processes.

## Qualification

`python -m pytest -q tests/test_release_evidence_reconciliation.py tests/test_release_evidence_collector.py tests/test_release_evidence_planner.py tests/test_release_seal_manifest.py`

Tests compose existing synthetic fixtures and cover unchanged inputs,
determinism, wrong independent pins, tampering, malformed envelopes,
cross-candidate/run/artifact mismatches, replay-window limits, expired
artifacts and unsupported profiles. No actual GitHub or VPS operations
are executed by these tests. Exact repository CI remains required.

Next separate R4 slice: synthetic comparison of distinct candidate
expectations and changed controller/Skill identities, duplicate/conflicting
handoffs and explicit unsupported release types. No claim of installed
controller compatibility or removal of enrollment until separate reviewed
qualification and operational adoption. Existing registered workflows,
release helpers, authorization, security gates and active environments
remain unchanged.
