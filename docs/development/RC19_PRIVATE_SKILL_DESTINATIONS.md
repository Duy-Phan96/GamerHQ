# RC19 — Private Skill message destinations

## Decision and immutable source

- Version: `1.0.0-beta.2-rc19`; prepared 2026-12-10.
- Decision: BLOCKED FOR LIVE DEPLOYMENT pending exact candidate CI, public artifact qualification, verified sealed image, protected Staging enrollment and owner acceptance. Production activation explicitly not authorized.
- Prior release source: RC18 main `44446b81e575994b08aaa674972f6324948e8902` (RC18 application candidate `1528c31c8d16e85d43cf85c7bfe454f657e2eea4`). Confirm actual live Staging/Production identities and accepted rollback image before operational work; GitHub main is not proof of running Production.
- Implementation: [#447](https://github.com/Duy-Phan96/GamerHQ/pull/447), exact tested head `2cce837f896da77745a593413a9fa2f96e92da3f`, merged into develop at `37e0e733c53a6dd3738e498cfe0ed2217e5721ce` with owner approval. [CI 48517636318](https://github.com/Duy-Phan96/GamerHQ/actions/runs/48517636318): 5/5 PASS; Python 3.12 2241 passed/35 skipped, 3.14 2239 passed/37 skipped; six new discovery tests on both.
- Source topology: GitHub compare reports no common ancestor between RC18 and develop. Full blob inventory shows develop lacks RC18 compact selector migration, production update guards and earlier accepted changes. Do not release develop wholesale, merge unrelated histories or rewrite either branch. Build this candidate from RC18 main and transplant only the 12 files of #447: nine unchanged-base files copied exactly; recurring-management section verified byte-identical before transplant; runtime inserts scoped to three unique anchors preserving RC18 event cleanup authorization; roadmap entry appended to RC18 roadmap. Release metadata and this snapshot added. Exact release head recorded in release PR; fresh CI required.
- Scope: [#445](https://github.com/Duy-Phan96/GamerHQ/issues/445); [source Skill tracker #33](https://github.com/Duy-Phan96/gamerhq-skill-recurring-posts/issues/33). No unrelated Event Team, XP, templates or web client work.

## External package and state impact

Retain the RC18 reviewed SDK 0.3.2, Event Manager 0.1.5, AWIN 0.9.3, Progression 0.2.0 and Recurring Posts 1.2.3. No change to lockfiles, runtime API, scheduler or database schema, environment/secret requirements or Discord permissions. Rebuild Host image; verify identical reviewed package bytes and entry points when sealing. No automatic channel edits or migrations. Existing post IDs and schedules must remain.

## Manual acceptance — Staging only

- Verify backup/restore, health and exact external inventory; preserve the verified RC18 fallback. No new guild or Production fixture.
- Use synthetic public and private Staff text channels with effective bot View Channel + Send Messages and no Administrator grant. Ensure a normal test account cannot see the private channel.
- Owner/admin: /server manage → Skills → Recurring Posts → Add Post. Both eligible destinations appear with correct category/private labels; search, paging and refresh work. Ineligible channels are excluded.
- Create a daily test post in the private channel at a forthcoming test time (Europe/Berlin), verify one actual delivery; edit destination and verify preview/confirmation. Confirm pre-existing posts and restart behavior; no duplicate messages.
- In disposable fixture only, revoke bot Send Messages after configuration. Refresh excludes destination, stale preview cannot save, scheduled send fails without false success. Restore prior rights and verify normal retry/recovery; remove only test post using existing authorized controls.
- Verify ordinary member denied management and private-channel access. Owner-only pause/delete unchanged. If testing web integration, authenticated actor header and eligibility flags must be honored by client; no client release included. Exact cause of original native Discord omission remains unverified until live reproduction.
- Check scoped logs and container health; retain relevant earlier RC18 acceptance instead of blanket setup. Do not alter unrelated roles, channels, messages or Skill settings.

## Release gates

1. Exact release PR CI and Shallow Host qualification. Do not treat #447 CI as candidate CI.
2. Build and verify public Host artifact for exact candidate and reviewed base digest; use verified offline overlay preserving identical private SDK/Event Manager packages. Seal, verify inventory and archive integrity; no Gateway during intake.
3. Separately qualify and enroll a new protected Staging generation, with exact candidate/fallback identity, free backup capacity, independent restore and rollback. Existing RC18 protected workflows remain immutable and cannot authorize RC19.
4. Owner completes scoped live acceptance. Keep #445 and source #33 open until actual evidence.
5. Main merge and Production preflight/backup/rehearsal/activation are separate owner gates; no Production work authorized by this preparation. No branch protection changes, no live Discord/DB changes.

Rollback reference: repository ROLLBACK.md and reviewed RC18 fallback. Verify actual live image and recoverability before authorizing any cutover.
