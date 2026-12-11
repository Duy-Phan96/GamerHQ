# GamerHQ RC21 release snapshot

Version 1.0.0-beta.2-rc21; 2026-12-10. Frozen source candidate, not approved for live deployment.

## Scope and evidence

- RC20 accepted main 77d66779ff54a3682a041eb6655b0d9c2f965bd7; owner-reported sealed image sha256:ce44137209db3d4789f1b4d57c4f0efc03bf2a74d4e29fab6440da95e7a9ae7a. Verify actual runtime before any operation.
- Phase 4 integration #469 exact 6725c2e17a61ad2fc9be82a3e6198dde412dc4ae; offline CI 48629615235 and SDK CI 48629615120 PASS. Existing Rules, Manage Voice, ordinary events/applications and resource identities preserved. Earlier #460/#467 are source/qualification checkpoints, not additional merges.
- Recruitment extends existing private application/ticket flows for Moderator, Event Manager and Commentator/Caster; separate permissionless role mappings and staff decision. Official organizer authority is separate. No automatic Staff, organizer, voice or broadcast access. No event-specific caster assignment/audio/streaming.
- SDK 0.3.3 source 77184ebb255b02c72617ad3c282e9f0c17b3108b, tag skill-sdk-v0.3.3, tag CI 48631146962 PASS. #470 must not be independently merged.
- Event Manager 0.1.7 source 9d3657da26d18ebebab226941c6c28c72221d156, private tag v0.1.7, tag CI 48635212232 PASS. Independent Skill CI 48634108202 and exact published-SDK/Host paired CI 48634108444 PASS. Published asset digests read from release metadata, actual owner-side wheel download and byte verification pending.
- Freeze adds only version, changelog, roadmap and snapshot; exact release-head CI required.

## Immutable packages

| Package | Version | Reviewed artifact or source pin |
| --- | --- | --- |
| SDK | 0.3.3 | 5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57 |
| Event Manager | 0.1.7 | 88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45 |
| Progression | 0.2.0 | b8226977adad5ea966f77805f6a4c0f56b78be17 |
| Recurring Posts | 1.2.3 | 7656616a3259d70bc09ac10446cb0965d9ec6a6c |
| AWIN Affiliate | 0.9.3 | efdfc37256f69b1f868e6355c0d7906e0f85d078 |

Public lock unchanged. Protected private wheel overlay only; no private package or credentials in public artifacts. Only SDK 0.3.2 → 0.3.3 and Event Manager 0.1.6 → 0.1.7 permitted; verify exact inventory, entry points, bytes, Runtime API 1, capabilities and image ancestry.

## Release gates

- [ ] Exact freeze-head CI, reviewed base digest, public image archive, protected overlay and sealed identity.
- [ ] RC21-specific protected controller, backup capacity and two-tenant restore/startup rehearsal. Preserve RC20 controller and checkpoints. Earlier reported 34 synthetic admission tests have no located reusable commit; not evidence of full controller acceptance.
- [ ] Fail closed after any possible candidate start; no automatic downgrade against upgraded writable state or unknown Discord effects. Preserve independent fallback restore.
- [ ] Explicit Staging authorization and Kamex/Mavik acceptance: separate recruitment positions, edit, duplicate prevention, staff-only decisions, exact role grant, decline message/closure and history, revocation/restart, ticket privacy. Ordinary events, official organizer and reassignment, denied unauthorized actions, no private access leakage, tenant isolation.
- [ ] Separate owner approval for protected main promotion and Production activation; fresh backup, parity, health and targeted live verification. CI is not live acceptance.

Phase 5 XP & Progression (#458/#462, Skill #33), UX #468, event voice/casting #418, Community Forums #466 and VPS migration remain separate. No Production activation authorized.
