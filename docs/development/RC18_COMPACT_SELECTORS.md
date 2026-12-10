# RC18 — Compact Member Selectors

## Scope and evidence
- Previous accepted Production source: RC17 main 2a79b54c294af6ff37939b41dc06bba47d15a915; verified sealed image sha256:a22f28b09be0f33ec04fdc4ed1a4e58e2692986ed32d2b516650abb0bf44c1e2. Staging RC17 generation active-pilot-rc17-v16 is the last recorded accepted Staging fallback. Confirm actual live state and backup capacity before enrollment.
- Implementation PR #441 exact 6a51247cce75e4b5ce80e0d218c979eddff4518d. CI 48410084227: Python 3.12 2293 passed/35 skipped; Python 3.14 2291 passed/37 skipped; Staging Access/Web/RHEL PASS. Legacy observer 48410084230 PASS. This is implementation evidence, not release-source qualification.
- Compared against RC17 main: 15 changed files, limited to selectors, managed-message migration/creation, tests and roadmap. No changed DB schema, environment, dependencies or Skill lockfiles. RC18 preparation adds VERSION, CHANGELOG and this snapshot only.
- Installed reviewed external inventory to retain: SDK 0.3.2, Event Manager 0.1.5, AWIN 0.9.3, Progression 0.2.0, Recurring Posts 1.2.3. Verify identical immutable packages and entry points when sealing the candidate; no external Skill upgrade.
- Event-team applications, XP expansion and unrelated server optimization are outside this release.

## Exact release gates
1. Freeze release/1.0.0-beta.2-rc18 and record exact head in release PR. Require all candidate CI checks including shallow Host qualification.
2. Obtain public image/proof for that exact head, verify archive/layers and base digest; use verified offline overlay with the same reviewed SDK/Event Manager bytes as RC17. Record new sealed image ID and inventory. No runtime starts during intake.
3. Enroll a new narrowly scoped protected Staging generation against the verified RC17 fallback; confirm capacity, restorable backup, recovery and rollback. Existing RC17 prepare/cutover workflows remain immutable and cannot authorize RC18. No Production access in Staging operations.
4. Complete focused owner acceptance below before main merge and reviewed Production update. Do not merge unrelated controller source into the release. Preserve main's required checks.
5. Production requires fresh online/quiesced backup, rehearsal, owner-reviewed immutable image update, health/inventory proof and scoped migration acceptance.

## Focused Staging acceptance (existing guild; no blanket setup)
- Owner: /server pinned-messages → Review Compact Selectors. Preview must name the exact existing Gaming Setup, Interests & Notifications and Choose Your Games pins. Confirm only verified READY rows. Preserve IDs, custom text except intended game-label/shortcut changes and all existing role assignments. REVIEW_REQUIRED is not approval; inspect the diagnostic and resolve identity before migration. No duplicate pins/channels.
- Mavik: open platforms and interests; no role writes until a private toggle. Selected buttons green, same private panel updates in place. Browse Games opens current selector; Popular and each populated alphabet range jump correctly, empty range returns a useful private message. Select/remove a test game; verify channel access and restore original selection.
- Verify another account has independent state, legacy callbacks remain routable, restart/refresh retains compact controls and original pins, no new pending entries. Check healthy container and unchanged Skill inventory. No full baseline replay of Events, Voice and Support.
- New template creation exercised offline in implementation CI; no additional live guild provision required unless evidence demands it.

## Production-specific open item
The RC17 Production Choose Your Games pin was REVIEW_REQUIRED in the registration preview. RC18 adds read-only diagnostics; it does not assert that pin is registered or safe to edit. Use exact live evidence before registering/migrating. No automatic adoption or replacement. Report any intentionally deferred row explicitly.

Decision: BLOCKED FOR LIVE DEPLOYMENT pending exact candidate CI, artifact, protected staging activation and owner acceptance. This record authorizes no live mutation.
