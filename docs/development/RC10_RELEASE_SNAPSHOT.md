# GamerHQ RC10 release snapshot

## Decision — BLOCKED pending exact qualification and live acceptance

- Candidate version 1.0.0-beta.2-rc10. Freeze the exact candidate commit recorded by the draft release PR. No automatic advancement.
- Host Develop source: 00d1fd30141b7bd8f1fe52d33d4ac8ac4000ef67, #388 and #390 merged; post-merge Offline tests 47416866841 PASS.
- Last verified RC9 Staging application: 3c8a728823566915228bf732e9140d384f812ee8, generation active-pilot-rc9-v8, protected prepare 47387394372 and cutover 47388101676 PASS (PILOT_ACTIVE). Historical receipt, not fresh inventory. No Production change.
- Candidate metadata includes the corrected canonical roadmap (from #389), version, changelog and this snapshot. No new application scope.
- Release review base develop; preserve unrelated main history, resolve topology only at Production gate.

## Exact package identities

| Distribution | Version / reviewed source | SHA256 of published wheel |
| --- | --- | --- |
| gamerhq-skill-sdk | 0.3.2 / 00d1fd30141b7bd8f1fe52d33d4ac8ac4000ef67 | afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f |
| gamerhq-skill-event-manager | 0.1.4 / 548f78e57c1a7bc8a4ec2811e9c7f452ac094b30 | df264a8f5c600db33a6d623e5a43fd901dba86d26b7366c970870112a0799c68 |

- SDK tag skill-sdk-v0.3.2, release run 47507685602 PASS, GitHub wheel asset 836191394.
- Event Manager tag v0.1.4, release run 47510674856 PASS, GitHub wheel asset 836283053. Actual release integration: 69 passed + 2 subtests, isolated Docker probe PASS, gatewayStarted false, exact released wheel SHA as above. Portable PR #16 CI 47508358101: 78 tests per Python 3.12/3.14; post-merge run 47509559003 PASS.
- Digests are obtained from GitHub release metadata; actual staged bytes must be independently hash-verified before install. Private Skill artifact stays in existing protected artifact intake, not public requirements-skills.lock or Git. Other public Skill pins remain unchanged.

## Frozen scope and impact

- Full departure, atomic host succession, separate recurring occurrence skip, empty/expired managed area retirement, private My Events owner overview, effective ACL verification. 72 hours after scheduled end for completed one-time events; recurrence remains; historical storage retained. Legacy unverifiable ownership requires review.
- SDK optional managed-area retirement protocol; Runtime API 1, capabilities and compatibility of older adapters unchanged. No new database schema or public dependency lock changes; existing Skill domain records gain lifecycle/order fields. Rehearse actual upgrade and rollback on restored synthetic/staging copies before activation.
- Image/package update required. Existing RC9 prepare rejects changed pyproject.toml and skill_runtime, and build_reviewed_overlay retains installed SDK/Skill. Do not reuse the code-only RC9 upgrade as if it installs RC10. Qualify a package-aware candidate via existing protected artifact and deployment mechanisms with exact digest verification, both tenant restores, retained baseline image/package pins and effective permissions. No bypass or implicit owner approval.

## Remaining acceptance

- [ ] Exact RC10 source CI, archive and package-aware offline qualification.
- [ ] Fresh read-only RC9 inventory: active image, source, SDK/Skill versions, both tenants, current backup capacity; at least four free slots before prepare, three before stop. Preserve incident and rollback references.
- [ ] Owner-approved scoped Staging enrollment, prepare and cutover; verify single active gateway and exact runtime identities.
- [ ] Two ordinary unrelated members and staff: public/private discovery, host succession, room access/revocation, empty/expired retirement, My Events creation/transfer/removal, recurring skip versus departure, restart.
- [ ] Remaining support, onboarding/defaults and Servertest repeat setup checks in canonical roadmap. Reuse earlier accepted evidence.
- [ ] Independent Production preflight, backup/rollback and explicit owner acceptance for exact release.

## Exclusions

No new features, templates, website work, generalized release infrastructure rewrite, or Production authorization. #329 remains frozen absent concrete launch impact. Keep RC9 fallback and referenced artifacts until a reviewed retention decision.
