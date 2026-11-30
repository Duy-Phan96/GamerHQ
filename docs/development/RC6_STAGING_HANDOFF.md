# RC6 protected Staging handoff (source-only)

- Candidate release PR #367: 151acb38cfbea47184ed460525701ed8aeee90ce, version 1.0.0-beta.2-rc6.
- Exact candidate CI 46439354261: PASS. Independent immutable source qualification 46440130851: PASS (unchanged dependencies, schema, SDK, startup, tools and Host adapters; exact reviewed 21 deployed paths; no deletions).
- RC6 archive SHA256: 159b874d97503e7ede317ab0f7fb430b8fb32f4507da5a7ea3276fc8cf472a14.
- Previous active RC5 source 509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b, archive a137aa4b0e029316e5280188430e9cbd4bb6e7e91a5b024827131d19804dfe53, image sha256:f233002ae40337f75f018393036147de1e1d578c9e6ceee1005bcf38d011d0a3, cutover run 46262609322. These historical receipts must match the installed controller, terminal journal and live image before enrollment.
- Previous controller: #364, exact 906d6100cb47a22d540c5f58c1fb8f4a6a15546b. New fixed generation active-pilot-rc6-v5, same staging application and two-guild cohort, previous RC5 as fallback.
- Reuse the existing single-layer overlay, owner-protected OIDC, operation lock, backup/restore and rollback state machine. Historical policy, journals, worker and access remain unchanged. No new credentials or infrastructure.

## Next gate

1. Complete exact controller CI in #368 including pure policy, sealed transition, existing security tests and disposable root fixture E2E. Record exact controller SHA and installer checksum; no actual VPS access in CI.
2. Register only the two reviewed RC6 workflow files on main through a separate PR. They must be byte-identical to the reviewed controller and retain deployment-security, main-only dispatch, immutable existing client pin and separate RC6 generation check. No application merge into main.
3. Owner-local reviewed enrollment using tools/enroll_staging_rc6.py with explicit approval phrase ENROLL RC6 ACTIVE PILOT UPGRADE, verified installer hash and exact controller source. Do not execute until all above gates pass. Enrollment validates terminal RC5 evidence and live Staging baseline under existing lock; it is not activation approval.
4. Protected RC6 prepare verifies storage, authority, candidate CI and archive, offline image, dual-tenant backup/restore and rollback rehearsals. Stop on any failure. Separate protected RC6 cutover only after preparation PASS and owner review. Do not reuse stale preparation.
5. Verify exact active RC6 and execute #134 functional acceptance in the consolidated handoff on the release branch. No Production mutation or release tag. The old acceptance workflow client pin is not automatically authorized for RC6; functional member tests remain required regardless.

This is source preparation only. No controller enrollment, protected workflow dispatch, live backup, container change or Discord mutation occurred. Main history issue remains separate for Production; no force merge or history rewrite.
