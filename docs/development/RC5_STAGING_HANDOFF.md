# RC5 staging handoff (source-only)

- Exact RC5 candidate: 509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b; CI 46186108803 (five jobs PASS).
- Expected existing RC4 source: bc090665e6ffd24f16cc26b5f67f666c8e3f98a5.
- Owner observation: rootless gamerhq-staging-bot healthy, image prefix e44566ceb121, 30 GB available. Exact image and controller state must be revalidated before an operation.
- RC4 controller source #354: 8fe109bbd0cae2dd0436e25099b44627c2a2a5ef. No alteration of installed policy or historical journals here.

Use the existing verified single-layer overlay builder, protected operation lock,
OIDC preparation and cutover, and dual-tenant backup/rollback proof. Do not
reinterpret the already completed RC4 journal as RC5 authorization.

The qualification workflow independently computes the exact git archive digests,
checks the unchanged dependency/schema/SDK/startup paths, rejects deleted
deployed paths and permits exactly the two reviewed Host integration changes.
It does not contact the VPS or register any live workflow. The removed RC4
release documentation is outside the overlay allowlist.

Next: record digest and CI receipt, attest full live image/Host identity and
controller checkpoint, prepare a reviewed RC5-specific binding that preserves
the two admitted staging guilds and historical RC4 evidence. Owner-reviewed
backup/restore and protected activation are required before changing a live
container. The previous RC4 deployment controller cannot accept RC5 as-is.
