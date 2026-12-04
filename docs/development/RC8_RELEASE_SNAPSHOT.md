# GamerHQ RC8 release snapshot

## Decision — BLOCKED pending exact-candidate qualification and live acceptance

- Release: 1.0.0-beta.2-rc8. Exact candidate head is recorded in its draft release PR; do not advance it silently.
- Frozen Develop source: 253a172602e9fab59c46e8c15f3525b7b40e1717, #379 merged. Comparison to tested 8f132026e48e85ea67e73b1dfcb4027bcda644e9 returned zero changed files.
- Previous active Staging: RC7 a81e8bbbafdb66c89b0c9de13e1759149d426240, active-pilot-rc7-v6, image sha256:c8ca164548f3fb25a13125514af01995af7a936f2dd3b7ec1caadb4dbdc6b5fa. Protected prepare 47192772573 and cutover 47194034046 PASS. Owner reported running exact image, zero restarts; reverify at protected gate.
- Owner archive receipt 2026-12-04: 16/20 retained, four free slots, two verified unreferenced batches archived, no deletion. Prior free disk report 30 GB. Capacity is not a permanent reservation; recheck under operation lock.
- No Production approval. Release review base develop; preserve unrelated main history and resolve topology only at Production gate. No release metadata merge into develop.

## Scope and evidence

- #374 / RC7: compact 45 selectable games, reviewed private archive and franchise grouping. Existing IDs and history retained.
- #379: recommended public Core defaults/native onboarding; guide for one-time Discord Community setup; separate managed Public Events board; one-time LFG default change to START HERE; release public-card lock before attendance reconciliation; ticket permission overwrite compatibility and recovery diagnostics.
- Exact application CI [47313562515](https://github.com/Duy-Phan96/GamerHQ/actions/runs/47313562515) PASS: 3.12 2147 passed / 34 skipped, 3.14 2145 passed / 36 skipped, staging-access/web/RHEL PASS. No additional human review recorded. This metadata commit requires exact candidate CI, release readiness and archive qualification.
- No dependency, schema, external Skill pin or SDK/API changes in #379 file inventory. Review candidate archive, permissions and immutable package set before rollout.

## Data and operations

No new schema migration. Reviewed setup/repair is required to create the Public Events board and move the old central LFG default while preserving channel IDs and history; existing custom placements remain respected. Public card reconciliation can be blocked until the new destination is configured; do not bypass visibility/ownership checks. Existing event identities and private resources remain authoritative. Ticket #0002 reservation persisted; original creation POST 403/50013 confirmed. Recovery outcome unconfirmed; never clear a historical uncertain checkpoint or create replacement blindly. The ticket correction is offline verified, not confirmed in Discord. Native onboarding recommendation may require Discord defaults/permissions review; never widen member access simply to meet a count. Image rebuild required.

## Qualification gates

- [ ] Exact RC8 CI/release metadata/readiness and immutable archive qualification.
- [ ] Exact current RC7 image, two admitted guilds, current health, sealed checkpoint, capacity and rollback binding. Any existing pending effect/claim or unhealthy scheduler needs scoped investigation before cutover.
- [ ] Owner-reviewed candidate-specific protected enrollment; prepare and cutover with current immutable pins and fresh rollback rehearsals. Never reuse RC7 authorization for RC8.
- [ ] Reviewed setup of LFG/Public Events; verify old card ownership, new destination and stable history, actual Join/Leave and private event isolation, recurring lifecycle.
- [ ] Native onboarding publication and new-member join, fresh private ticket creation and scoped historical recovery, two-member privacy, voice empty cleanup/controls, restart and no duplicates. Reuse unchanged RC7 acceptance evidence where applicable.
- [ ] Separate approved Servertest installation/resume/idempotence. Independent Production preflight and owner-approved release; no Production deployment implied.

## Rollback and exclusions

RC7 exact active image/commit is intended fallback subject to protected verification. Do not equate image rollback with reversal of subsequent Discord configuration; retain verified backups. No Skill version changes, new tenant admission, VPS migration, extra templates, health redesign or web API handoff. #329 remains frozen absent concrete launch impact. Future role-filtered event game selection is deferred to the post-launch backlog.
