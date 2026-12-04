# GamerHQ RC9 release snapshot

## Decision — BLOCKED pending exact qualification and live acceptance

- Candidate version 1.0.0-beta.2-rc9. Exact commit is recorded in the draft release PR; do not silently advance it.
- Frozen Develop source: 45683c3bb2860d974a4e3f903e8f2baef0297714, #383 merged, identical tree to CI-tested 98fa9dd0dbe2842018750dacaa291dca207a4963. [CI 47353642305](https://github.com/Duy-Phan96/GamerHQ/actions/runs/47353642305) PASS all five jobs.
- Active Staging baseline RC8 f62782f8ac5bb0bcbd1f220753ce19865de5c242, active-pilot-rc8-v7, image sha256:c7a4df468f7823ca4af113156de5f19e39a23b9dafc68c1c1b3de222f5d7b722. Protected prepare 47334983148 and cutover 47335411739 PASS; no Production change.
- Owner reports 18/20 backup batches, 30 GB free; four unreferenced candidates with receipts. Two proposed for verified archival, not yet confirmed. Require four free slots under operation lock.
- No Production approval. Release review base develop; preserve unrelated main history and resolve topology only at Production gate. No release metadata merge into develop.

## Frozen scope

- Event Manager public discovery stays public; owned event text areas participant-only. Existing unrelated explicit permission overwrites are retained and may require reviewed remediation; test effective text and voice visibility.
- Staff close reviewed historic unbound ticket records without clearing pending checkpoints; verify fresh creation and private channel lifecycle.
- Public Events preference replaces Stream Updates; no automatic role deletion, membership migration or ping delivery.
- Recommend the three exact managed static voice rooms; never include temporary, private, Skill-owned or game rooms. Text minimum unchanged.
- Separate owner-confirmed System Messages setup action routes to verified public COMMUNITY/newbies, with REST readback and preserved flags; no automatic deletion.
- No database migration, dependency or external Skill pin changes. Host delta includes hosts/gamerhq/skill_resources.py and must receive explicit candidate-specific qualification.

## Acceptance and release gates

- [ ] Exact RC9 CI, version/readiness and immutable archive qualification.
- [ ] Fresh RC8 checkpoint/health, capacity and candidate-specific controller qualification, preserving both tenant rollback rehearsals. Owner-protected enrollment, prepare and cutover.
- [ ] Review role setup, canonical voice mappings and native defaults; owner confirms System Messages, then deliberately removes obsolete General if appropriate. Retest new-member roles and voice visibility.
- [ ] Close historic #0001/#0002 in overview; fresh non-admin support request, two-member privacy and staff workflow.
- [ ] Reconcile public event room and verify participant/nonparticipant/departed member effective text and voice permissions. Retain terminal event history; legacy text cleanup still requires explicit safe review. LFG identity finding remains.
- [ ] Servertest installation/resume/repeat, representative restart/no duplicates and acceptance matrix; retain unchanged RC8 evidence (games/roles, Join/Leave, voice lifecycle and native publication).
- [ ] Independent Production preflight and owner-approved launch; no Production deployment implied.

## Rollback and exclusions

RC8 is intended fallback subject to exact protected verification. Image rollback does not revert Discord changes. Keep active RC8 prepare/cutover checkpoints and all referenced backups. No new templates, health redesign, web API handoff, dependency changes or new features. #329 remains frozen absent concrete launch impact.
