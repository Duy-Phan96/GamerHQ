# GitHub release evidence collector (R2, #528)

Optional developer tool; not a release controller, trusted byte verification, or
deployment authorization. Depends on the R1 evidence planner (#529). Owner
authorized separate R2 development in #528; existing releases are excluded.

## Usage

Run from the repository root with Python 3.12+:

    python -m tools.release_evidence_collector reviewed-expectations.json

The tool prints a JSON envelope to stdout. Exit 0 means collection succeeded,
not permission to deploy; exit 2 means collection blocked. No output file,
server connection, artifact download, Git change, workflow dispatch or approval.
For private repos, use an existing suitably scoped read-only GITHUB_TOKEN in
the environment (Actions, Contents and Metadata read); do not grant more access
or supply tokens in the JSON. Do not paste credentials, raw responses, private
logs or local server receipts into GitHub. HTTPS GET only, fixed GitHub API
host, allowlisted paths, no redirects, 15-second request timeout, 128 requests
maximum, 1 MiB per response, no automatic retry or fallback to latest.

## Reviewed expectation schema

Supply explicit expected values independently of the observed GitHub responses:
- candidate, predecessor: same exact objects as R1; Host candidate ref and SHA,
  version, reviewed base; predecessor version, SHA and image digest.
- host_repo_id: expected immutable numerical GitHub repository ID.
- run_ids: full, shallow, export, each a distinct positive exact run ID.
- export: image (expected public OCI digest), artifacts (exactly
  shallow-host-proof and shallow-host-public-image, each with id, digest, size).
- skills: list (maximum 10) of explicitly reviewed publications. Each object:
  repo, repo_id, version, sha, wheel_digest, workflow, jobs, run_id, asset_id,
  wheel_name, prerelease (explicit boolean matching publication policy).
  Empty list is an explicit decision not to collect independent Skill publication
  evidence; not proof of installed inventory. Use exact direct commit tags only.
  The expected wheel name must match the supported universal wheel convention.

The synthetic fixture in tests/test_release_evidence_collector.py shows the full
schema. Do not generate the expectations by copying the collector's own observed
values. The source VERSION is read at the candidate SHA; base, OCI image and
predecessor are supplied expectations, not observed Docker/proof bytes.

## Verification and output

The collector reads exact repository IDs, direct refs, candidate VERSION,
exact run metadata, attempt-specific jobs, export artifacts and Skill tag/release
metadata; validates repository/head/branch/event/workflow binding, successful
terminal CI, unique expected jobs and artifact IDs, expiry and expected
digest/size, exact wheel identity and policy. It rechecks run attempts and
refs; this reduces races but cannot provide an atomic GitHub snapshot.
Conservative limits: one complete page (up to 100 jobs or artifacts; reject
total-count mismatch), fewer than 30 embedded release assets (manual review
otherwise), export run attempt 1 only because artifact metadata does not expose
attempt provenance. No unsupported annotated tags, ambiguous or nonterminal
data, failed run, stale artifact, or guessed evidence. An unavailable endpoint
blocks collection. Readback can also block on unrelated asset metadata changes.

Output contains observed_at, expected_sha256 (canonical expected input hash),
attempts, packet (R1 schema), planner (R1 report), scope, authorization=false
and snapshot_sha256 (canonical envelope without that field). Canonical JSON
uses sorted keys, compact separators and ASCII encoding; hashes identify the
supplied data, not a signature or proof of authenticity. The seal is always null.
The planner therefore returns EVIDENCE_INCOMPLETE for the missing local seal
even on successful collection. No automatic changes to the existing release
checklist or protected gate.

R2 does NOT collect every seal-script prerequisite: independent Skill PR/main
CI, reviewed lock/overlay inventory, actual wheel/ZIP/OCI bytes, local receipt,
predecessor/source ancestry, backup/restore, live acceptance and owner approvals
remain separate required checks. Do not route collector output or its exit code
into privileged execution. R3 refactoring is a separate high-impact review after
the current release. No new workflow or credential scope is installed here.

## Tests

    python -m pytest -q tests/test_release_evidence_collector.py tests/test_release_evidence_planner.py

Fixtures are synthetic, use injected GET responses or mocked transport, and do
not contact GitHub or a live server. Exact-head repository CI and separate
representative actual-metadata review remain mandatory before integration.
