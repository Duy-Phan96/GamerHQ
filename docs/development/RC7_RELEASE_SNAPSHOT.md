# GamerHQ RC7 release snapshot

## Decision — BLOCKED pending exact-candidate qualification

- Release: 1.0.0-beta.2-rc7. Exact candidate head is recorded in its release PR.
- Frozen Develop source: d881178acd7064c0be52da93919e64412b089e0e (#374 merge). Comparison with tested head ba00664280070dbe7b84a368539afd9fe530f18c returned no changed files.
- Previous active Staging candidate: RC6 151acb38cfbea47184ed460525701ed8aeee90ce; generation active-pilot-rc6-v5; active image sha256:b975e9b982a1073566577c85e00817e938d1e1e46b7bff91e40c3a2aa8870fac; activation run 46886969484 PASS. These are historical receipts; recheck current exact identity at the protected gate.
- No Production release approval. Main has unrelated application history; preserve release-review base develop, do not merge release metadata back into develop.

## Scope and evidence

#374: compact 45-game default/catalog limit, no new Games overflow, owner-reviewed reserve hide, existing overflow reused as private Game Archive, reviewed franchise grouping preserving canonical IDs, secondary IDs/history and search aliases, seed/manual-recreation guards and regression tests.
- Offline 46905249622 PASS (all five jobs); Python 3.12 2135 passed / 34 skipped, Python 3.14 2133 passed / 36 skipped.
- Games observer security rehearsal 46905249603 PASS.
- No additional human review recorded. Candidate metadata changes still need exact-head CI.
- Existing RC6 member journey fixes remain included; no new dependencies/SDK/runtime contract/permission mask or external Skill pin in #374. Check actual artifact and unchanged pins before rollout.

## Data and operations

No schema migration or startup Discord mutation introduced by #374. Reviewed operations explicitly change tenant-local settings and names, move retained chats and restrict the archive. They are not executed just by deployment. No source seed-file rewrite or member role transfer. Historical event IDs/references/titles and chat IDs are retained; canonical display names change to franchise names. A member with only a hidden variant role must select the grouped role. The 45 cap is currently a fixed Host configuration default. Image rebuild required.

## Qualification gates

- [ ] Exact RC7 CI/release metadata and archive overlay qualification.
- [ ] Verify current RC6 image, existing two-guild scope, backup headroom and rollback binding; four slots required before prepare under reviewed retention policy. No automatic deletion or retention expansion. Reuse repaired controller logic; existing RC6 workflows cannot authorize a different candidate.
- [ ] Reviewed immutable next-candidate enrollment and protected preparation/cutover with owner approvals. Never overwrite active revision or bypass permissions/freshness checks. Preserve earlier evidence; no Production change.
- [ ] Compact acceptance: Review Compact Catalog, hide only explicitly reviewed reserve/secondary games; complete canonical chats if absent, Group Game Franchises, Compact Games Layout, verify single member-facing Games category and max 45 selections; ensure archived chat privacy, IDs/history, A/B role isolation and repeat preview.
- [ ] Complete remaining #134 support, onboarding, role selection, events, temporary voice and restart checks. Reuse still-valid RC6 evidence; test affected paths on RC7. Separate Servertest fresh-install validation when approved.
- [ ] Production preflight and independent owner approval; no Production deployment implied.

## Rollback and exclusions

RC6 exact active image/commit is the intended next Staging fallback, subject to protected verification. Do not assume live configuration changes can be rolled back by image swap after owner grouping; maintain verified tenant backups and review data compatibility. No external Skill upgrade, new platform tenant admission, unrelated health redesign or web API handoff. #329 remains frozen unless concrete launch impact. Long-term backup archive lifecycle is separate. Current docs/roadmap updates may continue on develop without advancing this frozen candidate.
