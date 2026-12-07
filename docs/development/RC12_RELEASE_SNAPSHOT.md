# GamerHQ RC12 release snapshot

Version `1.0.0-beta.2-rc12`; exact immutable candidate is the frozen release PR head. Decision: BLOCKED pending exact-candidate qualification and protected Staging acceptance. Owner approved #406 integration and RC12 preparation only; no activation or Production authorization.

- Integrated develop commit `5e0484283d89a91d8385a26d15be35db70ef4a57` (#406 reviewed source `b823d45662ab415d66986b49d6bf3fba12927f66`, CI 47698422834 five jobs PASS). Includes #402, #404 and #405. Superseded #403 excluded.
- Active fallback RC11 application `51649ca374875bd0349ec0ab1059691aded2d341`, image `sha256:8c9842baa79adbc68f8d1c3194f24a501ee09611c26476049a41847a7119e135`; protected prepare 47689858331 and cutover 47690073169 PASS. Preserve RC11 and RC10 evidence. No live mutation from candidate creation.
- Exact public dependency and Skill source locks unchanged from RC11. SDK 0.3.2 wheel SHA256 `afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f`, Event Manager 0.1.4 wheel SHA256 `df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68`. Existing protected private package intake only. Public qualification pins the reviewed Python base `docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`, builds exact PR head and exports public image/proof; final overlay <=32 layers. No new schema migration, environment variable, secret or dependency change in #406; existing settings hold ticket deletion checkpoints and room blocks. Image rebuild required.
- RC11 Servertest partial-install resume 13 structural creates plus one entry message, repeat preview zero new creates/blocked/checkpoints, ordinary member baseline visibility PASS. Fresh install and extra template-only Games/layout work not claimed; owner defers these unless concrete release impact. LFG intended START HERE. Per-owner My Events channels FROZEN; preserve historical intents. #329 frozen.

## Required acceptance

- [ ] Exact candidate CI, release metadata and public image/proof artifacts (hashes, source and size verified).
- [ ] Reviewed candidate-specific controller and protected intake; exact private package pins, dual tenant backup/restore and startup probes, capacity and permission gates, RC11 fallback and rollback rehearsal. No live deployment without separate protected approval.
- [ ] Staging cutover; verify active image, one gateway, exact pins and health.
- [ ] Closed ticket archive/history, creator closure, Staff-only reviewed permanent deletion, ordinary member isolation/revocation. Use disposable Staging tickets only.
- [ ] Ordinary member voice invite, confirm/cancel block, unblock, non-owner and protected-target denial, Close Voice; representative event/privacy and role visibility checks; reuse unchanged accepted RC11 evidence.
- [ ] Protected restart and persistence, no duplicate resources or lost state; Production read-only preflight, separate backup/rollback and explicit owner approval, scoped post-deployment smoke.

No new feature scope, architecture or optional template work. Existing backup retention and privacy controls remain mandatory. No Production activation authorized.
