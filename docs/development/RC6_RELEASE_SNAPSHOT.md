# GamerHQ RC6 release snapshot

## Decision

- Version: 1.0.0-beta.2-rc6.
- Frozen Develop source: 9122ed1b03bcf82ab9e1d41bbc1247f979513fcb (merged PR #366).
- Candidate SHA: exact head of RC6 release PR, recorded in its body.
- Decision: BLOCKED pending exact-candidate CI, immutable Staging qualification and actual member acceptance.
- Scope frozen: consolidated fixes, no new features.

## Integrated scope and evidence

#366 exact head 684d22e0de0c56ee8d505230852a52e690ba47d7:
- Offline CI 46422046954: all five jobs PASS; Python 3.12 2124 passed/34 skipped; Python 3.14 2122 passed/36 skipped.
- Games security rehearsal 46422046891: PASS.
- Develop merge has identical source tree, verified by comparison (no changed paths).
- Native onboarding and personal role selection, missing game chats and mapped overflow, support ticket recovery, core permission contract, event boards and immediate public card sync, temporary voice identity/retry safety.
- No separate external review was recorded in #366. Automated results and source review do not imply live acceptance.

## External Skills

No changed dependency pin or schema file in #366. The reviewed lock still contains Recurring Posts 1.2.3 (7656616a3259d70bc09ac10446cb0965d9ec6a6c), XP & Progression 0.2.0 (b8226977adad5ea966f77805f6a4c0f56b78be17), Awin Affiliate 0.9.3 (efdfc37256f69b1f868e6355c0d7906e0f85d078). Event Manager is separately installed; verify immutable artifact and authority against the actual staging runtime before activation. No new Skill release is introduced.

## Data/configuration and rollout

Candidate changes release metadata and this document relative to frozen Develop. Runtime changes require new Host image and live verification of persisted settings, channel/role mappings, permission grants, onboarding and game chat initialization. Existing database schema and dependency files were not changed by #366. No environment/secret changes in the recovery PR; do not infer actual live parity from source.
Old Staging RC5 source 509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b, generation active-pilot-rc5-v4, historical prepare 46262451126 / cutover 46262609322. Verify actual active image, both admitted guilds, exact package inventory and backup/rollback targets. Existing RC5 protected workflow/pin cannot activate RC6.

## Required gates

- [ ] Exact RC6 candidate CI / release readiness.
- [ ] Immutable source/archive qualification, overlay/dependency and current Staging identity checks.
- [ ] Reviewed candidate-bound protected enrollment and verified backup/restore/rollback rehearsal.
- [ ] Protected Staging activation and exact runtime verification.
- [ ] Functional acceptance #134, all eight member journeys in RC6_CONSOLIDATED_STAGING_HANDOFF.md.
- [ ] Repeat/restart checks, existing IDs/content retained, private visibility.
- [ ] Separate owner approval and Production preflight before any Production deployment.

Previous RC5 release PR #363 remains historical Staging evidence, not accepted Production. No new tag, main application promotion, protected workflow dispatch or live change here. #329 stays frozen open/UNVERIFIED unless actual launch blocker appears.
