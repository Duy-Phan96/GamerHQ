# GamerHQ RC22 release snapshot

Version 1.0.0-beta.2-rc22; 2026-12-11. Frozen source candidate for offline qualification; no live deployment authorized.

## Scope and evidence

- Frozen RC21 source f4bedf775716601a373260da0201df489743e4a6 (#471), currently last recorded Staging candidate. Last recorded Production RC20. Verify current runtime before any operation.
- Reviewed functional Moderator fix #480 commit 7af2e88b70595eba32707a52e97e5d9ef6bbc4d1; temporary development metadata superseded by this freeze.
- Reciprocal team-role boundary #483 exact 6d9c68229b45255665dbea99c34a1f497e57af32, offline 48760890639 5/5 PASS. Reject conflicting grants/removals and configuration/mappings, retain conservative history. No automatic revocation, schema change or permission expansion.
- Installed-package test #485 exact 5357e733292048ed33395b9eb7145aa2aa802e97, offline 48763713022 5/5 PASS (3.12 2361 passed/35 skipped/37 warnings; 3.14 2359 passed/37 skipped/1302 warnings). Two real public Runtime contract tests passed; synthetic Discord only.
- #479 exact 706b7eaf8abc52b4cfda860e97c2ff5521f82b08, docs-only scoped transfer; offline 48756472752 PASS. No separate deployment or new authority.
- All functional blobs preserved from #485. New freeze changes version, changelog, roadmap, AGENTS, coordination document, snapshot only. No package pin or controller changes. Main c1c5e78e000c9b9b555ce458d3da7c8674e95d35 has two RC21 registration-only workflow files absent in frozen source lineage; preserve them at later protected promotion. Do not merge qualification PRs independently.

## Immutable packages (unchanged from RC21)

| Package | Version | Reviewed artifact or source pin |
| --- | --- | --- |
| SDK | 0.3.3 | 5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57 |
| Event Manager | 0.1.7 | 88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45 |
| Progression | 0.2.0 | b8226977adad5ea966f77805f6a4c0f56b78be17 |
| Recurring Posts | 1.2.3 | 7656616a3259d70bc09ac10446cb0965d9ec6a6c |
| AWIN Affiliate | 0.9.3 | efdfc37256f69b1f868e6355c0d7906e0f85d078 |

Public lock unchanged. Published Progression wheel release API digest sha256:6cc792988a8d450cab398e603bbd5a97127149082fd1d4267b64a02aa2eb761b is metadata only; independent download/hash and installed artifact comparison remain open. No private artifacts in public build.

## Release gates

- [ ] Exact freeze-head offline and shallow CI; reviewed base digest, public image archive, private overlay and sealed identity with unchanged inventory.
- [ ] Read-only legacy role-holder/history/config audit in approved environments; investigate ambiguity without automatic role revocation or permission widening.
- [ ] RC22-specific protected controller, backup capacity and two-tenant restore/startup rehearsal. Preserve RC21 and RC20 fallback evidence; retain role history markers in backups. Downgrade to older Host reopens role boundary; no automatic downgrade against upgraded writable state or unknown effects.
- [ ] Separate owner Staging authorization; reviewed Moderator board repair, safe rewards and protected team roles, positive Event Manager grant/organizer/revocation, 24-hour decline closure/history and existing privacy/tenant gates. Preserve current declined ticket; no bypass.
- [ ] Separate protected main promotion and Production activation with owner approval, fresh backups, parity, health and targeted live verification.

Phase 5 (#458/#462/#481), Staff-channel picker #445 (pending live diagnosis), #164/#417/#468 and other features remain independent. No live approval.
