# Offline release evidence planner (R1, #528)

This optional development utility checks consistency of **caller-supplied** metadata.
It is not a trusted collector, release manifest, authority, controller, or substitute
for RELEASE_CHECKLIST.md, protected verification, actual bytes or owner approvals.
It reads a bounded JSON file and prints only fixed diagnostic messages and a checklist.
It does not execute commands, fetch GitHub data, write files, handle secrets or connect to a server.

Run from the repository root: `python -m tools.release_evidence_planner packet.json --as-of 2030-01-01T00:00:00Z`.
Use the current UTC time for actual review (omit --as-of); the explicit option supports
reproducible historical/synthetic review, never freshness authorization.
Exit codes: 0 metadata consistent / not authorization; 1 incomplete; 2 mismatch/invalid.
All states always set authorization false. An exit 0 does not prove that the packet is truthful.

Schema 1 (all keys required; null allowed for missing run, artifact, export, seal or
Skill evidence entries; explicit empty Skill plan means no independent publication
to check, not that installed inventory is verified):
- candidate: repo, sha, ref (release/... branch without refs/heads prefix), version, base
  (reviewed docker.io/library/python@sha256 digest); predecessor: sha, version, image.
- runs: full, shallow, export; each run: id, repo, sha, ref, workflow (path),
  event, status, conclusion, jobs (name -> conclusion or null). Host roles use the
  current tests.yml five-job matrix and shallow-host-qualification.yml qualify job,
  pull_request for full/shallow and workflow_dispatch for export. Normalize GitHub
  head_branch to ref and workflow path to path without a ref suffix. Only required
  jobs belong in this projection; do not omit failed required jobs.
- export: base, image (public OCI digest), artifacts mapping shallow-host-proof and
  shallow-host-public-image; each: id, run_id, sha, digest, size, expired, expires_at
  (UTC YYYY-MM-DDTHH:MM:SSZ). Digests include sha256: prefix; size is bytes.
- skill_plan: list of reviewed independent Skill publication expectations: repo,
  version, sha (released source), wheel_digest (sha256: prefix), workflow, jobs (names).
  skill_evidence: keyed by repo; each: tag, tag_sha, wheel_digest, release_run with
  the run schema above, ref is the tag name, event push. No assumption of authority
  from the caller's plan. Other package provenance and pair CI stay canonical gates.
- seal: sha, public_image, candidate_image, fallback_image, receipt_digest,
  gateway_started, activation_authorized; last two must be false. This is a claimed
  owner-local receipt projection, NOT a validated receipt or actual private image.

Use synthetic fixture in tests/test_release_evidence_planner.py as a schema example.
No private paths, raw logs, secrets, URLs containing tokens or member data in the
packet. Unknown fields rejected and never echoed. The report does not verify
actual GitHub identity, current branch/tag state, actual job completeness outside
the explicit schema, source ancestry, binary contents, local receipt authenticity,
installed inventory, backup capacity, restore safety, or live authorization.
Before use in future release preparation, compare schema against actual required
workflow jobs; changes require reviewed update. No automation/collector or execution
integration in R1. Never route exit 0 into a privileged workflow.
