# R5-C3a — integrated offline assessment (#528)

This component combines the existing release_engine interface negotiation
and actual-byte verifier with the established backup_database.verify
SQLite integrity check. The single assess_offline function accepts
caller-owned binary streams and independently supplied expected identities.
It does not replace existing production or Staging checks.

## Behavior

1. Negotiate the explicitly supported offline interface revision 1.0.
   Available capabilities are artifact.bytes and sqlite.snapshot.
2. Reject a snapshot expected to exceed the offline 64 MiB limit before
   reading either stream. This limit is not a new operational backup policy.
3. Check candidate size and SHA-256 without extracting or executing it.
   Reject candidate mismatch before consuming the snapshot.
4. Stream the supplied snapshot into a privately owned temporary file,
   checking its expected size and SHA-256 during the copy. Never run SQLite
   verification on unmatched bytes.
5. Apply the existing SQLite integrity and games-table check to that
   private copy. Clean up the private directory on success or failure.

The returned assessment distinguishes unsupported interface, size limit,
candidate or snapshot rejection, invalid database, unavailable check, and
passed offline checks. It does not disclose raw diagnostics or paths.
Streams are caller-owned, start at byte zero, and must be complete stable
objects. They are never closed or rewound by the assessment.

## Explicit non-goals

A result of OFFLINE_CHECKS_PASSED is not a release readiness or authorization
receipt. It does not authenticate expected digests, prove that a stream
came from a particular server, establish the complete application schema,
bind an installed engine, or verify a live environment. The supplied
snapshot must already be a standalone consistent backup; a live SQLite
file or incomplete WAL capture is not supported. The component imposes
no blocking-stream timeout and does not sandbox SQLite. It must not be
treated as a service for arbitrary remote input.

Schema migration rehearsal and isolated preflight composition are
separately exercised by the existing tests from #578 and #580. This
component does not run migrations, make an operational backup, restore
data, start containers, register workflows, or apply a release. The
operator status model remains descriptive; this assessment does not
advance a deployment into an approval or execution phase.

## Baseline and qualification

Base: Develop 55257c7cd0520b1f26ca1fa858ba204ea3b0c625, post-merge
CI 49360832845 passed. Existing backup_database.verify is reused without
changes. Tests create disposable SQLite databases with the established
offline fixture pattern and verify actual snapshot bytes, invalid data,
unsupported interfaces, early rejection and temporary-copy cleanup.

    python -m pytest -q tests/test_release_engine_assessment.py

Historical #561 is a separate review reference. Its generation, activation,
cutover and enrollment E2E code is substantially different from Develop.
Preserve existing obligations for exact installed identity, candidate and
fallback qualification, permissions/capacity, durable recovery, tenant
isolation and historical enrollment tests. A full reviewed dependency and
test closure is still required before an operational adapter can be
selected or qualified. No RC33 operation is reconstructed or replaced
here, and no existing controller is installed or modified.
