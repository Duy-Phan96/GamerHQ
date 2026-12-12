# Offline release seal manifest — R3 first slice (#528)

**Experimental, review only. Not a sealer, execution plan, controller, or
release approval.** Owner authorized isolated offline development while RC27
continues; operational adoption remains separately reviewed and is excluded
from RC27/RC28. No existing release script or controller is changed.

The initial schema deliberately covers only the RC26/RC27 Event Manager-only
overlay pattern, not arbitrary future packages or deployments. A separate
reviewed schema/profile is required for a different build shape, capability
contract, Skill inventory or release family.

## Interface

The manifest is an expected-input JSON object. A reviewer must independently
pin its canonical SHA-256 and the exact reviewed validator source-file SHA-256.
Do not derive trusted expected hashes from the untrusted input at validation
time. These are hash bindings, not signatures or an authorization system.
The caller must establish the provenance of both expected hashes separately.
The self-file hash is a consistency check, not a way to trust compromised code.

Run from repository root:

    python -m tools.release_seal_manifest manifest.json \
      --expected-manifest-sha256 sha256:<reviewed-manifest-hash> \
      --expected-implementation-sha256 sha256:<reviewed-module-file-hash>

Replace placeholders with independently reviewed full lowercase digests.
Canonical JSON is ASCII, sorted object keys, compact separators and no
nonfinite constants; array order is preserved. Whitespace/key order in JSON
input do not alter the canonical digest. Input is capped at 64 KiB, duplicate
keys (including nested keys), unknown fields, wrong types and malformed
values are rejected. No observed values, commands, executable fragments,
arbitrary paths, URLs, environment or gate overrides are accepted.

Exit 0: MANIFEST_CONSISTENT / NOT AUTHORIZATION.
Exit 2: MANIFEST_BLOCKED with a fixed diagnostic. Both always report
authorization=false, deploymentReady=false and all eleven operational
verification groups NOT_RUN. The tool reads the input file and its own module
only, prints JSON, and does not perform any network, Git, Docker, SSH,
deployment, extraction or file mutation. Never use its exit code as an
approval or pipe its output into a privileged workflow.

## Required schema (all fields required, no extras)

See the synthetic manifest() fixture in tests/test_release_seal_manifest.py
for a complete example. All SHA-256 values use sha256: followed by 64 lowercase
hex characters; commit identities are full 40-character lowercase Git SHAs.

| Object | Expected data |
| --- | --- |
| Root | schema=1, profile=event-manager-only-overlay-v1, implementation_sha256 |
| candidate | exact Host repo, commit, beta RC version, release ref, pinned Python base |
| fallback, production | each exact commit, version, image; production may equal fallback |
| host_runs | distinct full, shallow, export run IDs |
| export | public_image (OCI index), config_digest, source_archive_sha256, image_archive_sha256, image_archive_bytes |
| export.artifacts | exactly shallow-host-proof and shallow-host-public-image, each id/digest/size |
| export.locks | exact requirements.lock and requirements-skills.lock hashes |
| export image shape | base_layers=4, public_layers=18, sealed_layers=21, max_final_layers=32, platform=linux/amd64 |
| public_packages | exactly Progression, Recurring Posts and AWIN distributions, each version/source_sha256 |
| overlay.sdk | version/source_sha256 of expected fallback wheel |
| overlay.event | version, source_sha256, tag_commit, pr_commit, fallback_version, three named pr_runs (portable, host_pair, official_pair), main_run, tag_run, exact existing capability set |
| overlay.progression | tag_commit, exact existing capability set; version/hash come from public_packages |

The three PR selectors refer respectively to the Event Manager repository's
fixed workflows ci.yml, phase5-completion-pair.yml, and official-pair.yml.
These roles were checked against historical exact-run metadata; the manifest
validator itself does not query or verify CI.

IDs are bounded positive integers, not booleans. Candidate version must be
newer than fallback, production no newer than fallback; conflicting
baseline identities, duplicate run IDs or export artifact IDs/hashes and
conflicting index/config/baseline image identities are rejected. Versions
are strict numeric triples for packages; Event Manager must advance.
Profile constrains capability sets and layer/platform shape. Exact wheel
names and GitHub endpoints are not generated here; future reviewed invariant
implementation would derive them from fixed distribution contracts, never
from arbitrary paths or strings. Source commit ancestry, run/job correctness,
artifact expiry, installed versions and published digests are NOT established
by shape validation or matching manifest hash.

## Preserve all existing verification groups

The reference is the exact historical RC26 seal helper
(280f64d246b9dd610511354f697b11af13be821e) and RC27 helper
(fdf91f6d2e3b003d41943a9b46de4120ce63fc9b), as recorded in #528.
The R3 design review enumerated these independent checks:

| Operational gate | Existing RC27 reference | Actual evidence still needed |
| --- | --- | --- |
| source_ci_and_skill_publication | 20–31 | exact reviewed CI runs/jobs, tag and source lineage |
| privilege_lock_and_live_baseline | 32–58 | actual lock, owner boundary, daemon and production/fallback identity |
| export_metadata_and_zip_bytes | 58–77 | actual export identity, expiry and archive byte hashes |
| proof_archive_locks_and_packages | 78–106 | proof contents, inner archive hashes, lock/package pins |
| oci_descriptor_bytes_platform_and_ancestry | 107–181 | actual descriptor sizes/hashes, unique regular members, config/platform/chain |
| imported_image_and_build_commit | 183–201 | actual imported image/config/commit |
| verified_wheels_and_offline_overlay | 203–231 | actual published/fallback wheel bytes and isolated build |
| sealed_image_and_dependency_check | 232–250 | exact layer ancestry, runtime config, pip check |
| installed_bytes_runtime_api_and_capabilities | 251–293 | actual installed SDK/Skill bytes, probe and capabilities |
| unchanged_payload_and_exact_inventory_delta | 294–361 | actual public/fallback/sealed payload and inventory equality/delta |
| unchanged_live_snapshots_and_seal_receipt | 363–369 | actual before/after state and non-authorizing receipt |

Every group remains NOT_RUN even if the manifest is structurally consistent.
This list is a reporting inventory, not a replacement for the existing gates.
R1/R2 remain standalone metadata tools; this first R3 slice does not import
their pending PRs. Any later translation must be explicitly reviewed and must
not auto-pin observed metadata or claim local proof from R2 output. The
existing protected prepare/cutover/Production approvals, actual byte checks,
signature/provenance, restoration and #370 capacity lifecycle remain separate.
No actual archive/OCI/installed-byte checker, sandbox execution, sealing
runner, signature validation, controller or automatic release is implemented.

## Regression scope

Run with repository test isolation:

    python -m pytest -q tests/test_release_seal_manifest.py

Tests cover valid shape and deterministic pins, conflicting identities,
invalid/missing/duplicate fields, wrong digests, changed pinned inputs,
unsupported capabilities/platform/layers, malformed or oversized JSON,
sanitized failure, CLI read-only behavior and non-authorizing output.
Historical expected-input projections of RC26 and RC27 in the same test file
also exercise both exact profiles, the shared invariant fields and cross-release
pin substitution. The expected values are mapped from the two immutable seal
helper source files and exact VERSION files, not from downloaded artifact bytes
or a live receipt. Tests use independently selected fixture values, with pins
computed within the test; no actual owner review or authorization is simulated.
Synthetic and historical projection tests do not establish actual release
evidence or gate parity. Before any adoption: separate IRM review of the mapping,
independent byte/OCI and disposable fixture parity tests, exact candidate CI,
and all unchanged existing release gates.
