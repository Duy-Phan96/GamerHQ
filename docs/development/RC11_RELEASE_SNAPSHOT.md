# GamerHQ RC11 release snapshot

Candidate 1.0.0-beta.2-rc11; draft PR head is the immutable source candidate. No activation authorization.

- RC10 Staging active: application bfd25676fd04c16fdaa213f5a935caf88cf2c7d2, image sha256:b8b6bc2a2366411e31307d02a3aa80c867cfd467fbabe3058a62677b2fcaa9e7. Prepare 47536519313, cutover 47539177083 PASS. Preserve exact RC10 as rollback.
- Develop source 85bd5b9ff56c2037d572e2d8631e982907d380b9: event corrections #396 (CI 47543219464 all five PASS) and shallow build #398 (CI 47544773293 all five PASS, isolated build 47544773338 PASS).
- #398 discovery confirmed 18 layers (4 base), pinned official Python digest docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016. RC10 has 497 layers. RC11 build uses exact frozen commit and same base digest, exports public image and proof from candidate PR CI. The earlier discovery image is not the final candidate.
- Public dependency versions and external Skill source commit locks unchanged. Exact published SDK 0.3.2 wheel SHA256 afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f and Event Manager 0.1.4 wheel SHA256 df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68 remain pinned. Use existing protected artifact intake only; never upload private wheels to public CI.
- Controller draft #399 develops isolated intake and offline private package staging; no generation enrollment or deployment until exact final public archive/proof hashes, protected policy, controller CI, both restored tenant startups and rollback proof are verified. Final image layer bound <=32.
- Historical My Events creation intents remain fail-closed. Recover only exact owner-reviewed records after the corrected runtime is active, with verified backup and complete channel absence confirmation. No bulk clearing or permission expansion.

## Acceptance

- [ ] Exact candidate CI and release metadata PASS; final public image artifact hash, size, source archive hash and package provenance pinned.
- [ ] Protected staging intake and private packages verified; both tenant snapshots restored/start twice; baseline/fallback integrity, backup slot capacity, permission and compose gates.
- [ ] Owner-approved protected prepare/cutover; no Production change.
- [ ] Live retest changed functions (My Events owner privacy, creation/transfer/removal; automatic invitation sync and notification; host succession notice); reuse previously accepted public/private/recurring journeys.
- [ ] Remaining core template and launch gates, explicit Production approval.

72-hour retention domain boundary is CI-verified in released Skill 0.1.4, not a live elapsed-time claim. Join Series is deferred UX/domain work, not a change to the existing Join behavior. #329 remains frozen. No extra environment, architecture rewrite or unrelated feature expansion.
